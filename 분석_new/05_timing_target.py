"""05. 시점과 대상: 이탈한 사람 중 누가, 며칠째에 돌아오나

02_definition.py 가 저장한 파일만 읽는다. 자동과 수동 30일권을 나란히 본다
(수동 장기권은 04에서 본 대로 수가 적고 성격이 달라 표에만 함께 둔다).

A1. 시점: 아직 안 돌아온 사람 중 다음 30일에 돌아오는 비율
A2. 사람: 첫 이탈 뒤 18개월 동안 몇 번 재구독하나
B1. 대상: 이탈한 순간에 알 수 있는 것으로 재구독률이 갈리나
B2. 대상 묶음: 몇 번째 이탈 x 이용 기간
B3. 다른 시기에도 같은 순서인가
C1. 자동: 몇 번째 만료에서 떠나나 (12번째 확인)
T1. 대상 고객(초기 이탈 고객)의 구간별 재구독
T2. 만료 직후 1~30일: 이탈이 확정되기 전에는 스스로 결제하나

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
COLORS = {"자동": "#2a78d6", "수동 30일권": "#eb6834", "수동 장기권": "#1baf7a"}

here = Path(globals().get("__file__", Path.cwd())).resolve()
os.chdir(next(p for p in [here, *here.parents] if (p / "분석_new").exists() and (p / "data").exists()))
Path("분석_new/output").mkdir(exist_ok=True)
con = duckdb.connect()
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

# %% 이탈 1건 = 1행 (04와 같은 기준)
con.execute("""
CREATE OR REPLACE TABLE churn AS
SELECT
    s.*,
    s.spell_no + 1 AS nth_churn,
    s.end_date - s.start_date AS tenure_days,
    CASE WHEN s.end_pay_type = '자동'       THEN '자동'
         WHEN s.end_plan_days IN (30, 31)   THEN '수동 30일권'
         WHEN s.end_plan_days >= 180        THEN '수동 장기권'
         ELSE                                    '수동 기타' END AS track,
    CASE WHEN s.days_to_resub <= 180 THEN 1 ELSE 0 END AS resub180
FROM spells AS s
WHERE s.end_outcome = 'churned' AND s.end_date <= DATE '2016-10-02'     -- 180일을 다 볼 수 있는 이탈
""")

# %% A1. 시점: 아직 안 돌아온 사람 중 다음 30일에 돌아오는 비율
# 누적 비율만 보면 언제 느려지는지 안 보인다. 남은 사람을 분모로 두면 보인다.
haz = q("""
WITH d AS (SELECT UNNEST(range(30, 331, 30)) AS d0),                         -- DuckDB 문법
c AS (
    SELECT CASE WHEN end_pay_type = '자동' THEN '자동'
                WHEN end_plan_days IN (30, 31) THEN '수동 30일권'
                WHEN end_plan_days >= 180 THEN '수동 장기권' END AS track, days_to_resub
    FROM spells
    WHERE end_outcome = 'churned' AND end_date <= DATE '2016-03-31'           -- 365일을 다 볼 수 있는 이탈
)
SELECT track, d0, d0 + 30 AS d1,
       COUNT(*) FILTER (WHERE days_to_resub IS NULL OR days_to_resub > d0) AS not_back_yet,
       100.0 * COUNT(*) FILTER (WHERE days_to_resub > d0 AND days_to_resub <= d0 + 30)
             / COUNT(*) FILTER (WHERE days_to_resub IS NULL OR days_to_resub > d0) AS next30_pct
FROM c CROSS JOIN d
WHERE track IS NOT NULL
GROUP BY track, d0
ORDER BY track, d0
""")
fig, ax = plt.subplots(figsize=(10, 4.8))
for name, color in COLORS.items():
    d = haz[haz["track"] == name]
    ax.plot(d["d0"], d["next30_pct"], color=color, lw=2, marker="o", ms=6, label=name)
    for _, r in d[d["d0"].isin([30, 60, 90, 180])].iterrows():
        ax.annotate(f"{r['next30_pct']:.1f}", (r["d0"], r["next30_pct"]), xytext=(0, 7),
                    textcoords="offset points", ha="center", fontsize=8)
ax.set_xticks(range(30, 331, 30), [f"{i + 1}~{i + 30}" for i in range(30, 331, 30)], fontsize=8)
ax.set_ylim(0, None)
ax.set_xlabel("만료 후 구간 (일)")
ax.set_ylabel("남은 사람 중 그 구간에 재구독한 비율 (%)")
ax.set_title("구간별 재구독 비율 (분모 = 구간 시작 때 아직 안 돌아온 이탈, 2015-02 ~ 2016-03 이탈)", loc="left")
ax.legend(frameon=False)
finish(fig, [ax], "05_A1_구간별재구독")
show("A1 구간별 재구독 비율 (%)", haz.pivot(index=["d0", "d1"], columns="track", values="next30_pct").round(1).reset_index())

# %% A2. 사람: 첫 이탈 뒤 18개월(548일) 동안 몇 번 재구독하나
# 2015-02 ~ 2015-09 에 데이터에서 처음 이탈한 고객. 모두 18개월을 볼 수 있다.
a2 = q("""
WITH f AS (
    SELECT msno, end_date AS d0,
           CASE WHEN end_pay_type = '자동' THEN '자동'
                WHEN end_plan_days IN (30, 31) THEN '수동 30일권'
                WHEN end_plan_days >= 180 THEN '수동 장기권' END AS track
    FROM spells
    WHERE end_outcome = 'churned' AND spell_no = 0
      AND end_date BETWEEN DATE '2015-02-01' AND DATE '2015-09-29'
),
t AS (
    SELECT f.msno, f.track,
           COUNT(s.start_date) FILTER (WHERE s.spell_no > 0 AND s.start_date <= f.d0 + 548) AS times
    FROM f JOIN spells AS s ON s.msno = f.msno
    WHERE f.track IS NOT NULL
    GROUP BY f.msno, f.track
)
SELECT track, CASE WHEN times >= 3 THEN '3번 이상' ELSE times || '번' END AS resub_times,
       COUNT(*) AS customers,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY track), 1) AS pct
FROM t
GROUP BY track, resub_times
ORDER BY track, resub_times
""")
show("A2 첫 이탈 뒤 18개월 동안의 재구독 횟수", a2)
fig, ax = plt.subplots(figsize=(9, 4.2))
w = 0.26
labels = ["0번", "1번", "2번", "3번 이상"]
for j, (name, color) in enumerate(COLORS.items()):
    d = a2[a2["track"] == name].set_index("resub_times")["pct"].reindex(labels).fillna(0)
    bars = ax.bar([i + (j - 1) * w for i in range(4)], d, width=w * 0.94, color=color, label=name)
    ax.bar_label(bars, fmt="%.0f", padding=2, fontsize=8)
ax.set_xticks(range(4), labels)
ax.set_xlabel("18개월 동안 재구독한 횟수")
ax.set_ylabel("첫 이탈 고객 중 비율 (%)")
ax.set_title("첫 이탈 뒤 18개월 동안 재구독한 횟수 (2015-02 ~ 09 첫 이탈)", loc="left")
ax.legend(frameon=False)
finish(fig, [ax], "05_A2_재구독횟수")

# %% B1. 대상: 이탈한 순간에 알 수 있는 것으로 재구독률이 갈리나
def by(col, title, track):
    show(f"B1 {track}: {title}", f"""
    SELECT {col} AS value, COUNT(*) AS churns,
           ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct,
           ROUND(100.0 * AVG(resub180), 1) AS resub180_pct,
           SUM(1 - resub180) AS not_back
    FROM churn WHERE track = '{track}'
    GROUP BY {col}
    HAVING COUNT(*) >= 1000
    ORDER BY value
    """)
TENURE = """CASE WHEN tenure_days <= 31 THEN '1) 31일 이하' WHEN tenure_days <= 95 THEN '2) 32~95일'
                 WHEN tenure_days <= 185 THEN '3) 96~185일' ELSE '4) 186일 이상' END"""
for track in ["자동", "수동 30일권"]:
    by("LEAST(nth_churn, 4)", "몇 번째 이탈인가 (4 = 4번째 이상)", track)
    by(TENURE, "이번 구독을 이어 쓴 기간", track)
    by("end_method", "마지막 결제수단", track)
by("CASE WHEN end_by_cancel = 1 THEN '해지' ELSE '결제 안 함' END", "끝난 방식 (결제 안 함은 재구독하면 누락 의심으로 빠져 항상 0%)", "자동")
by("LEAST(end_plan_days, 360)", "요금제 일수 (360 = 360일 이상)", "수동 장기권")

# %% B2. 대상 묶음: 몇 번째 이탈 x 이용 기간
seg = q(f"""
SELECT track,
       CASE WHEN nth_churn = 1 THEN '첫 이탈' ELSE '2번째 이상' END AS nth,
       {TENURE} AS tenure,
       COUNT(*) AS churns,
       100.0 * COUNT(*) / SUM(COUNT(*)) OVER (PARTITION BY track) AS share_pct,
       100.0 * AVG(resub180) AS resub180_pct,
       SUM(1 - resub180) AS not_back
FROM churn
WHERE track IN ('자동', '수동 30일권')
GROUP BY track, nth, tenure
ORDER BY track, nth DESC, tenure
""")
seg["not_back_share_pct"] = 100 * seg["not_back"] / seg.groupby("track")["not_back"].transform("sum")
show("B2 이탈 묶음별 180일 재구독률", seg.round(1))
fig, axes = plt.subplots(1, 2, figsize=(16, 4.8), sharey=True)
for ax, name in zip(axes, ["자동", "수동 30일권"]):
    for j, (nth, color) in enumerate([("첫 이탈", "#9dc8f7"), ("2번째 이상", "#2a78d6")]):
        d = seg[(seg["track"] == name) & (seg["nth"] == nth)].reset_index(drop=True)
        bars = ax.bar([i + (j - 0.5) * 0.38 for i in range(len(d))], d["resub180_pct"], width=0.36, color=color, label=nth)
        ax.bar_label(bars, labels=[f"{r:.0f}%\n({n:,.0f})" for r, n in zip(d["resub180_pct"], d["churns"])], padding=2, fontsize=8)
    ax.set_xticks(range(4), ["31일 이하", "32~95일", "96~185일", "186일 이상"])
    ax.set_xlabel("이번 구독을 이어 쓴 기간")
    ax.set_title(name, loc="left")
    ax.legend(frameon=False)
    ax.margins(y=0.18)
axes[0].set_ylabel("180일 재구독률 (%)")
fig.suptitle("이탈 묶음별 180일 재구독률 (괄호 = 이탈 건수, 2015-02 ~ 2016-10-02 이탈)")
finish(fig, axes, "05_B2_묶음별재구독")

# %% B3. 다른 시기에도 같은 순서인가 (앞 시기 vs 뒤 시기)
# 뒤 시기는 앞 시기를 보고 정한 기준이 그대로 통하는지 보는 용도다.
show("B3 시기별 180일 재구독률", f"""
SELECT track, CASE WHEN nth_churn = 1 THEN '첫 이탈' ELSE '2번째 이상' END AS nth, {TENURE} AS tenure,
       COUNT(*) FILTER (WHERE end_date < DATE '2016-04-01') AS n_before,
       ROUND(100.0 * AVG(resub180) FILTER (WHERE end_date < DATE '2016-04-01'), 1) AS before_pct,
       COUNT(*) FILTER (WHERE end_date >= DATE '2016-04-01') AS n_after,
       ROUND(100.0 * AVG(resub180) FILTER (WHERE end_date >= DATE '2016-04-01'), 1) AS after_pct
FROM churn
WHERE track IN ('자동', '수동 30일권')
GROUP BY track, nth, tenure
ORDER BY track, nth DESC, tenure
""")

# %% C1. 자동: 몇 번째 만료에서 떠나나
# 2015-07 이후 자동결제로 시작한 신규만 본다. first_paid 는 첫 만료 때의 결제액.
con.execute("""
CREATE OR REPLACE TABLE auto_k AS
WITH k AS (
    SELECT *, ROW_NUMBER() OVER w AS k,
           FIRST_VALUE(begin_date) OVER w AS first_begin,
           FIRST_VALUE(pay_type) OVER w AS first_type,
           FIRST_VALUE(actual_amount_paid) OVER w AS first_paid,
           MAX(CASE WHEN outcome = 'churned' OR pay_type = '수동' THEN 1 ELSE 0 END) OVER (
               PARTITION BY msno ORDER BY tx_date ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS left_before
    FROM expiry
    WINDOW w AS (PARTITION BY msno ORDER BY tx_date)
)
SELECT k, first_begin, first_paid, is_cancel, payment_method_id,
       CASE WHEN outcome = 'churned' THEN 1 ELSE 0 END AS churned
FROM k
WHERE first_begin >= DATE '2015-07-01' AND first_type = '자동' AND pay_type = '자동'
  AND COALESCE(left_before, 0) = 0
  AND expire_date <= DATE '2017-02-28'
""")
k = q("""
SELECT k, COUNT(*) AS n, 100.0 * AVG(churned) AS churn_pct,
       100.0 * AVG(CASE WHEN churned = 1 AND is_cancel = 1 THEN 1 ELSE 0 END) AS churn_by_cancel_pct
FROM auto_k WHERE k <= 16 GROUP BY k ORDER BY k
""")
show("C1 만료 회차별 이탈률", k.round(2))
fig, ax = plt.subplots(figsize=(10, 4.2))
ax.plot(k["k"], k["churn_pct"], color=COLORS["자동"], lw=2, marker="o", ms=7)
for i in [0, 9, 10, 11, 12]:
    ax.annotate(f"{k['churn_pct'][i]:.1f}%", (k["k"][i], k["churn_pct"][i]), xytext=(0, 8), textcoords="offset points", ha="center", fontsize=9)
ax.set_xticks(k["k"])
ax.set_ylim(0, k["churn_pct"].max() * 1.2)
ax.set_xlabel("몇 번째 만료")
ax.set_ylabel("그 만료의 이탈률 (%)")
ax.set_title("자동결제 신규: 만료 회차별 이탈률 (2015-07 이후 시작)", loc="left")
finish(fig, [ax], "05_C1_자동_회차별이탈")

# %% C1-1 시작한 분기별, 첫 결제액별, 결제수단별로 나눠도 12번째에서 오르나
show("C1 시작 분기별 이탈률 (%)", q("""
SELECT YEAR(first_begin) || 'Q' || QUARTER(first_begin) AS start_q, k, ROUND(100.0 * AVG(churned), 2) AS pct, COUNT(*) AS n
FROM auto_k WHERE k BETWEEN 10 AND 14 GROUP BY start_q, k HAVING COUNT(*) >= 500 ORDER BY start_q, k
""").pivot(index="start_q", columns="k", values="pct").reset_index())
show("C1 첫 결제액별 이탈률 (%)", q("""
SELECT first_paid, k, ROUND(100.0 * AVG(churned), 2) AS pct
FROM auto_k WHERE k BETWEEN 10 AND 14 AND first_paid IN (99, 129, 149, 180, 100, 119) GROUP BY first_paid, k HAVING COUNT(*) >= 500 ORDER BY first_paid, k
""").pivot(index="first_paid", columns="k", values="pct").reset_index())
show("C1 결제수단별 이탈률 (%)", q("""
SELECT payment_method_id, k, ROUND(100.0 * AVG(churned), 2) AS pct, COUNT(*) AS n
FROM auto_k WHERE k BETWEEN 10 AND 14 GROUP BY payment_method_id, k HAVING COUNT(*) >= 500 ORDER BY payment_method_id, k
""").pivot(index="payment_method_id", columns="k", values="pct").reset_index())

# %% T1. 대상 고객의 시점: 한 달만 쓰고 처음 떠난 수동결제 고객은 언제 돌아오나
# 덱의 최종 대상 = 수동 30일권으로 끝났고, 처음 이탈이고(spell_no = 0), 이용 기간(end_date - start_date)이 31일 이하.
# A1과 같은 방식: 분모는 구간이 시작될 때 아직 안 돌아온 이탈. 비교를 위해 나머지 수동 30일권 이탈도 두 묶음으로 나눈다.
GROUP = """CASE WHEN end_pay_type = '수동' AND end_plan_days IN (30, 31) THEN
         CASE WHEN spell_no = 0 AND end_date - start_date <= 31 THEN '1) 처음 이탈 + 한 달 이하'
              WHEN spell_no = 0                                  THEN '2) 처음 이탈 + 한 달 초과'
              ELSE                                                    '3) 2번째 이상 이탈' END END"""
t1 = q(f"""
WITH d AS (SELECT UNNEST(range(30, 181, 30)) AS d0),                         -- DuckDB 문법
c AS (
    SELECT {GROUP} AS grp, days_to_resub
    FROM spells
    WHERE end_outcome = 'churned' AND end_date <= DATE '2016-03-31'           -- A1과 같은 기간
)
SELECT grp, d0, d0 + 30 AS d1,
       100.0 * COUNT(*) FILTER (WHERE days_to_resub > d0 AND days_to_resub <= d0 + 30)
             / COUNT(*) FILTER (WHERE days_to_resub IS NULL OR days_to_resub > d0) AS next30_pct
FROM c CROSS JOIN d
WHERE grp IS NOT NULL
GROUP BY grp, d0
ORDER BY grp, d0
""")
show("T1 대상 고객의 구간별 재구독 비율 (%)",
     t1.pivot(index=["d0", "d1"], columns="grp", values="next30_pct").round(1).reset_index())
fig, ax = plt.subplots(figsize=(10, 4.8))
for (name, d), color in zip(t1.groupby("grp"), ["#eb6834", "#9aa3b0", "#5b6b80"]):
    ax.plot(d["d0"], d["next30_pct"], color=color, lw=2, marker="o", ms=6, label=name)
ax.set_xticks(range(30, 181, 30), [f"{i + 1}~{i + 30}" for i in range(30, 181, 30)], fontsize=8)
ax.set_ylim(0, None)
ax.set_xlabel("만료 후 구간 (일)")
ax.set_ylabel("남은 사람 중 그 구간에 재구독한 비율 (%)")
ax.set_title("대상 고객의 구간별 재구독 비율 (2015-02 ~ 2016-03 이탈)", loc="left")
ax.legend(frameon=False)
finish(fig, [ax], "05_T1_대상_구간별재구독")

# %% T2. 만료 직후 1~30일: 이탈이 확정되기 전에는 스스로 결제하나 (덱 7쪽의 1~30일 막대)
# 이탈 = 만료 후 30일 안에 유료 결제 없음. 그 전 30일은 아직 이탈이 아니다.
# 분모 = 만료일까지 결제하지 않은 만료, 분자 = 그중 만료 후 1~30일 안에 결제한 만료. T1과 같은 기간(2015-02 ~ 2016-03 만료).
# 초기 이탈 고객의 첫 만료 = 처음 시작한 구독(spell_no = 0)의 첫 결제가 끝난 날 (첫 결제의 시작일 = 구독 시작일).
con.execute("""
CREATE OR REPLACE TABLE first_month AS
SELECT e.msno, e.expire_date, e.gap_days, e.outcome,
       CASE WHEN s.msno IS NOT NULL THEN '1) 첫 구독의 첫 만료 (초기 이탈 고객)'
            ELSE '2) 그 외 수동 30일권 만료' END AS grp,
       CASE WHEN e.outcome = 'churned'                          THEN '6) 30일 안 결제 없음 (이탈)'
            WHEN e.gap_days <= 0                                THEN '1) 만료일까지'
            WHEN e.gap_days <= 3                                THEN '2) 1~3일'
            WHEN e.gap_days <= 7                                THEN '3) 4~7일'
            WHEN e.gap_days <= 14                               THEN '4) 8~14일'
            ELSE                                                     '5) 15~30일' END AS paid_when
FROM expiry AS e
LEFT JOIN spells AS s ON s.msno = e.msno AND s.spell_no = 0 AND s.start_date = e.begin_date
WHERE e.pay_type = '수동' AND e.payment_plan_days IN (30, 31) AND e.outcome <> 'unknown'
  AND e.expire_date BETWEEN DATE '2015-02-01' AND DATE '2016-03-31'
""")
show("T2 만료 직후 1~30일에 스스로 결제한 비율 (%)", """
SELECT COALESCE(grp, '3) 수동 30일권 전체') AS grp, COUNT(*) AS expiries,
       ROUND(100.0 * AVG(CASE WHEN paid_when = '1) 만료일까지' THEN 1 ELSE 0 END), 1)       AS paid_by_expiry_pct,
       ROUND(100.0 * AVG(CASE WHEN paid_when LIKE '6)%' THEN 1 ELSE 0 END), 1)              AS churned_pct,
       ROUND(100.0 * SUM(CASE WHEN paid_when IN ('2) 1~3일', '3) 4~7일', '4) 8~14일', '5) 15~30일') THEN 1 ELSE 0 END)
                   / SUM(CASE WHEN paid_when <> '1) 만료일까지' THEN 1 ELSE 0 END), 1)    AS paid_1_30_of_not_yet_pct
FROM first_month
GROUP BY ROLLUP (grp)
ORDER BY 1
""")
show("T2 첫 구독의 첫 만료: 언제 결제했나 (%)", """
SELECT paid_when, COUNT(*) AS n, ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM first_month WHERE grp LIKE '1)%'
GROUP BY paid_when ORDER BY paid_when
""")

