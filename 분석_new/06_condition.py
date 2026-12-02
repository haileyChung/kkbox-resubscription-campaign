"""06. 조건: 무엇으로 돌아오고, 어떻게 돌아온 사람이 남나

02_definition.py 가 저장한 파일을 읽는다. 무료 이용권(E3)만 원본 결제에서 찾는다.

E1. 재구독할 때 결제 방식과 요금제를 바꾸나 (이어서 갱신한 사람과 비교)
E2. 재구독한 사람은 180일 뒤에도 남아 있나 (돌아온 방식별)
E3. 확인: 이탈 후 무료 이용권을 받은 사람은 더 돌아왔나

VS Code 에서 셀(# %%) 단위로 위에서부터 실행한다. 그래프는 분석_new/output 에 저장된다.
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
BLUE, ORANGE, LIGHT = "#2a78d6", "#eb6834", "#9dc8f7"

here = Path(globals().get("__file__", Path.cwd())).resolve()
os.chdir(next(p for p in [here, *here.parents] if (p / "분석_new").exists() and (p / "data").exists()))
Path("분석_new/output").mkdir(exist_ok=True)
con = duckdb.connect()
con.execute(open("분석_new/sql/00_views.sql", encoding="utf-8").read())
con.execute("CREATE VIEW expiry AS SELECT * FROM read_parquet('data/new_expiry.parquet')")
con.execute("CREATE VIEW spells AS SELECT * FROM read_parquet('data/new_spells.parquet')")

def q(sql):
    return con.sql(sql).df()

def show(title, sql):
    print(f"\n[{title}]")
    print((q(sql) if isinstance(sql, str) else sql).to_string(index=False))

def finish(fig, ax_list, name):
    """그래프 공통 모양 + 저장"""
    for ax in ax_list:
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#e6e6e6", lw=0.8)
        ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(f"분석_new/output/{name}.png", dpi=110)
    plt.show()

TRACK = """CASE WHEN {t} = '자동' THEN '자동' WHEN {d} IN (30, 31) THEN '수동 30일권'
                WHEN {d} >= 180 THEN '수동 장기권' ELSE '수동 기타' END"""

# %% E1. 재구독할 때 결제 방식과 요금제를 바꾸나
# 바꾸는 비율은 이어서 갱신한 사람도 어느 정도 있으므로, 나란히 비교해야 의미가 있다.
# 재구독 = 이탈 후 31~180일에 다시 결제, 갱신 = 30일 안에 이어서 결제 (누락 의심 제외)
con.execute(f"""
CREATE OR REPLACE TABLE nxt AS
WITH x AS (
    SELECT
        *,
        LEAD(pay_type)          OVER w AS next_type,
        LEAD(payment_plan_days) OVER w AS next_plan,
        LEAD(payment_method_id) OVER w AS next_method
    FROM expiry
    WINDOW w AS (PARTITION BY msno ORDER BY tx_date)
)
SELECT *, {TRACK.format(t='pay_type', d='payment_plan_days')} AS track,
       CASE WHEN outcome = 'churned' THEN '재구독' ELSE '갱신' END AS kind
FROM x
WHERE next_type IS NOT NULL AND suspect = 0
  AND expire_date <= DATE '2016-10-02'
  AND (outcome = 'renewed' OR (outcome = 'churned' AND gap_days <= 180))
""")
e1 = q("""
SELECT track, kind, COUNT(*) AS n,
       ROUND(100.0 * AVG(CASE WHEN next_type = '자동' THEN 1 ELSE 0 END), 1)              AS to_auto_pct,
       ROUND(100.0 * AVG(CASE WHEN next_method <> payment_method_id THEN 1 ELSE 0 END), 1) AS method_changed_pct,
       ROUND(100.0 * AVG(CASE WHEN next_type = '수동' AND next_plan IN (30, 31) THEN 1 ELSE 0 END), 1) AS to_manual30_pct,
       ROUND(100.0 * AVG(CASE WHEN next_type = '수동' AND next_plan >= 180 THEN 1 ELSE 0 END), 1)      AS to_manual_long_pct
FROM nxt
WHERE track <> '수동 기타'
GROUP BY track, kind
ORDER BY track, kind
""")
show("E1 다음 결제의 방식과 요금제", e1)
fig, ax = plt.subplots(figsize=(9, 4.2))
tracks = ["자동", "수동 30일권", "수동 장기권"]
for j, (kind, color) in enumerate([("갱신", LIGHT), ("재구독", BLUE)]):
    v = e1[e1["kind"] == kind].set_index("track")["to_auto_pct"].reindex(tracks)
    bars = ax.bar([i + (j - 0.5) * 0.38 for i in range(3)], v, width=0.36, color=color, label=kind)
    ax.bar_label(bars, fmt="%.1f%%", padding=2, fontsize=9)
ax.set_xticks(range(3), tracks)
ax.set_xlabel("트랙 (직전 결제)")
ax.set_ylabel("다음 결제가 자동결제인 비율 (%)")
ax.set_title("갱신과 재구독: 다음 결제가 자동결제인 비율", loc="left")
ax.margins(y=0.12)
ax.legend(frameon=False)
finish(fig, [ax], "06_E1_자동으로전환")

# %% E2. 재구독한 사람은 180일 뒤에도 남아 있나
# 돌아온 날부터 180일 뒤에 구독이 이어지고 있는 비율. 2016-09-01 까지 시작한 구독만 쓴다.
# 장기권은 180일이 자동으로 이어지므로 따로 나눈다. 비교를 위해 신규도 함께 본다.
con.execute(f"""
CREATE OR REPLACE TABLE starts AS
WITH f AS (                                              -- 각 구독의 첫 결제
    SELECT e.msno, e.begin_date, e.pay_type AS start_type_pay, e.payment_plan_days AS start_plan
    FROM expiry AS e
),
s AS (
    SELECT s.*,
           LAG(end_pay_type)  OVER w AS prev_type,
           LAG(end_plan_days) OVER w AS prev_plan,
           LAG(days_to_resub) OVER w AS came_back_after
    FROM spells AS s
    WINDOW w AS (PARTITION BY msno ORDER BY spell_no)
)
SELECT
    s.msno, s.start_type, s.start_date, s.end_date, s.came_back_after, s.spell_no,
    CASE WHEN s.spell_no > 0 THEN {TRACK.format(t='s.prev_type', d='s.prev_plan')} END AS track,
    {TRACK.format(t='f.start_type_pay', d='f.start_plan')} AS came_as,
    CASE WHEN s.end_date > s.start_date + 180 THEN 1 ELSE 0 END AS alive180
FROM s
JOIN f ON f.msno = s.msno AND f.begin_date = s.start_date
WHERE s.start_date BETWEEN DATE '2015-07-01' AND DATE '2016-09-01'
QUALIFY ROW_NUMBER() OVER (PARTITION BY s.msno, s.spell_no ORDER BY f.start_plan) = 1
""")
show("E2 시작한 방식별 180일 뒤 구독 유지 (신규와 재구독)", """
SELECT start_type, came_as, COUNT(*) AS n, ROUND(100.0 * AVG(alive180), 1) AS alive180_pct
FROM starts
WHERE came_as <> '수동 기타'
GROUP BY start_type, came_as
ORDER BY came_as, start_type
""")
show("E2 트랙(떠나기 전) x 돌아온 방식별 180일 뒤 유지", """
SELECT track, came_as, COUNT(*) AS n, ROUND(100.0 * AVG(alive180), 1) AS alive180_pct
FROM starts
WHERE start_type = '재구독' AND track IN ('자동', '수동 30일권') AND came_as <> '수동 기타'
GROUP BY track, came_as
HAVING COUNT(*) >= 300
ORDER BY track, came_as
""")
show("E2 며칠 만에 돌아왔나에 따른 180일 뒤 유지 (같은 방식으로 돌아온 사람)", """
SELECT track,
       CASE WHEN came_back_after <= 60 THEN '1) 31~60일' WHEN came_back_after <= 90 THEN '2) 61~90일'
            WHEN came_back_after <= 180 THEN '3) 91~180일' ELSE '4) 181일 이상' END AS came_back,
       COUNT(*) AS n, ROUND(100.0 * AVG(alive180), 1) AS alive180_pct
FROM starts
WHERE start_type = '재구독' AND track IN ('자동', '수동 30일권') AND came_as = track
GROUP BY track, came_back
ORDER BY track, came_back
""")

# %% E2-1 수동 30일권에서 떠난 사람: 자동으로 돌아온 사람과 비슷한 조건끼리 비교
# 몇 번째 이탈 x 며칠 만에 돌아왔나 x 돌아온 분기가 같은 칸끼리 비교해 칸 크기로 가중평균한다.
# 자동을 고른 사람은 원래 오래 쓸 마음이 있었을 수 있으므로, 남아도 인과가 아니다.
show("E2 조건을 맞춘 비교 (표본 30명 미만 칸 제외)", """
WITH c AS (
    SELECT LEAST(spell_no, 3) AS nth,
           CASE WHEN came_back_after <= 60 THEN 1 WHEN came_back_after <= 90 THEN 2 WHEN came_back_after <= 180 THEN 3 ELSE 4 END AS b,
           DATE_TRUNC('quarter', start_date) AS qtr, came_as, COUNT(*) AS n, AVG(alive180) AS r
    FROM starts
    WHERE start_type = '재구독' AND track = '수동 30일권' AND came_as IN ('자동', '수동 30일권')
    GROUP BY 1, 2, 3, 4
),
w AS (SELECT nth, b, qtr, SUM(n) AS cell_n FROM c GROUP BY 1, 2, 3 HAVING COUNT(*) = 2 AND MIN(n) >= 30)
SELECT came_as, SUM(n) AS customers,
       ROUND(100.0 * SUM(r * n) / SUM(n), 1) AS raw_pct,
       ROUND(100.0 * SUM(r * cell_n) / SUM(cell_n), 1) AS adjusted_pct
FROM c JOIN w USING (nth, b, qtr)
GROUP BY came_as
ORDER BY came_as
""")

# %% E3. 확인: 이탈 후 무료 이용권을 받은 사람은 더 돌아왔나
# 받은 사람 : 이탈한 지 31~180일째에 0원 수동결제(무료 이용권)를 처음 받은 사람
# 비교 대상 : 트랙, 이탈한 날, 몇 번째 이탈(1 / 2 이상)이 같고, 그날까지 재구독도 이용권도 없던 사람
#             (나중에 받는 사람도 그날까지는 비교 대상이다)
# 결과      : 받은 날 다음 날부터 90일 안의 유료 재구독
# 받은 사람이 스스로 신청했을 수 있어 인과는 아니다.
# 원본 결제(CSV)는 읽는 데 오래 걸리므로, 0원 수동결제(무료 이용권)만 한 번 뽑아 free_tx 로 두고 E5, E6에서도 다시 쓴다.
con.execute("""
CREATE OR REPLACE TABLE free_tx AS
SELECT msno, payment_method_id, payment_plan_days, plan_list_price,
       CAST(strptime(CAST(transaction_date AS VARCHAR), '%Y%m%d') AS DATE)       AS tx_date,
       CAST(strptime(CAST(membership_expire_date AS VARCHAR), '%Y%m%d') AS DATE) AS ex_date
FROM (SELECT * FROM transactions UNION SELECT * FROM transactions_v2)
WHERE is_cancel = 0 AND is_auto_renew = 0 AND actual_amount_paid = 0
""")
con.execute(f"""
CREATE OR REPLACE TABLE ch AS
WITH free AS (SELECT msno, tx_date AS free_date FROM free_tx)
SELECT s.msno, s.spell_no, s.end_date, s.days_to_resub,
       {TRACK.format(t='s.end_pay_type', d='s.end_plan_days')} AS track,
       CASE WHEN s.spell_no = 0 THEN 1 ELSE 2 END AS nth,
       CAST(MIN(f.free_date - s.end_date) AS INTEGER) AS free_day            -- 이탈 후 처음 받은 날 (31일 이상)
FROM spells AS s
LEFT JOIN free AS f ON f.msno = s.msno AND f.free_date > s.end_date + 30 AND f.free_date <= s.end_date + 180
                   AND f.free_date < COALESCE(s.resub_date, DATE '9999-12-31')   -- 재구독 전 (OR 대신 써야 빠르다)
WHERE s.end_outcome = 'churned'
GROUP BY ALL                                                                 -- DuckDB 문법
""")
con.execute("""
CREATE OR REPLACE TABLE e3 AS
WITH t AS (                                              -- 받은 사람을 같은 조건끼리 묶는다
    SELECT track, nth, end_date, free_day,
           COUNT(*) AS n_t,
           SUM(CASE WHEN days_to_resub <= free_day + 90 THEN 1 ELSE 0 END) AS y_t
    FROM ch
    WHERE free_day IS NOT NULL AND end_date + free_day + 90 <= DATE '2017-03-31'
    GROUP BY ALL
)
SELECT t.*,
       COUNT(c.msno) AS n_c,
       AVG(CASE WHEN c.days_to_resub <= t.free_day + 90 THEN 1 ELSE 0 END) AS r_c
FROM t
JOIN ch AS c ON c.track = t.track AND c.nth = t.nth AND c.end_date = t.end_date
            AND (c.days_to_resub IS NULL OR c.days_to_resub > t.free_day)
            AND (c.free_day IS NULL OR c.free_day > t.free_day)
GROUP BY t.track, t.nth, t.end_date, t.free_day, t.n_t, t.y_t
""")
show("E3 무료 이용권을 받은 이탈자 vs 안 받은 비슷한 이탈자 (90일 재구독률)", """
SELECT track, SUM(n_t) AS received,
       ROUND(100.0 * SUM(y_t) / SUM(n_t), 1)       AS received_pct,
       ROUND(100.0 * SUM(r_c * n_t) / SUM(n_t), 1) AS not_received_pct
FROM e3 WHERE n_c >= 20
GROUP BY track ORDER BY track
""")
show("E3 언제 받았나에 따라 (90일 재구독률)", """
SELECT track,
       CASE WHEN free_day <= 60 THEN '1) 31~60일' WHEN free_day <= 90 THEN '2) 61~90일' ELSE '3) 91~180일' END AS received_at,
       SUM(n_t) AS received,
       ROUND(100.0 * SUM(y_t) / SUM(n_t), 1)       AS received_pct,
       ROUND(100.0 * SUM(r_c * n_t) / SUM(n_t), 1) AS not_received_pct
FROM e3 WHERE n_c >= 20 AND track IN ('자동', '수동 30일권')
GROUP BY track, received_at ORDER BY track, received_at
""")
show("E3 받은 달별 (수동 30일권)", """
SELECT STRFTIME(end_date + free_day, '%Y-%m') AS received_month, SUM(n_t) AS received,
       ROUND(100.0 * SUM(y_t) / SUM(n_t), 1)       AS received_pct,
       ROUND(100.0 * SUM(r_c * n_t) / SUM(n_t), 1) AS not_received_pct
FROM e3 WHERE n_c >= 20 AND track = '수동 30일권'
GROUP BY received_month HAVING SUM(n_t) >= 200 ORDER BY received_month
""")

# %% E4. 대상 고객: 돌아온 뒤 180일 유지와 자동결제 선택
# 대상 = 직전 구독이 수동 30일권으로 끝났고, 처음 이탈이고, 이용 기간이 31일 이하.
# E2와 같은 방식(2015-07-01 ~ 2016-09-01에 시작한 재구독, 시작 결제의 방식으로 나눔). 보정 전 값이다.
GROUP = """CASE WHEN end_pay_type = '수동' AND end_plan_days IN (30, 31) THEN
         CASE WHEN spell_no = 0 AND end_date - start_date <= 31 THEN '1) 처음 이탈 + 한 달 이하'
              WHEN spell_no = 0                                  THEN '2) 처음 이탈 + 한 달 초과'
              ELSE                                                    '3) 2번째 이상 이탈' END END"""
con.execute(f"""
CREATE OR REPLACE TABLE starts_g AS
WITH sp AS (
    SELECT *, LAG({GROUP}) OVER (PARTITION BY msno ORDER BY spell_no) AS prev_grp
    FROM spells
)
SELECT sp.msno, sp.spell_no, sp.start_date, sp.prev_grp,
       {TRACK.format(t='e.pay_type', d='e.payment_plan_days')} AS came_as,
       CASE WHEN sp.end_date > sp.start_date + 180 THEN 1 ELSE 0 END AS alive180
FROM sp
JOIN expiry AS e ON e.msno = sp.msno AND e.begin_date = sp.start_date
WHERE sp.spell_no > 0 AND sp.prev_grp IS NOT NULL
  AND sp.start_date BETWEEN DATE '2015-07-01' AND DATE '2016-09-01'
QUALIFY ROW_NUMBER() OVER (PARTITION BY sp.msno, sp.spell_no ORDER BY e.payment_plan_days) = 1
""")
show("E4 대상 고객이 돌아온 방식별 180일 뒤 유지 (보정 전)", """
SELECT prev_grp, came_as, COUNT(*) AS n, ROUND(100.0 * AVG(alive180), 1) AS alive180_pct
FROM starts_g WHERE came_as IN ('자동', '수동 30일권')
GROUP BY prev_grp, came_as ORDER BY prev_grp, came_as
""")
show("E4 돌아올 때 자동결제를 고른 비율", """
SELECT prev_grp, COUNT(*) AS n, ROUND(100.0 * AVG(CASE WHEN came_as = '자동' THEN 1 ELSE 0 END), 1) AS to_auto_pct
FROM starts_g GROUP BY prev_grp ORDER BY prev_grp
""")

# %% E5. 대상 고객: 무료 이용권을 받은 이탈자 vs 안 받은 비슷한 이탈자 (E3 방식)
# 비교 대상 = 같은 묶음, 같은 이탈일, 그날까지 재구독도 이용권도 없던 사람. 07 L4보다 느슨한 비교다.
# E3에서 만든 free_tx 를 다시 쓴다 (E3, E4를 먼저 실행).
con.execute(f"""
CREATE OR REPLACE TABLE ch_g AS
WITH free AS (SELECT msno, tx_date AS free_date FROM free_tx)
SELECT s.msno, s.end_date, s.days_to_resub, {GROUP} AS grp,
       CAST(MIN(f.free_date - s.end_date) AS INTEGER) AS free_day
FROM spells AS s
LEFT JOIN free AS f ON f.msno = s.msno AND f.free_date > s.end_date + 30 AND f.free_date <= s.end_date + 180
                   AND f.free_date < COALESCE(s.resub_date, DATE '9999-12-31')   -- 재구독 전 (OR 대신 써야 빠르다)
WHERE s.end_outcome = 'churned'
GROUP BY ALL                                                                 -- DuckDB 문법
""")
show("E5 대상 고객의 90일 재구독률: 이용권 받음 vs 비슷한 미수령", """
WITH t AS (
    SELECT grp, end_date, free_day, COUNT(*) AS n_t,
           SUM(CASE WHEN days_to_resub <= free_day + 90 THEN 1 ELSE 0 END) AS y_t
    FROM ch_g
    WHERE grp IS NOT NULL AND free_day IS NOT NULL AND end_date + free_day + 90 <= DATE '2017-03-31'
    GROUP BY ALL
),
e AS (
    SELECT t.*, COUNT(c.msno) AS n_c,
           AVG(CASE WHEN c.days_to_resub <= t.free_day + 90 THEN 1 ELSE 0 END) AS r_c
    FROM t
    JOIN ch_g AS c ON c.grp = t.grp AND c.end_date = t.end_date
                  AND (c.days_to_resub IS NULL OR c.days_to_resub > t.free_day)
                  AND (c.free_day IS NULL OR c.free_day > t.free_day)
    GROUP BY ALL
)
SELECT grp, SUM(n_t) AS received,
       ROUND(100.0 * SUM(y_t) / SUM(n_t), 1)       AS received_pct,
       ROUND(100.0 * SUM(r_c * n_t) / SUM(n_t), 1) AS not_received_pct
FROM e WHERE n_c >= 20
GROUP BY grp ORDER BY grp
""")

# %% E6. 무료 이용권은 어떤 상품이고, 누가 받았나 (덱 9쪽의 숫자)
# E3에서 만든 free_tx, E5에서 만든 ch_g 를 그대로 쓴다 (E5를 먼저 실행).
show("E6 0원 수동결제의 정가 (0원이 아닌 건이 거의 없으면 할인이 아니라 무료 상품)", """
SELECT CASE WHEN plan_list_price = 0 THEN '정가 0원' ELSE '정가 있음' END AS list_price, COUNT(*) AS n_rows
FROM free_tx GROUP BY 1
""")
show("E6 요금제 일수와 결제수단 (상위 5)", """
SELECT payment_plan_days, payment_method_id, COUNT(*) AS n_rows
FROM free_tx GROUP BY ALL ORDER BY n_rows DESC LIMIT 5
""")
show("E6 받은 사람 중 이탈한 기존 구독자 (이탈 후 31~180일에 받음)", """
SELECT (SELECT COUNT(DISTINCT msno) FROM free_tx) AS all_receivers,
       COUNT(*) AS churned_receivers,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(DISTINCT msno) FROM free_tx), 1) AS churned_share_pct,
       ROUND(100.0 * AVG(CASE WHEN end_date + free_day BETWEEN DATE '2016-10-01' AND DATE '2016-11-30' THEN 1 ELSE 0 END), 1) AS in_2016_10_11_pct
FROM ch_g WHERE free_day IS NOT NULL
""")
show("E6 받은 뒤 14일 안에 유료 결제한 비율 (이용권 직후 전환)", f"""
SELECT {TRACK.format(t='s.end_pay_type', d='s.end_plan_days')} AS track, COUNT(*) AS received,
       ROUND(100.0 * AVG(CASE WHEN c.days_to_resub <= c.free_day + 14 THEN 1 ELSE 0 END), 1) AS paid_14d_pct
FROM ch_g AS c JOIN spells AS s ON s.msno = c.msno AND s.end_date = c.end_date AND s.end_outcome = 'churned'
WHERE c.free_day IS NOT NULL
GROUP BY 1 ORDER BY 1
""")
