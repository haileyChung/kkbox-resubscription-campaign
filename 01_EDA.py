"""01. EDA: 분석용 데이터 살펴보기

Q1. 테이블은 무엇이고 어떻게 이어지나
Q2. 결제 테이블 두 개를 합쳐도 되나
Q3. 무료(0원) 결제가 얼마나 섞였나
Q4. 이상한 값이 있나
Q5. 자동결제와 수동결제는 얼마나 다른가
Q6. 결제 주기는 어떤가

VS Code 에서 셀(# %%) 단위로 위에서부터 실행한다. 그래프는 분석_new/output 에 저장된다.
"""
# %% 준비
import os
from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
import pandas as pd

pd.set_option("display.max_rows", 200)
plt.rcParams["font.family"] = "Malgun Gothic"
plt.rcParams["axes.unicode_minus"] = False
BLUE, ORANGE, GRAY = "#2a78d6", "#eb6834", "#777777"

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

def clean(ax):
    """그래프 공통 모양"""
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e6e6e6", lw=0.8)
    ax.set_axisbelow(True)

def month_ticks(ax, months):
    """월 축은 3개월마다 하나씩 표시"""
    ax.set_xticks(range(0, len(months), 3), list(months)[::3], rotation=45, fontsize=8)

# %% Q1. 테이블은 무엇이고 어떻게 이어지나
# Q1-1 생김새
for t in ["members", "transactions", "transactions_v2", "user_logs_v2", "train"]:
    print(t)
    print(q(f"SELECT * FROM {t} LIMIT 3").to_string(index=False))
    print()

# %% Q1-2 행 수, 고객 수, 기간
q("""
SELECT 'members (가입일)' AS tbl, COUNT(*) AS n_rows, COUNT(DISTINCT msno) AS users,
       MIN(registration_init_time) AS first_date, MAX(registration_init_time) AS last_date FROM members
UNION ALL
SELECT 'transactions', COUNT(*), COUNT(DISTINCT msno), MIN(transaction_date), MAX(transaction_date) FROM transactions
UNION ALL
SELECT 'transactions_v2', COUNT(*), COUNT(DISTINCT msno), MIN(transaction_date), MAX(transaction_date) FROM transactions_v2
UNION ALL
SELECT 'user_logs (30GB)', COUNT(*), NULL, MIN(date), MAX(date) FROM user_logs
UNION ALL
SELECT 'user_logs_v2', COUNT(*), COUNT(DISTINCT msno), MIN(date), MAX(date) FROM user_logs_v2
UNION ALL
SELECT 'train (라벨, 2017-02 만료)', COUNT(*), COUNT(DISTINCT msno), NULL, NULL FROM train
UNION ALL
SELECT 'train_v2 (라벨, 2017-03 만료)', COUNT(*), COUNT(DISTINCT msno), NULL, NULL FROM train_v2
""")

# %% Q1-3 결제 고객은 다른 테이블과 얼마나 이어지나
# 왜: 회원 정보가 없는 고객이 많으면, 나이·성별 비교는 일부 고객의 이야기다.
q("""
WITH pay AS (
    SELECT msno FROM transactions
    UNION
    SELECT msno FROM transactions_v2
),
logs_201703 AS (SELECT DISTINCT msno FROM user_logs_v2)
SELECT '결제 고객 → 회원 정보' AS link, COUNT(*) AS users, COUNT(m.msno) AS matched,
       ROUND(100.0 * COUNT(m.msno) / COUNT(*), 1) AS matched_pct
FROM pay LEFT JOIN members AS m ON m.msno = pay.msno
UNION ALL
SELECT '라벨(train) → 결제', COUNT(*), COUNT(pay.msno), ROUND(100.0 * COUNT(pay.msno) / COUNT(*), 1)
FROM train AS y LEFT JOIN pay ON pay.msno = y.msno
UNION ALL
SELECT '라벨(train) → 회원 정보', COUNT(*), COUNT(m.msno), ROUND(100.0 * COUNT(m.msno) / COUNT(*), 1)
FROM train AS y LEFT JOIN members AS m ON m.msno = y.msno
UNION ALL
SELECT '2017-03에 들은 고객 → 결제', COUNT(*), COUNT(pay.msno), ROUND(100.0 * COUNT(pay.msno) / COUNT(*), 1)
FROM logs_201703 AS l LEFT JOIN pay ON pay.msno = l.msno
""")

# %% Q1-4 회원 정보는 얼마나 비어 있나 (결제 기록이 있는 회원)
q("""
WITH pay AS (
    SELECT msno FROM transactions
    UNION
    SELECT msno FROM transactions_v2
)
SELECT
    COUNT(*) AS members,
    ROUND(100.0 * AVG(CASE WHEN gender IS NULL THEN 1 ELSE 0 END), 1)                AS gender_null_pct,
    ROUND(100.0 * AVG(CASE WHEN bd = 0 THEN 1 ELSE 0 END), 1)                        AS age_zero_pct,
    ROUND(100.0 * AVG(CASE WHEN bd <> 0 AND bd NOT BETWEEN 10 AND 99 THEN 1 ELSE 0 END), 2) AS age_odd_pct,
    ROUND(100.0 * AVG(CASE WHEN registration_init_time < 20150101 THEN 1 ELSE 0 END), 1)    AS joined_before_2015_pct
FROM members
JOIN pay USING (msno)
""")

# %% Q2. 결제 테이블 두 개를 합쳐도 되나
# 왜: 겹치는 행이 있으면 같은 결제를 두 번 센다.
print("두 테이블에 똑같이 있는 행:", q("""
SELECT COUNT(*) AS n
FROM (SELECT * FROM transactions INTERSECT SELECT * FROM transactions_v2)
""")["n"][0])
print("transactions 안에서 완전히 같은 행(중복):", q("""
SELECT (SELECT COUNT(*) FROM transactions)
     - (SELECT COUNT(*) FROM (SELECT DISTINCT * FROM transactions)) AS n
""")["n"][0])

# UNION 은 모든 값이 같은 행을 하나로 합친다. 이후 결제는 모두 tx 를 쓴다.
con.execute("""
CREATE OR REPLACE TABLE tx AS
SELECT
    * EXCLUDE (transaction_date, membership_expire_date),                    -- DuckDB 문법
    CAST(strptime(CAST(transaction_date AS VARCHAR), '%Y%m%d') AS DATE)       AS tx_date,
    CAST(strptime(CAST(membership_expire_date AS VARCHAR), '%Y%m%d') AS DATE) AS expire_date
FROM (SELECT * FROM transactions UNION SELECT * FROM transactions_v2)
""")
q("SELECT COUNT(*) AS n_rows, COUNT(DISTINCT msno) AS users, MIN(tx_date), MAX(tx_date) FROM tx")

# %% Q2-1 월별 거래 수: 어느 테이블에서 왔나
# 왜: 한 테이블에서 다른 테이블로 넘어가는 달에 거래가 비거나 튀는지 본다.
src = q("""
SELECT STRFTIME(strptime(CAST(transaction_date AS VARCHAR), '%Y%m%d'), '%Y-%m') AS month,
       SUM(v1) AS v1, SUM(v2) AS v2
FROM (
    SELECT transaction_date, 1 AS v1, 0 AS v2 FROM transactions
    UNION ALL
    SELECT transaction_date, 0, 1 FROM transactions_v2
)
GROUP BY month
ORDER BY month
""")
fig, ax = plt.subplots(figsize=(11, 4))
ax.bar(src["month"], src["v1"] / 1e4, color=BLUE, label="transactions")
ax.bar(src["month"], src["v2"] / 1e4, bottom=src["v1"] / 1e4, color=ORANGE, label="transactions_v2")
month_ticks(ax, src["month"])
ax.margins(y=0.18)
ax.legend(frameon=False, ncol=2, loc="upper left")
ax.set_ylabel("거래 (만 건)")
ax.set_title("월별 거래 수와 출처", loc="left")
clean(ax)
plt.tight_layout()
save("01_Q2-1_월별거래출처")

# %% Q3. 무료(0원) 결제가 얼마나 섞였나
# 왜: 무료가 끝난 것을 유료 고객의 이탈로 세면 안 된다. 먼저 얼마나, 언제 있는지 본다.
monthly = q("""
SELECT
    STRFTIME(tx_date, '%Y-%m') AS month,
    SUM(CASE WHEN is_cancel = 0 AND is_auto_renew = 1 AND actual_amount_paid > 0 THEN 1 ELSE 0 END) AS paid_auto,
    SUM(CASE WHEN is_cancel = 0 AND is_auto_renew = 0 AND actual_amount_paid > 0 THEN 1 ELSE 0 END) AS paid_manual,
    SUM(CASE WHEN is_cancel = 0 AND is_auto_renew = 1 AND actual_amount_paid = 0 THEN 1 ELSE 0 END) AS free_auto,
    SUM(CASE WHEN is_cancel = 0 AND is_auto_renew = 0 AND actual_amount_paid = 0 THEN 1 ELSE 0 END) AS free_manual,
    SUM(is_cancel) AS cancels
FROM tx
GROUP BY month
ORDER BY month
""")
names = {"paid_auto": "유료 자동결제", "paid_manual": "유료 수동결제",
         "free_auto": "0원 자동결제", "free_manual": "0원 수동결제"}
fig, axes = plt.subplots(2, 2, figsize=(15, 7.5))
for ax, (col, name) in zip(axes.flat, names.items()):
    ax.bar(monthly["month"], monthly[col] / 1e4, color=BLUE)
    month_ticks(ax, monthly["month"])
    ax.set_title(name, loc="left")
    ax.set_ylabel("만 건")
    clean(ax)
plt.suptitle("월별 결제 건수 (해지 제외, 축 범위는 그래프마다 다름)")
plt.tight_layout()
save("01_Q3_월별결제건수")

# %% Q3-1 0원 결제는 어떤 상품인가
q("""
SELECT
    CASE WHEN is_auto_renew = 1 THEN '자동' ELSE '수동' END AS pay_type,
    payment_plan_days, payment_method_id, plan_list_price,
    COUNT(*) AS n_rows,
    MIN(tx_date) AS first_date,
    MAX(tx_date) AS last_date
FROM tx
WHERE is_cancel = 0 AND actual_amount_paid = 0
GROUP BY ALL                                                                 -- DuckDB 문법
ORDER BY n_rows DESC
LIMIT 8
""")

# %% Q3-2 첫 거래가 0원인 고객은 바로 다음에 무엇을 했나
# 같은 날 거래가 여러 건이면 순서를 고정해야 결과가 재현된다.
q("""
WITH s AS (
    SELECT
        *,
        ROW_NUMBER()             OVER w AS rn,
        LEAD(is_cancel)          OVER w AS next_cancel,
        LEAD(actual_amount_paid) OVER w AS next_paid
    FROM tx
    WINDOW w AS (
        PARTITION BY msno
        ORDER BY tx_date, is_cancel, expire_date, payment_plan_days,
                 payment_method_id, plan_list_price, actual_amount_paid, is_auto_renew
    )
)
SELECT
    CASE WHEN is_auto_renew = 1 THEN '0원 자동' ELSE '0원 수동' END AS first_tx,
    CASE WHEN next_cancel = 1 THEN '해지'
         WHEN next_paid > 0   THEN '유료 결제'
         WHEN next_paid = 0   THEN '또 0원 결제'
         ELSE                      '다음 거래 없음' END AS next_tx,
    COUNT(*) AS customers,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY is_auto_renew), 1) AS pct
FROM s
WHERE rn = 1 AND is_cancel = 0 AND actual_amount_paid = 0
GROUP BY is_auto_renew, next_tx
ORDER BY first_tx, customers DESC
""")

# %% Q4. 이상한 값이 있나
# 왜: 구독 기간은 결제일과 만료일로 정하므로, 날짜와 요금제가 이상한 행부터 알아야 한다.
q("""
WITH d AS (                                              -- 같은 날 거래가 2건 이상인 고객-날짜
    SELECT msno, tx_date FROM tx GROUP BY msno, tx_date HAVING COUNT(*) > 1
)
SELECT '전체 거래' AS item, COUNT(*) AS n_rows FROM tx
UNION ALL SELECT '해지가 아닌데 만료일이 결제일보다 앞', COUNT(*) FROM tx WHERE is_cancel = 0 AND expire_date < tx_date
UNION ALL SELECT '만료일이 2015년 이전', COUNT(*) FROM tx WHERE expire_date < DATE '2015-01-01'
UNION ALL SELECT '만료일이 2018-04 이후', COUNT(*) FROM tx WHERE expire_date >= DATE '2018-04-01'
UNION ALL SELECT '요금제 0일', COUNT(*) FROM tx WHERE payment_plan_days = 0
UNION ALL SELECT '요금제 0일인데 유료', COUNT(*) FROM tx WHERE payment_plan_days = 0 AND actual_amount_paid > 0
UNION ALL SELECT '정가 0원인데 유료', COUNT(*) FROM tx WHERE plan_list_price = 0 AND actual_amount_paid > 0
UNION ALL SELECT '같은 날 거래가 2건 이상 (고객-날짜 수)', COUNT(*) FROM d
UNION ALL SELECT '해지이면서 같은 날 다른 요금제 결제 (요금제 변경)', COUNT(*)
FROM tx AS c
WHERE c.is_cancel = 1
  AND EXISTS (SELECT 1 FROM tx AS p
              WHERE p.msno = c.msno AND p.tx_date = c.tx_date AND p.is_cancel = 0
                AND (p.plan_list_price <> c.plan_list_price OR p.payment_plan_days <> c.payment_plan_days))
""")

# %% Q4-1 요금제 0일과 해지는 언제 몰려 있나
odd = q("""
SELECT STRFTIME(tx_date, '%Y-%m') AS month,
       SUM(CASE WHEN payment_plan_days = 0 THEN 1 ELSE 0 END) AS plan0,
       SUM(is_cancel) AS cancels
FROM tx
GROUP BY month
ORDER BY month
""")
fig, axes = plt.subplots(1, 2, figsize=(15, 4))
for ax, (col, name) in zip(axes, {"plan0": "요금제 0일 거래", "cancels": "해지 거래"}.items()):
    ax.bar(odd["month"], odd[col] / 1e4, color=BLUE)
    month_ticks(ax, odd["month"])
    ax.set_title(f"월별 {name}", loc="left")
    ax.set_ylabel("만 건")
    clean(ax)
plt.tight_layout()
save("01_Q4-1_요금제0일과해지")

# %% Q4-2 요금제 0일 거래는 실제로 며칠짜리인가 (만료일 - 결제일)
# 왜: 요금제 일수가 비어 있어도 만료일이 정상이면 구독 기간은 만료일로 알 수 있다.
q("""
SELECT expire_date - tx_date AS days, COUNT(*) AS n_rows,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM tx
WHERE payment_plan_days = 0 AND is_cancel = 0
GROUP BY days
ORDER BY n_rows DESC
LIMIT 8
""")

# %% Q5. 자동결제와 수동결제는 얼마나 다른가 (유료, 해지 제외)
q("""
SELECT
    CASE WHEN is_auto_renew = 1 THEN '자동' ELSE '수동' END AS pay_type,
    COUNT(*) AS payments,
    COUNT(DISTINCT msno) AS users,
    ROUND(1.0 * COUNT(*) / COUNT(DISTINCT msno), 1) AS payments_per_user,
    MEDIAN(actual_amount_paid) AS median_paid,
    ROUND(100.0 * AVG(CASE WHEN payment_plan_days IN (30, 31) THEN 1 ELSE 0 END), 1) AS plan_30_31_pct,
    ROUND(100.0 * AVG(CASE WHEN payment_plan_days >= 60 THEN 1 ELSE 0 END), 1)        AS plan_60plus_pct
FROM tx
WHERE is_cancel = 0 AND actual_amount_paid > 0
GROUP BY is_auto_renew
ORDER BY payments DESC
""")

# %% Q5-1 결제수단, 요금제 일수, 결제액의 구성
def mix(col, n=6):
    """결제 방식별 구성비. 전체에서 많은 값 n개"""
    return q(f"""
    WITH b AS (
        SELECT is_auto_renew, {col} AS v FROM tx WHERE is_cancel = 0 AND actual_amount_paid > 0
    ),
    t AS (SELECT v FROM b GROUP BY v ORDER BY COUNT(*) DESC LIMIT {n})
    SELECT CAST(v AS VARCHAR) AS value,
           100.0 * SUM(CASE WHEN is_auto_renew = 1 THEN 1 ELSE 0 END)
                 / (SELECT COUNT(*) FROM b WHERE is_auto_renew = 1) AS auto_pct,
           100.0 * SUM(CASE WHEN is_auto_renew = 0 THEN 1 ELSE 0 END)
                 / (SELECT COUNT(*) FROM b WHERE is_auto_renew = 0) AS manual_pct
    FROM b JOIN t USING (v)
    GROUP BY v
    ORDER BY COUNT(*) DESC
    """)

fig, axes = plt.subplots(1, 3, figsize=(18, 4.5))
for ax, (col, name) in zip(axes, {"payment_method_id": "결제수단", "payment_plan_days": "요금제 일수",
                                  "actual_amount_paid": "결제액"}.items()):
    d = mix(col)
    x = range(len(d))
    b1 = ax.bar([i - 0.2 for i in x], d["auto_pct"], width=0.38, color=BLUE, label="자동")
    b2 = ax.bar([i + 0.2 for i in x], d["manual_pct"], width=0.38, color=ORANGE, label="수동")
    for b in (b1, b2):
        ax.bar_label(b, fmt="%.0f", padding=2, fontsize=8)
    ax.set_xticks(x, d["value"])
    ax.set_title(f"{name} (전체에서 많은 6개)", loc="left")
    ax.set_ylabel("결제 건 중 비율 (%)")
    ax.margins(y=0.15)
    ax.legend(frameon=False)
    clean(ax)
plt.tight_layout()
save("01_Q5-1_자동수동구성")

# %% Q5-2 한 고객이 두 방식을 모두 쓰나
q("""
WITH u AS (
    SELECT msno, MIN(is_auto_renew) AS min_auto, MAX(is_auto_renew) AS max_auto
    FROM tx
    WHERE is_cancel = 0 AND actual_amount_paid > 0
    GROUP BY msno
)
SELECT CASE WHEN min_auto = 1 THEN '자동만' WHEN max_auto = 0 THEN '수동만' ELSE '둘 다' END AS customer_type,
       COUNT(*) AS customers,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM u
GROUP BY customer_type
ORDER BY customers DESC
""")

# %% Q6. 결제 주기는 어떤가 (유료, 해지 제외)
# Q6-1 결제하면 며칠짜리 구독이 되나: 만료일 - 결제일
# 미리 결제하면 남은 기간에 이어 붙으므로 요금제 일수보다 길 수 있다.
span = q("""
SELECT is_auto_renew, expire_date - tx_date AS days,
       100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY is_auto_renew) AS pct
FROM tx
WHERE is_cancel = 0 AND actual_amount_paid > 0
GROUP BY is_auto_renew, days
QUALIFY days BETWEEN 0 AND 70                                                -- DuckDB 문법
ORDER BY days
""")
fig, axes = plt.subplots(1, 2, figsize=(15, 4))
for ax, (v, name, color) in zip(axes, [(1, "자동", BLUE), (0, "수동", ORANGE)]):
    d = span[span["is_auto_renew"] == v]
    ax.bar(d["days"], d["pct"], color=color, width=0.8)
    ax.set_title(f"{name}결제: 만료일 - 결제일 (0~70일 표시, 결제의 {d['pct'].sum():.1f}%)", loc="left")
    ax.set_xlabel("일")
    ax.set_ylabel("결제 중 비율 (%)")
    clean(ax)
plt.tight_layout()
save("01_Q6_결제주기")

# %% Q6-2 만료일을 기준으로 며칠째에 다음 유료 결제를 하나
# 0 이하는 만료 전이나 당일에 결제한 것이다. 여기서는 분포만 보고, 며칠부터 이탈인지는 02에서 정한다.
# 해지로 만료일이 앞당겨진 것은 아직 반영하지 않는다 (02에서 최종 만료일을 만든다).
# 만료 후 180일을 다 볼 수 있는 결제만 쓴다 (2017-03-31 - 180일 = 2016-10-02).
con.execute("""
CREATE OR REPLACE TABLE next_pay AS
WITH p AS (                                              -- 고객의 하루 = 1행
    SELECT msno, tx_date, MAX(expire_date) AS expire_date, MAX_BY(is_auto_renew, expire_date) AS is_auto_renew
    FROM tx
    WHERE is_cancel = 0 AND actual_amount_paid > 0
    GROUP BY msno, tx_date
)
SELECT *, LEAD(tx_date) OVER (PARTITION BY msno ORDER BY tx_date) - expire_date AS gap_days
FROM p
""")
gap = q("""
SELECT is_auto_renew, gap_days,
       100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY is_auto_renew) AS pct
FROM next_pay
WHERE expire_date BETWEEN DATE '2015-02-01' AND DATE '2016-10-02'
GROUP BY is_auto_renew, gap_days
QUALIFY gap_days BETWEEN -30 AND 60                                          -- 분모: 다음 결제가 없는 것도 포함
ORDER BY gap_days
""")
fig, axes = plt.subplots(2, 2, figsize=(15, 8))
for row, (v, name, color) in zip(axes, [(1, "자동", BLUE), (0, "수동", ORANGE)]):
    d = gap[gap["is_auto_renew"] == v]
    late = d[d["gap_days"] >= 1]
    for ax, part, title in [(row[0], d, f"{name}결제: 만료일 기준 다음 결제일 (-30~60일)"),
                            (row[1], late, f"{name}결제: 만료 후만 확대 (1~60일)")]:
        ax.bar(part["gap_days"], part["pct"], color=color, width=0.8)
        ax.set_title(title, loc="left")
        ax.set_xlabel("만료일로부터 며칠 (0 = 만료일)")
        ax.set_ylabel("결제 중 비율 (%)")
        clean(ax)
plt.suptitle("다음 유료 결제까지 걸린 날 (축 범위는 그래프마다 다름)")
plt.tight_layout()
save("01_Q6-2_다음결제까지일수")

# %% Q6-3 구간으로 묶은 표
q("""
SELECT
    CASE WHEN is_auto_renew = 1 THEN '자동' ELSE '수동' END AS pay_type,
    COUNT(*) AS payments,
    ROUND(100.0 * AVG(CASE WHEN gap_days <= 0 THEN 1 ELSE 0 END), 1)               AS by_expiry_pct,
    ROUND(100.0 * AVG(CASE WHEN gap_days BETWEEN 1 AND 30 THEN 1 ELSE 0 END), 1)   AS d1_30_pct,
    ROUND(100.0 * AVG(CASE WHEN gap_days BETWEEN 31 AND 60 THEN 1 ELSE 0 END), 1)  AS d31_60_pct,
    ROUND(100.0 * AVG(CASE WHEN gap_days BETWEEN 61 AND 180 THEN 1 ELSE 0 END), 1) AS d61_180_pct,
    ROUND(100.0 * AVG(CASE WHEN gap_days > 180 THEN 1 ELSE 0 END), 1)              AS d181_pct,
    ROUND(100.0 * AVG(CASE WHEN gap_days IS NULL THEN 1 ELSE 0 END), 1)            AS no_next_pct
FROM next_pay
WHERE expire_date BETWEEN DATE '2015-02-01' AND DATE '2016-10-02'
GROUP BY is_auto_renew
ORDER BY payments DESC
""")
