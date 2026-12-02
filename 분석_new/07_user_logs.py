"""07. 청취: 떠나기 전후에 들은 기록이 재구독을 구분하나

L0. 30GB 청취 로그에서 필요한 고객의 들은 날 수만 세어 저장한다 (02가 바뀌었을 때만 다시)
L1. 가정 확인: 기록 누락으로 의심한 자동결제는 공백 중에도 들었나
L2. 떠나기 전 7일 청취와 180일 재구독
L3. 조건을 맞춰도 (몇 번째 이탈 x 이용 기간) 차이가 남나

로그는 2015-01-01 ~ 2017-02-28. 로그가 없으면 0일로 센다 (안 들은 것과 기록이 없는 것을 구분할 수 없다).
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
BLUE, ORANGE = "#2a78d6", "#eb6834"

here = Path(globals().get("__file__", Path.cwd())).resolve()
os.chdir(next(p for p in [here, *here.parents] if (p / "분석_new").exists() and (p / "data").exists()))
Path("분석_new/output").mkdir(exist_ok=True)
con = duckdb.connect()
con.execute("SET memory_limit = '10GB'")
con.execute(open("분석_new/sql/00_views.sql", encoding="utf-8").read())
con.execute("CREATE VIEW expiry AS SELECT * FROM read_parquet('data/new_expiry.parquet')")
con.execute("CREATE VIEW spells AS SELECT * FROM read_parquet('data/new_spells.parquet')")
LISTEN = "data/new_listen.parquet"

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

TENURE = """CASE WHEN tenure_days <= 31 THEN '1) 31일 이하' WHEN tenure_days <= 95 THEN '2) 32~95일'
                 WHEN tenure_days <= 185 THEN '3) 96~185일' ELSE '4) 186일 이상' END"""

# %% L0. 볼 사건 정하기
# 이탈     : 2015-02-15 ~ 2016-10-02 이탈 (180일 재구독을 볼 수 있다)
# 누락 의심: 같은 기간에 끊긴 것으로 나오는 자동결제
# 갱신     : 같은 기간에 30일 안에 이어서 결제한 자동·수동 만료에서 1.5% 만 뽑는다 (비교용)
con.execute("""
CREATE OR REPLACE TABLE events AS
SELECT '이탈' AS kind, s.msno, s.end_date AS ref_date, s.end_pay_type AS pay_type, s.end_plan_days AS plan_days,
       s.end_by_cancel AS by_cancel, s.spell_no, s.end_date - s.start_date AS tenure_days, s.days_to_resub
FROM spells AS s
WHERE s.end_outcome = 'churned' AND s.end_date BETWEEN DATE '2015-02-15' AND DATE '2016-10-02'
UNION ALL
SELECT '누락 의심', msno, expire_date, pay_type, payment_plan_days, 0, NULL, NULL, gap_days
FROM expiry
WHERE suspect = 1 AND expire_date BETWEEN DATE '2015-02-15' AND DATE '2016-10-02'
UNION ALL
SELECT '갱신', msno, expire_date, pay_type, payment_plan_days, is_cancel, NULL, NULL, gap_days
FROM expiry
WHERE outcome = 'renewed' AND suspect = 0 AND gap_days <= 30
  AND expire_date BETWEEN DATE '2015-02-15' AND DATE '2016-10-02'
  AND hash(msno || CAST(expire_date AS VARCHAR)) % 1000 < 15                 -- DuckDB 함수
""")
show("L0 사건 수", "SELECT kind, pay_type, COUNT(*) AS n FROM events GROUP BY ALL ORDER BY kind, pay_type")

# %% L0-1 로그에서 들은 날 수 세기 (30GB, 02의 파일이 더 새것일 때만)
# before7 / before30 : 끝나는 날 전날까지 7일 / 30일 중 들은 날 수
# after7 / after30   : 끝난 다음 날부터 7일 / 8~30일 중 들은 날 수
if not Path(LISTEN).exists() or Path(LISTEN).stat().st_mtime < Path("data/new_spells.parquet").stat().st_mtime:
    con.execute(f"""
    COPY (
        WITH l AS (
            SELECT msno, CAST(strptime(CAST(date AS VARCHAR), '%Y%m%d') AS DATE) AS log_date
            FROM user_logs
            WHERE msno IN (SELECT msno FROM events)
        )
        SELECT e.msno, e.ref_date, e.kind,
               COUNT(*) FILTER (WHERE l.log_date BETWEEN e.ref_date - 7  AND e.ref_date - 1)  AS before7,
               COUNT(*) FILTER (WHERE l.log_date BETWEEN e.ref_date - 30 AND e.ref_date - 1)  AS before30,
               COUNT(*) FILTER (WHERE l.log_date BETWEEN e.ref_date + 1  AND e.ref_date + 7)  AS after7,
               COUNT(*) FILTER (WHERE l.log_date BETWEEN e.ref_date + 8  AND e.ref_date + 30) AS after30
        FROM events AS e
        JOIN l ON l.msno = e.msno AND l.log_date BETWEEN e.ref_date - 30 AND e.ref_date + 30
        GROUP BY e.msno, e.ref_date, e.kind
    ) TO '{LISTEN}' (FORMAT parquet)
    """)
con.execute(f"""
CREATE OR REPLACE TABLE ev AS
SELECT e.*,
       COALESCE(l.before7, 0) AS before7, COALESCE(l.before30, 0) AS before30,
       COALESCE(l.after7, 0)  AS after7,  COALESCE(l.after30, 0)  AS after30,
       CASE WHEN l.msno IS NULL THEN 1 ELSE 0 END AS no_log,
       CASE WHEN e.days_to_resub <= 180 THEN 1 ELSE 0 END AS resub180,
       CASE WHEN e.pay_type = '자동' THEN '자동' WHEN e.plan_days IN (30, 31) THEN '수동 30일권'
            WHEN e.plan_days >= 180 THEN '수동 장기권' ELSE '수동 기타' END AS track,
       e.spell_no + 1 AS nth_churn
FROM events AS e
LEFT JOIN read_parquet('{LISTEN}') AS l ON l.msno = e.msno AND l.ref_date = e.ref_date AND l.kind = e.kind
""")
con.execute("""
CREATE OR REPLACE MACRO day_group(d) AS
    CASE WHEN d = 0 THEN '0일' WHEN d <= 2 THEN '1~2일' WHEN d <= 5 THEN '3~5일' ELSE '6~7일' END
""")

# %% L1. 가정 확인: 기록 누락으로 의심한 자동결제는 공백 중에도 들었나
# 정말 끊긴 것이라면 만료 뒤에는 이탈처럼, 기록만 빠진 것이라면 갱신처럼 들었을 것이다.
l1 = q("""
SELECT
    CASE WHEN kind = '이탈' AND by_cancel = 1 THEN '이탈 (해지)' WHEN kind = '이탈' THEN '이탈 (해지 없음)' ELSE kind END AS kind,
    COUNT(*) AS n,
    ROUND(100.0 * AVG(no_log), 1) AS no_log_pct,
    ROUND(100.0 * AVG(CASE WHEN before7 > 0 THEN 1 ELSE 0 END) FILTER (WHERE no_log = 0), 1) AS before7_pct,
    ROUND(100.0 * AVG(CASE WHEN after7  > 0 THEN 1 ELSE 0 END) FILTER (WHERE no_log = 0), 1) AS after7_pct,
    ROUND(100.0 * AVG(CASE WHEN after30 > 0 THEN 1 ELSE 0 END) FILTER (WHERE no_log = 0), 1) AS after8_30_pct
FROM ev
WHERE pay_type = '자동'
GROUP BY 1
ORDER BY 1
""")
show("L1 자동결제: 만료 전후에 하루라도 들은 비율 (%, 전후 30일에 로그가 있는 사람)", l1)
show("L1 누락 의심을 만료일별로 (상위 6일)", """
SELECT ref_date, COUNT(*) AS n,
       ROUND(100.0 * AVG(CASE WHEN after7 > 0 THEN 1 ELSE 0 END) FILTER (WHERE no_log = 0), 1) AS after7_pct,
       ROUND(100.0 * AVG(CASE WHEN after30 > 0 THEN 1 ELSE 0 END) FILTER (WHERE no_log = 0), 1) AS after8_30_pct
FROM ev WHERE kind = '누락 의심'
GROUP BY ref_date ORDER BY n DESC LIMIT 6
""")
fig, ax = plt.subplots(figsize=(10, 4.2))
cols = {"before7_pct": "만료 전 7일", "after7_pct": "만료 후 1~7일", "after8_30_pct": "만료 후 8~30일"}
for j, (kind, color) in enumerate([("갱신", "#9dc8f7"), ("누락 의심", BLUE), ("이탈 (해지)", ORANGE)]):
    v = [l1.set_index("kind").loc[kind, c] for c in cols]
    bars = ax.bar([i + (j - 1) * 0.27 for i in range(3)], v, width=0.25, color=color, label=kind)
    ax.bar_label(bars, fmt="%.0f", padding=2, fontsize=9)
ax.set_xticks(range(3), list(cols.values()))
ax.set_ylabel("하루라도 들은 비율 (%)")
ax.set_ylim(0, 115)
ax.set_title("자동결제: 만료 전후에 들은 비율", loc="left")
ax.legend(frameon=False, ncol=3, loc="upper right")
finish(fig, [ax], "07_L1_누락의심")

# %% L2. 떠나기 전 7일 청취와 180일 재구독
l2 = q("""
SELECT track, day_group(before7) AS before7_days, COUNT(*) AS churns,
       100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY track) AS pct,
       100.0 * AVG(resub180) AS resub180_pct
FROM ev
WHERE kind = '이탈' AND track IN ('자동', '수동 30일권')
GROUP BY track, day_group(before7)
ORDER BY track, before7_days
""")
show("L2 떠나기 전 7일 중 들은 날 수와 재구독", l2.round(1))
fig, axes = plt.subplots(1, 2, figsize=(14, 4.2), sharey=True)
for ax, (name, color) in zip(axes, [("자동", BLUE), ("수동 30일권", ORANGE)]):
    d = l2[l2["track"] == name]
    bars = ax.bar(d["before7_days"], d["resub180_pct"], width=0.6, color=color)
    ax.bar_label(bars, labels=[f"{r:.0f}%\n({n:,.0f})" for r, n in zip(d["resub180_pct"], d["churns"])], padding=2, fontsize=9)
    ax.set_title(name, loc="left")
    ax.set_xlabel("떠나기 전 7일 중 들은 날")
    ax.margins(y=0.2)
axes[0].set_ylabel("180일 재구독률 (%)")
fig.suptitle("떠나기 전 청취와 180일 재구독률 (괄호 = 이탈 건수)")
finish(fig, axes, "07_L2_청취와재구독")

# %% L3. 조건을 맞춰도 차이가 남나
# 몇 번째 이탈 x 이용 기간 x 결제수단 x 이탈 분기가 같은 칸끼리, 0~2일과 6~7일을 비교한다.
for name in ["자동", "수동 30일권"]:
    show(f"L3 {name}: 조건을 맞춘 180일 재구독률 (표본 30건 미만 칸 제외)", f"""
    WITH c AS (
        SELECT LEAST(nth_churn, 3) AS nth, {TENURE} AS ten, m.end_method AS method, DATE_TRUNC('quarter', ref_date) AS qtr,
               CASE WHEN before7 <= 2 THEN '0~2일' ELSE '6~7일' END AS grp, COUNT(*) AS n, AVG(resub180) AS r
        FROM ev
        JOIN (SELECT msno, spell_no, end_method FROM spells) AS m USING (msno, spell_no)
        WHERE kind = '이탈' AND track = '{name}' AND (before7 <= 2 OR before7 >= 6)
        GROUP BY ALL
    ),
    w AS (SELECT nth, ten, method, qtr, SUM(n) AS cell_n FROM c GROUP BY ALL HAVING COUNT(*) = 2 AND MIN(n) >= 30)
    SELECT grp AS before7, SUM(n) AS churns,
           ROUND(100.0 * SUM(r * n) / SUM(n), 1) AS raw_pct,
           ROUND(100.0 * SUM(r * cell_n) / SUM(cell_n), 1) AS adjusted_pct
    FROM c JOIN w USING (nth, ten, method, qtr)
    GROUP BY grp ORDER BY grp
    """)

# %% L3-1 이탈 유형을 하나 더: 몇 번째 이탈 x 떠나기 전 청취 (수동 30일권)
show("L3 묶음별 (이탈 건수, 180일 재구독률)", f"""
SELECT track, CASE WHEN nth_churn = 1 THEN '첫 이탈' ELSE '2번째 이상' END AS nth,
       CASE WHEN tenure_days <= 31 THEN '31일 이하' ELSE '32일 이상' END AS tenure,
       CASE WHEN before7 <= 2 THEN '0~2일' WHEN before7 <= 5 THEN '3~5일' ELSE '6~7일' END AS before7_days,
       COUNT(*) AS churns, ROUND(100.0 * AVG(resub180), 1) AS resub180_pct
FROM ev
WHERE kind = '이탈' AND track IN ('자동', '수동 30일권')
GROUP BY ALL
ORDER BY track, nth DESC, tenure, before7_days
""")

# %% L4. 무료 이용권 비교(06의 E3)를 더 엄격하게 맞춰도 차이가 남나
# 06 : 트랙, 이탈한 날, 몇 번째 이탈이 같은 사람끼리
# 여기: + 이번 구독을 이어 쓴 기간 + 마지막 결제수단 + 떠나기 전 7일 청취(0일 / 1~5일 / 6~7일) 까지 같은 사람끼리
# 받은 사람이 만료 후에도 관심이 남아 있었는지는 여전히 맞추지 못한다.
con.execute("""
CREATE OR REPLACE TABLE ch4 AS
WITH free AS (
    SELECT msno, CAST(strptime(CAST(transaction_date AS VARCHAR), '%Y%m%d') AS DATE) AS free_date
    FROM (SELECT * FROM transactions UNION SELECT * FROM transactions_v2)
    WHERE is_cancel = 0 AND is_auto_renew = 0 AND actual_amount_paid = 0
)
SELECT e.msno, e.track, e.ref_date, e.tenure_days, e.days_to_resub,
       CASE WHEN e.spell_no = 0 THEN 1 ELSE 2 END AS nth,
       CASE WHEN e.tenure_days <= 31 THEN 1 WHEN e.tenure_days <= 95 THEN 2 WHEN e.tenure_days <= 185 THEN 3 ELSE 4 END AS ten,
       CASE WHEN e.before7 = 0 THEN '0일' WHEN e.before7 <= 5 THEN '1~5일' ELSE '6~7일' END AS listen,
       s.end_method AS method,
       CAST(MIN(f.free_date - e.ref_date) AS INTEGER) AS free_day
FROM ev AS e
JOIN spells AS s ON s.msno = e.msno AND s.spell_no = e.spell_no
LEFT JOIN free AS f ON f.msno = e.msno AND f.free_date > e.ref_date + 30 AND f.free_date <= e.ref_date + 180
                   AND f.free_date < COALESCE(s.resub_date, DATE '9999-12-31')   -- 재구독 전 (OR 대신 써야 빠르다)
WHERE e.kind = '이탈' AND e.track IN ('자동', '수동 30일권')
GROUP BY ALL
""")
con.execute("""
CREATE OR REPLACE TABLE l4 AS
WITH t AS (
    SELECT track, nth, ten, method, listen, ref_date, free_day, COUNT(*) AS n_t,
           SUM(CASE WHEN days_to_resub <= free_day + 90 THEN 1 ELSE 0 END) AS y_t
    FROM ch4
    WHERE free_day IS NOT NULL AND ref_date + free_day + 90 <= DATE '2017-03-31'
    GROUP BY ALL
)
SELECT t.*, COUNT(*) AS n_c,
       AVG(CASE WHEN c.days_to_resub <= t.free_day + 90 THEN 1 ELSE 0 END) AS r_c
FROM t
JOIN ch4 AS c ON c.track = t.track AND c.nth = t.nth AND c.ten = t.ten AND c.method = t.method
             AND c.listen = t.listen AND c.ref_date = t.ref_date
             AND (c.days_to_resub IS NULL OR c.days_to_resub > t.free_day)
             AND (c.free_day IS NULL OR c.free_day > t.free_day)
GROUP BY ALL
""")
def l4_by(title, col):
    show(title, f"""
    SELECT track, {col} AS value, SUM(n_t) AS received,
           ROUND(100.0 * SUM(y_t) / SUM(n_t), 1)       AS received_pct,
           ROUND(100.0 * SUM(r_c * n_t) / SUM(n_t), 1) AS not_received_pct
    FROM l4 WHERE n_c >= 5
    GROUP BY track, value ORDER BY track, value
    """)
show("L4 짝을 찾은 비율", """
SELECT track, SUM(n_t) AS matched_any, SUM(n_t) FILTER (WHERE n_c >= 5) AS matched_5plus,
       (SELECT COUNT(*) FROM ch4 WHERE ch4.track = l4.track AND free_day IS NOT NULL AND ref_date + free_day + 90 <= DATE '2017-03-31') AS received_all
FROM l4 GROUP BY track ORDER BY track
""")
l4_by("L4 엄격하게 맞춘 90일 재구독률", "'전체'")
l4_by("L4 받은 시점별", "CASE WHEN free_day <= 60 THEN '1) 31~60일' WHEN free_day <= 90 THEN '2) 61~90일' ELSE '3) 91~180일' END")
l4_by("L4 몇 번째 이탈별", "CASE WHEN nth = 1 THEN '첫 이탈' ELSE '2번째 이상' END")
l4_by("L4 떠나기 전 청취별", "listen")
