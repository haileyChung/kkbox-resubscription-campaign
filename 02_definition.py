"""02. 정의: 구독·신규·이탈·재구독을 정하고 테이블로 저장한다

D1. 무엇을 구독으로 세나            -> 유료 결제만
D2. 구독은 언제 끝나나              -> 최종 만료일 (선결제·연장·해지 반영)
D3. 며칠을 기다려야 이탈인가        -> 30일 (KKBOX 공식 기준), 다른 기준일과 비교
D4. 판단이 어려운 기록은            -> 기록 누락 의심, 30일을 다 못 본 건
D5. 신규와 재구독은                 -> 끊기지 않은 구독 1개 = 1행
D6. 기존 라벨과 무엇이 다른가       -> KKBOX 라벨과 비교
D7. 자동과 수동                     -> 끝나기 직전의 결제 방식으로 나눈다

이름
- 신규   : 데이터에서 첫 유료 구독 시작 (2015년 전 기록이 없어 옛 고객이 섞일 수 있다)
- 이탈   : 최종 만료일 다음 날부터 30일 안에 유료 결제 없음
- 재구독 : 이탈한 뒤 31일째 이후에 유료로 다시 시작 (30일째까지는 구독 유지)

저장 (03~05 는 이 파일만 읽는다)
- data/new_expiry.parquet : 만료 1건 = 1행
- data/new_spells.parquet : 끊기지 않은 구독 1개 = 1행

VS Code 에서 셀(# %%) 단위로 위에서부터 실행한다. 파일 전체를 실행해도 표가 출력된다.
"""
# %% 준비
import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
import pandas as pd

pd.set_option("display.max_rows", 200, "display.max_columns", 30, "display.width", 250)
plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False
BLUE, ORANGE = "#2a78d6", "#eb6834"

# 프로젝트 폴더(분석_new/ 와 data/ 가 있는 곳)를 찾아 이동한다
here = Path(globals().get("__file__", Path.cwd())).resolve()
os.chdir(next(p for p in [here, *here.parents] if (p / "분석_new").exists() and (p / "data").exists()))
Path("분석_new/output").mkdir(exist_ok=True)

def save(name):
    """그래프를 분석_new/output 에 저장하고 보여준다"""
    plt.savefig(f"분석_new/output/{name}.png", dpi=110)
    plt.show()
con = duckdb.connect()
con.execute(open("분석_new/sql/00_views.sql", encoding="utf-8").read())

def q(sql):
    return con.sql(sql).df()

def show(title, sql):
    """제목과 표를 출력한다"""
    print(f"\n[{title}]")
    print(q(sql).to_string(index=False))

# 같은 날 거래가 여러 건일 때의 순서 (고정해야 결과가 재현된다)
ORDER = """tx_date, is_cancel, expire_date, payment_plan_days,
           payment_method_id, plan_list_price, actual_amount_paid, is_auto_renew"""

# %% D1. 무엇을 구독으로 세나: 결제 합치기 (근거: EDA Q2)
con.execute("""
CREATE OR REPLACE TABLE tx AS
SELECT
    * EXCLUDE (transaction_date, membership_expire_date),                    -- DuckDB 문법
    CAST(strptime(CAST(transaction_date AS VARCHAR), '%Y%m%d') AS DATE)       AS tx_date,
    CAST(strptime(CAST(membership_expire_date AS VARCHAR), '%Y%m%d') AS DATE) AS expire_date
FROM (SELECT * FROM transactions UNION SELECT * FROM transactions_v2)
""")

# %% D1-1 요금제 변경 해지 빼기 (근거: EDA Q4)
# 같은 날 가격이나 일수가 다른 요금제를 결제하면서 한 해지는 떠난 것이 아니라 바꾼 것이다.
con.execute("""
CREATE OR REPLACE TABLE tx_clean AS
SELECT *
FROM tx AS c
WHERE NOT (
    c.is_cancel = 1
    AND EXISTS (
        SELECT 1
        FROM tx AS p
        WHERE p.msno = c.msno
          AND p.tx_date = c.tx_date
          AND p.is_cancel = 0
          AND (p.plan_list_price <> c.plan_list_price
               OR p.payment_plan_days <> c.payment_plan_days)
    )
)
""")

# %% D1-2 유료만 남기기 (근거: EDA Q3, Q4)
# 만료일이 2015년 이전(1970-01-01 등)인 기록은 날짜 오류로 보고 뺀다.
# 0원 결제(무료 체험·이용권)는 구독으로 세지 않는다.
# 해지는 바로 앞의 결제가 유료일 때만 남긴다 (무료 체험의 해지를 함께 뺀다).
# 바로 앞 결제가 데이터에 없는 해지(2015년 전 결제로 추정)도 뺀다.
con.execute(f"""
CREATE OR REPLACE TABLE tx_paid AS
WITH s AS (
    SELECT
        *,
        LAST_VALUE(CASE WHEN is_cancel = 0 THEN actual_amount_paid END IGNORE NULLS) OVER (
            PARTITION BY msno ORDER BY {ORDER}
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS prev_paid                                                       -- 바로 앞 결제의 금액
    FROM tx_clean
)
SELECT * EXCLUDE (prev_paid)
FROM s
WHERE expire_date >= DATE '2015-01-01'
  AND ((is_cancel = 0 AND actual_amount_paid > 0)
       OR (is_cancel = 1 AND prev_paid > 0))
""")
show("D1 단계별 남은 거래", """
SELECT '1. 합친 결제' AS step, COUNT(*) AS n_rows, COUNT(DISTINCT msno) AS users FROM tx
UNION ALL
SELECT '2. 요금제 변경 해지 제외', COUNT(*), COUNT(DISTINCT msno) FROM tx_clean
UNION ALL
SELECT '3. 유료만', COUNT(*), COUNT(DISTINCT msno) FROM tx_paid
""")

# %% D2. 구독은 언제 끝나나: 최종 만료일마다 다음 유료 결제 붙이기
# 만료 1건 = 1행. 안 돌아온 사람도 남아야 하므로 LAG 가 아니라 LEAD 를 쓴다.
#  - 같은 날 거래가 여러 건이면 그날의 마지막 상태만 쓴다.
#  - 바로 다음 거래가 해지면 만료일이 바뀌므로, 그 해지 행에서 센다.
#  - 미리 결제해 만료일이 늘어난 경우는 gap_days <= 0 이 되어 유지로 잡힌다.
#  - 2015-01 만료는 그전 결제가 데이터에 없어 일부만 보이므로 뺀다.
# begin_date : 이 만료로 이어진 첫 결제일. 결제 직후 해지하면 행의 tx_date 는 해지일이므로,
#              앞 만료의 next_date (없으면 고객의 첫 유료 거래일) 를 쓴다.
# pay_type   : 끝나기 직전의 결제 방식 (D7)
con.execute(f"""
CREATE OR REPLACE TABLE expiry AS
WITH s AS (
    SELECT
        *,
        LEAD(tx_date)   OVER w AS next_date,
        LEAD(is_cancel) OVER w AS next_cancel,
        MIN(tx_date) OVER (PARTITION BY msno) AS first_date
    FROM tx_paid
    WINDOW w AS (PARTITION BY msno ORDER BY {ORDER})
),
e AS (
    SELECT
        * EXCLUDE (next_cancel, first_date),
        COALESCE(LAG(next_date) OVER (PARTITION BY msno ORDER BY tx_date), first_date) AS begin_date
    FROM s
    WHERE (next_date IS NULL OR next_date > tx_date)
      AND COALESCE(next_cancel, 0) = 0
)
SELECT
    *,
    next_date - expire_date AS gap_days,                                     -- 만료일부터 다음 결제까지
    CASE WHEN is_auto_renew = 1 THEN '자동' ELSE '수동' END AS pay_type
FROM e
WHERE expire_date >= DATE '2015-02-01'
""")
show("D2 만료 건수 (2017-02까지 만료)", """
SELECT pay_type, CASE WHEN is_cancel = 1 THEN '해지함' ELSE '해지 없음' END AS cancelled,
       COUNT(*) AS expirations,
       ROUND(100.0 * AVG(CASE WHEN gap_days <= 0 THEN 1 ELSE 0 END), 1) AS paid_by_expiry_pct
FROM expiry
WHERE expire_date <= DATE '2017-02-28'
GROUP BY ALL
ORDER BY pay_type, cancelled
""")

# %% D3. 며칠을 기다려야 이탈인가
# 180일을 다 볼 수 있는 만료만 쓴다 (2017-03-31 - 180일 = 2016-10-02).
cum = q("""
SELECT pay_type, d.day,
       100.0 * SUM(CASE WHEN gap_days <= d.day THEN 1 ELSE 0 END) / COUNT(*) AS pct
FROM expiry CROSS JOIN (SELECT UNNEST(range(0, 91)) AS day) AS d             -- DuckDB 문법
WHERE expire_date <= DATE '2016-10-02'
GROUP BY pay_type, d.day
ORDER BY pay_type, d.day
""")
fig, ax = plt.subplots(figsize=(10, 4.5))
for name, color in [("자동", BLUE), ("수동", ORANGE)]:
    d = cum[cum["pay_type"] == name]
    ax.plot(d["day"], d["pct"], color=color, lw=2, label=name)
    v30, v90 = d["pct"].iloc[30], d["pct"].iloc[90]
    ax.annotate(f"30일 {v30:.1f}%", (30, v30), xytext=(6, -14), textcoords="offset points", fontsize=9)
    ax.annotate(f"{name} 90일 {v90:.1f}%", (90, v90), xytext=(6, 0), textcoords="offset points", va="center", fontsize=9)
ax.axvline(30, color="#777777", lw=1, ls="--")
ax.set_xlim(0, 104)
ax.set_ylim(0, 105)
ax.set_xlabel("만료 후 일수")
ax.set_ylabel("그날까지 다시 결제한 비율 (%)")
ax.set_title("만료 후 다시 결제한 누적 비율 (점선 = 30일)", loc="left")
ax.legend(frameon=False, loc="lower right")
ax.grid(axis="y", color="#e6e6e6", lw=0.8)
ax.spines[["top", "right"]].set_visible(False)
plt.tight_layout()
save("02_D3_이탈기준일")

# %% D3-1 기준일을 바꾸면 무엇이 달라지나
# churn_pct  : 그 기준일로 본 이탈률 (보정 전)
# wrong_pct  : 이탈로 봤는데 바로 다음 30일 안에 결제한 비율 (기준이 짧다는 신호)
# caught_pct : 180일 안에 늦게 결제한 사람(1일째 이후) 중 기준일까지 들어온 비율
show("D3 기준일 비교 (30일 = KKBOX 공식 기준)", """
WITH t AS (SELECT UNNEST([7, 15, 30, 45, 60]) AS k)
SELECT
    pay_type,
    k AS grace_days,
    ROUND(100.0 * AVG(CASE WHEN gap_days IS NULL OR gap_days > k THEN 1 ELSE 0 END), 1) AS churn_pct,
    ROUND(100.0 * SUM(CASE WHEN gap_days > k AND gap_days <= k + 30 THEN 1 ELSE 0 END)
                / SUM(CASE WHEN gap_days IS NULL OR gap_days > k THEN 1 ELSE 0 END), 1) AS wrong_pct,
    ROUND(100.0 * SUM(CASE WHEN gap_days BETWEEN 1 AND k THEN 1 ELSE 0 END)
                / SUM(CASE WHEN gap_days BETWEEN 1 AND 180 THEN 1 ELSE 0 END), 1) AS caught_pct
FROM expiry CROSS JOIN t
WHERE expire_date <= DATE '2016-10-02'
GROUP BY pay_type, k
ORDER BY pay_type, k
""")

# %% D4. 판단이 어려운 기록은 어떻게 하나
# renewed : 최종 만료일 + 30일까지 유료 결제 (미리 결제 포함)
# churned : 31일째 이후 결제했거나, 30일이 지나도록 결제 없음
# unknown : 2017-03-31에 데이터가 끝나 30일을 다 못 봄
# suspect : 자동결제가 해지 기록 없이 끊겼다가 31일 이후 다시 결제됨.
#           기록 누락으로 의심해 유지로 본다 (가정. 청취 기록으로 확인하는 것은 05에서 한다).
# outcome : 누락 의심을 유지로 본 판정 (기본) / outcome_raw : 보정 전
con.execute("""
CREATE OR REPLACE TABLE expiry_judged AS
WITH j AS (
    SELECT
        *,
        CASE WHEN is_auto_renew = 1 AND is_cancel = 0 AND gap_days > 30 THEN 1 ELSE 0 END AS suspect,
        CASE
            WHEN gap_days <= 30                        THEN 'renewed'
            WHEN gap_days > 30                         THEN 'churned'
            WHEN expire_date + 30 <= DATE '2017-03-31' THEN 'churned'
            ELSE                                            'unknown'
        END AS outcome_raw
    FROM expiry
)
SELECT *, CASE WHEN suspect = 1 THEN 'renewed' ELSE outcome_raw END AS outcome
FROM j
""")
show("D4 판정 결과", """
SELECT outcome, COUNT(*) AS expirations, SUM(suspect) AS suspect,
       MIN(expire_date) AS first_expire, MAX(expire_date) AS last_expire
FROM expiry_judged
GROUP BY outcome
ORDER BY outcome
""")
show("D4 누락 의심이 몰린 만료일 (상위 5일)", """
SELECT expire_date, COUNT(*) AS suspect,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM expiry_judged
WHERE suspect = 1
GROUP BY expire_date
ORDER BY suspect DESC
LIMIT 5
""")

# %% D5. 신규와 재구독: 끊기지 않은 구독 1개 = 1행
# spell_no = 0 이면 신규, 1 이상이면 재구독.
# days_to_resub : 이탈한 구독이 끝난 날부터 다음 구독 시작까지 (재구독이 없으면 빈값)
con.execute("""
CREATE OR REPLACE TABLE spells AS
WITH x AS (
    SELECT
        *,
        COALESCE(SUM(CASE WHEN outcome = 'churned' THEN 1 ELSE 0 END) OVER (
            PARTITION BY msno ORDER BY tx_date
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS spell_no
    FROM expiry_judged
),
s AS (
    SELECT
        msno,
        spell_no,
        MIN(begin_date)                                        AS start_date,
        GREATEST(MIN(begin_date), MAX_BY(expire_date, tx_date)) AS end_date,
        COUNT(*)                                               AS expirations,     -- 이어진 만료 횟수
        MAX_BY(pay_type, tx_date)                              AS end_pay_type,    -- 끝나기 직전의 결제 방식
        MAX_BY(is_cancel, tx_date)                             AS end_by_cancel,   -- 1 = 해지로 끝남
        MAX_BY(payment_plan_days, tx_date)                     AS end_plan_days,
        MAX_BY(payment_method_id, tx_date)                     AS end_method,
        MAX_BY(outcome, tx_date)                               AS end_outcome      -- churned / renewed / unknown
    FROM x
    GROUP BY msno, spell_no
)
SELECT
    *,
    CASE WHEN spell_no = 0 THEN '신규' ELSE '재구독' END AS start_type,
    LEAD(start_date) OVER (PARTITION BY msno ORDER BY spell_no)            AS resub_date,
    LEAD(start_date) OVER (PARTITION BY msno ORDER BY spell_no) - end_date AS days_to_resub
FROM s
""")
show("D5 구독 수", """
SELECT start_type, COUNT(*) AS spells, COUNT(DISTINCT msno) AS customers,
       MIN(start_date) AS first_start, MAX(start_date) AS last_start
FROM spells
GROUP BY start_type
""")

# %% D5-1 검산
# 1) 이탈 구독 수 = 이탈 판정 만료 수
# 2) 이탈 뒤 시작한 구독은 모두 31일 이후인가 (31일보다 짧으면 재구독이 아니다)
# 3) 월말 구독자의 증감 = 신규 + 재구독 - 이탈 (2015-07 ~ 2017-02)
chk = q("""
SELECT
    (SELECT COUNT(*) FROM expiry_judged WHERE outcome = 'churned')     AS churned_expirations,
    (SELECT COUNT(*) FROM spells WHERE end_outcome = 'churned')        AS churned_spells,
    (SELECT COUNT(*) FROM spells WHERE days_to_resub <= 30)            AS resub_too_early,
    (SELECT COUNT(*) FROM spells WHERE end_outcome <> 'churned' AND end_date <= DATE '2017-02-28') AS odd_end
""")
flow = q("""
WITH m AS (
    SELECT LAST_DAY(CAST(d AS DATE)) AS month_end
    FROM generate_series(DATE '2015-06-01', DATE '2017-02-01', INTERVAL 1 MONTH) AS t(d)
),
a AS (
    SELECT month_end, COUNT(*) AS active
    FROM m JOIN spells ON start_date <= month_end AND end_date > month_end
    GROUP BY month_end
),
n AS (SELECT LAST_DAY(start_date) AS month_end, COUNT(*) AS starts FROM spells GROUP BY 1),
c AS (SELECT LAST_DAY(end_date) AS month_end, COUNT(*) AS ends FROM spells GROUP BY 1)
SELECT month_end, active, starts, ends
FROM m JOIN a USING (month_end) JOIN n USING (month_end) JOIN c USING (month_end)
ORDER BY month_end
""")
chk["max_flow_error"] = int((flow["active"].diff() - (flow["starts"] - flow["ends"])).abs().max())
print("\n[D5 검산]")
print(chk.T.rename(columns={0: "값"}).to_string())

# %% D6. 기존 라벨과 무엇이 다른가 (train.csv, 2017년 2월 만료자)
# train_v2 (3월 만료자) 는 4월 거래가 없어 30일을 다 볼 수 없으므로 쓰지 않는다.
con.execute("""
CREATE OR REPLACE TABLE label_check AS
SELECT l.msno, l.is_churn, e.pay_type, e.outcome, e.gap_days
FROM train AS l
JOIN expiry_judged AS e ON e.msno = l.msno
WHERE e.expire_date BETWEEN DATE '2017-02-01' AND DATE '2017-02-28'
QUALIFY ROW_NUMBER() OVER (PARTITION BY l.msno ORDER BY e.tx_date DESC) = 1   -- 2월의 마지막 만료
""")
show("D6 라벨과 우리 판정 (행 = 우리, 열 = 라벨)", """
SELECT
    pay_type,
    outcome AS ours,
    SUM(CASE WHEN is_churn = 0 THEN 1 ELSE 0 END) AS label_stay,
    SUM(CASE WHEN is_churn = 1 THEN 1 ELSE 0 END) AS label_churn,
    SUM(CASE WHEN is_churn = 1 AND gap_days <= 0 THEN 1 ELSE 0 END) AS label_churn_but_paid_by_expiry
FROM label_check
GROUP BY pay_type, outcome
ORDER BY pay_type, outcome
""")
show("D6 라벨이 이탈이라 한 고객 중 우리 판정은 유지", """
SELECT
    SUM(is_churn) AS label_churn,
    SUM(CASE WHEN is_churn = 1 AND outcome = 'renewed' THEN 1 ELSE 0 END) AS ours_renewed,
    ROUND(100.0 * SUM(CASE WHEN is_churn = 1 AND outcome = 'renewed' THEN 1 ELSE 0 END) / SUM(is_churn), 1) AS pct
FROM label_check
""")

# %% D6-1 예시: 만료 전에 195일권을 미리 산 고객 (라벨은 이탈)
show("D6 예시 고객의 유료 결제", """
SELECT LEFT(t.msno, 5) AS msno, t.tx_date, t.payment_plan_days, t.actual_amount_paid, t.expire_date, l.is_churn AS label
FROM tx_paid AS t
JOIN train AS l ON l.msno = t.msno
WHERE t.msno LIKE 'S0VlF%' AND t.tx_date >= DATE '2016-12-01'
ORDER BY t.tx_date
""")

# %% D7. 자동과 수동
# 같은 정의로 세고, 끝나기 직전의 결제 방식으로 나눈다 (한 고객이 두 방식을 다 쓸 수 있다).
show("D7 자동과 수동의 이탈 (2017-02까지 만료)", """
SELECT
    pay_type,
    COUNT(*) AS expirations,
    SUM(CASE WHEN outcome = 'churned' THEN 1 ELSE 0 END) AS churned,
    ROUND(100.0 * AVG(CASE WHEN outcome = 'churned' THEN 1 ELSE 0 END), 1)     AS churn_pct,
    ROUND(100.0 * AVG(CASE WHEN outcome_raw = 'churned' THEN 1 ELSE 0 END), 1) AS churn_raw_pct
FROM expiry_judged
WHERE expire_date <= DATE '2017-02-28'
GROUP BY pay_type
ORDER BY pay_type
""")
show("D7 이탈한 구독은 무엇으로 끝났나 (2017-02까지)", """
SELECT
    end_pay_type,
    CASE WHEN end_by_cancel = 1 THEN '해지' ELSE '결제 안 함' END AS ended_by,
    COUNT(*) AS churned_spells,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY end_pay_type), 1) AS pct
FROM spells
WHERE end_outcome = 'churned' AND end_date <= DATE '2017-02-28'
GROUP BY end_pay_type, end_by_cancel
ORDER BY end_pay_type, churned_spells DESC
""")

# %% 저장: 03~05 는 이 두 파일만 읽는다
con.execute("COPY expiry_judged TO 'data/new_expiry.parquet' (FORMAT parquet)")
con.execute("COPY spells TO 'data/new_spells.parquet' (FORMAT parquet)")
show("저장한 파일", """
SELECT 'data/new_expiry.parquet' AS file, COUNT(*) AS n_rows FROM read_parquet('data/new_expiry.parquet')
UNION ALL
SELECT 'data/new_spells.parquet', COUNT(*) FROM read_parquet('data/new_spells.parquet')
""")
