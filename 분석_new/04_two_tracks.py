"""04. 두 트랙: 자동결제 이탈과 수동결제 이탈은 무엇이 다른가

02_definition.py 가 저장한 파일만 읽는다.
트랙은 떠나기 직전의 결제 방식으로 정한다 (돌아올 때 방식이 바뀌어도 트랙은 그대로).

T1. 규모: 얼마나 떠나고 얼마나 안 돌아오나
T2. 떠나는 방식: 해지인가, 결제를 안 한 것인가 / 어떤 요금제였나 / 얼마나 썼나
T3. 재구독: 며칠까지 얼마나 돌아오나
T4. 기준을 바꿔도 같은가 (30일 -> 60일, 누락 의심 보정 전)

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

# %% 이탈 1건 = 1행
# track : 자동 / 수동 30일권(30·31일) / 수동 장기권(180일 이상) / 수동 기타(그 밖, 0일 포함)
# 재구독을 180일까지 다 볼 수 있는 이탈은 2016-10-02 까지다 (2017-03-31 - 180일).
con.execute("""
CREATE OR REPLACE TABLE churn AS
SELECT
    *,
    spell_no + 1 AS nth_churn,                           -- 데이터에서 몇 번째 이탈인지
    end_date - start_date AS tenure_days,                -- 이번 구독을 이어 쓴 날
    CASE WHEN end_pay_type = '자동'       THEN '자동'
         WHEN end_plan_days IN (30, 31)   THEN '수동 30일권'
         WHEN end_plan_days >= 180        THEN '수동 장기권'
         ELSE                                  '수동 기타' END AS track
FROM spells
WHERE end_outcome = 'churned' AND end_date <= DATE '2017-02-28'
""")

# %% T1. 규모
# churn_per_month : 최근 3개월(2016-12 ~ 2017-02) 월평균 이탈
# resub180_pct    : 180일 안에 재구독 (2016-10-02 까지 이탈)
# not_back_est    : 위 둘을 곱한 추정. 최근 이탈도 과거와 같은 비율로 돌아온다고 가정한다.
t1 = q("""
SELECT
    track,
    COUNT(*) AS churn_all,
    ROUND(COUNT(*) FILTER (WHERE end_date >= DATE '2016-12-01') / 3.0) AS churn_per_month,
    ROUND(100.0 * AVG(CASE WHEN days_to_resub <= 180 THEN 1 ELSE 0 END) FILTER (WHERE end_date <= DATE '2016-10-02'), 1) AS resub180_pct
FROM churn
GROUP BY track
ORDER BY churn_per_month DESC
""")
t1["not_back_est"] = (t1["churn_per_month"] * (1 - t1["resub180_pct"] / 100)).round()
show("T1 이탈 규모와 180일 재구독", t1)

# %% T2. 떠나는 방식
show("T2 무엇으로 끝났나 (%)", """
SELECT track,
       ROUND(100.0 * AVG(end_by_cancel), 1) AS cancelled_pct,
       ROUND(100.0 * AVG(1 - end_by_cancel), 1) AS no_payment_pct
FROM churn GROUP BY track ORDER BY track
""")
show("T2 이번 구독을 얼마나 이어 썼나 (이탈 중 %, 최근 3개월)", """
SELECT track,
       ROUND(100.0 * AVG(CASE WHEN tenure_days <= 31 THEN 1 ELSE 0 END), 1) AS d0_31,
       ROUND(100.0 * AVG(CASE WHEN tenure_days BETWEEN 32 AND 95 THEN 1 ELSE 0 END), 1) AS d32_95,
       ROUND(100.0 * AVG(CASE WHEN tenure_days BETWEEN 96 AND 185 THEN 1 ELSE 0 END), 1) AS d96_185,
       ROUND(100.0 * AVG(CASE WHEN tenure_days BETWEEN 186 AND 370 THEN 1 ELSE 0 END), 1) AS d186_370,
       ROUND(100.0 * AVG(CASE WHEN tenure_days > 370 THEN 1 ELSE 0 END), 1) AS d371
FROM churn WHERE end_date >= DATE '2016-12-01' GROUP BY track ORDER BY track
""")
show("T2 몇 번째 이탈인가 (이탈 중 %, 최근 3개월)", """
SELECT track,
       ROUND(100.0 * AVG(CASE WHEN nth_churn = 1 THEN 1 ELSE 0 END), 1) AS first_pct,
       ROUND(100.0 * AVG(CASE WHEN nth_churn = 2 THEN 1 ELSE 0 END), 1) AS second_pct,
       ROUND(100.0 * AVG(CASE WHEN nth_churn >= 3 THEN 1 ELSE 0 END), 1) AS third_plus_pct
FROM churn WHERE end_date >= DATE '2016-12-01' GROUP BY track ORDER BY track
""")

# %% T3. 재구독: 며칠까지 얼마나 돌아오나 (365일을 다 볼 수 있는 2016-03-31 까지 이탈)
cum = q("""
SELECT track, d.day, 100.0 * AVG(CASE WHEN days_to_resub <= d.day THEN 1 ELSE 0 END) AS pct
FROM churn CROSS JOIN (SELECT UNNEST(range(30, 366)) AS day) AS d            -- DuckDB 문법
WHERE end_date <= DATE '2016-03-31' AND track <> '수동 기타'
GROUP BY track, d.day
ORDER BY track, d.day
""")
fig, ax = plt.subplots(figsize=(10, 4.8))
for name, color in COLORS.items():
    d = cum[cum["track"] == name].reset_index(drop=True)
    ax.plot(d["day"], d["pct"], color=color, lw=2, label=name)
    for day in [90, 180, 365]:
        v = d.loc[d["day"] == day, "pct"].iloc[0]
        ax.annotate(f"{v:.0f}%", (day, v), xytext=(0, 6), textcoords="offset points", ha="center", fontsize=9)
    ax.annotate(name, (365, d["pct"].iloc[-1]), xytext=(16, 0), textcoords="offset points", va="center", fontsize=9)
ax.set_xlim(30, 415)
ax.set_ylim(0, 65)
ax.set_xticks([30, 60, 90, 120, 180, 240, 300, 365])
ax.set_xlabel("만료 후 일수")
ax.set_ylabel("그날까지 재구독한 이탈의 비율 (%)")
ax.set_title("트랙별 누적 재구독률 (2015-02 ~ 2016-03 이탈)", loc="left")
ax.legend(frameon=False, loc="upper left", ncol=3)
finish(fig, [ax], "04_T3_누적재구독률")

# %% T3-1 이탈한 시기를 나눠도 같은가 (180일 재구독률 %)
show("T3 이탈 시기별 180일 재구독률", """
SELECT CASE WHEN end_date <= DATE '2015-08-31' THEN '1) 2015-02~08'
            WHEN end_date <= DATE '2016-03-31' THEN '2) 2015-09~2016-03'
            ELSE                                    '3) 2016-04~10-02' END AS period,
       ROUND(100.0 * AVG(CASE WHEN days_to_resub <= 180 THEN 1 ELSE 0 END) FILTER (WHERE track = '자동'), 1) AS auto_pct,
       COUNT(*) FILTER (WHERE track = '자동') AS auto_n,
       ROUND(100.0 * AVG(CASE WHEN days_to_resub <= 180 THEN 1 ELSE 0 END) FILTER (WHERE track = '수동 30일권'), 1) AS m30_pct,
       COUNT(*) FILTER (WHERE track = '수동 30일권') AS m30_n,
       ROUND(100.0 * AVG(CASE WHEN days_to_resub <= 180 THEN 1 ELSE 0 END) FILTER (WHERE track = '수동 장기권'), 1) AS mlong_pct,
       COUNT(*) FILTER (WHERE track = '수동 장기권') AS mlong_n
FROM churn
WHERE end_date <= DATE '2016-10-02'
GROUP BY period
ORDER BY period
""")

# %% T4. 기준을 바꿔도 같은가
# 만료 건에서 다시 센다. grace = 며칠 지나면 이탈로 보나.
# raw = 누락 의심 자동결제도 이탈로 본 것, adj = 유지로 본 것 (기본)
show("T4 기준일·보정에 따른 이탈 수와 180일 재구독률 (2016-10-02 까지 만료)", """
WITH g AS (SELECT UNNEST([30, 60]) AS grace),
b AS (
    SELECT pay_type, suspect, gap_days, grace
    FROM expiry CROSS JOIN g
    WHERE expire_date <= DATE '2016-10-02' AND (gap_days IS NULL OR gap_days > grace)
)
SELECT pay_type, grace,
       COUNT(*) FILTER (WHERE suspect = 0) AS churn_adj,
       ROUND(100.0 * AVG(CASE WHEN gap_days <= 180 THEN 1 ELSE 0 END) FILTER (WHERE suspect = 0), 1) AS resub180_adj_pct,
       COUNT(*) AS churn_raw,
       ROUND(100.0 * AVG(CASE WHEN gap_days <= 180 THEN 1 ELSE 0 END), 1) AS resub180_raw_pct
FROM b
GROUP BY pay_type, grace
ORDER BY pay_type, grace
""")
