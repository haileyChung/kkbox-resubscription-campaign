"""03. 현재 상황: 구독자는 어떻게 변하고 있고, 자동과 수동은 무엇이 다른가

02_definition.py 가 저장한 두 파일만 읽는다. 여기서 정의를 바꾸지 않는다.

S1. 구독자는 몇 명이고 자동과 수동은 얼마나 되나
S2. 신규·이탈·재구독은 달마다 얼마나 되나
S3. 자동과 수동으로 나누면 어떤가
S4. 최근 3개월은 전년 동기와 무엇이 다른가

비교 기준: 최근 3개월(2016-12 ~ 2017-02) vs 전년 동기(2015-12 ~ 2016-02)
2017-02 는 만료 후 30일을 다 볼 수 있는 마지막 달이다.
2015-01 부터 기록이 있어 초반은 구독자가 덜 잡히므로, 그래프는 2015-07 부터 그린다.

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
BLUE, ORANGE, GREEN, LIGHT = "#2a78d6", "#eb6834", "#1baf7a", "#9dc8f7"

# 프로젝트 폴더(분석_new/ 와 data/ 가 있는 곳)를 찾아 이동한다
here = Path(globals().get("__file__", Path.cwd())).resolve()
os.chdir(next(p for p in [here, *here.parents] if (p / "분석_new").exists() and (p / "data").exists()))
Path("분석_new/output").mkdir(exist_ok=True)

def save(name):
    """그래프를 분석_new/output 에 저장하고 보여준다"""
    plt.savefig(f"분석_new/output/{name}.png", dpi=110)
    plt.show()
con = duckdb.connect()
con.execute("CREATE VIEW expiry AS SELECT * FROM read_parquet('data/new_expiry.parquet')")
con.execute("CREATE VIEW spells AS SELECT * FROM read_parquet('data/new_spells.parquet')")

def q(sql):
    return con.sql(sql).df()

def show(title, df):
    """제목과 표를 출력한다"""
    print(f"\n[{title}]")
    print(df.to_string(index=False))

def clean(ax):
    """그래프 공통 모양"""
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e6e6e6", lw=0.8)
    ax.set_axisbelow(True)

def month_ticks(ax, months):
    ax.set_xticks(range(0, len(months), 3), list(months)[::3], fontsize=9)

# %% 월별 집계 만들기
# 구독 중인 기간 하나 = 1행 (begin_date 부터 stop_date 전까지, 그때의 결제 방식)
#  - 이어진 구독은 다음 결제일에, 끝난 구독은 만료일에 멈춘다.
#  - entered : 그 기간이 어떻게 시작됐나 (신규 / 재구독 / 유지 / 상대 방식에서 전환)
con.execute("""
CREATE OR REPLACE TABLE periods AS
WITH n AS (
    SELECT
        *,
        LEAD(begin_date) OVER w AS next_begin,
        LAG(outcome)     OVER w AS prev_outcome,
        LAG(pay_type)    OVER w AS prev_type,
        COALESCE(SUM(CASE WHEN outcome = 'churned' THEN 1 ELSE 0 END) OVER (
            PARTITION BY msno ORDER BY tx_date
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS spell_no
    FROM expiry
    WINDOW w AS (PARTITION BY msno ORDER BY tx_date)
),
x AS (
    SELECT
        msno, pay_type, outcome, begin_date, prev_outcome, prev_type,
        CASE WHEN outcome = 'renewed' AND next_begin IS NOT NULL THEN next_begin
             -- 해지로 만료일이 앞당겨져도 구독 시작일보다 앞으로 가지는 않는다 (02 와 같은 처리)
             ELSE GREATEST(expire_date, MIN(begin_date) OVER (PARTITION BY msno, spell_no)) END AS stop_date
    FROM n
)
SELECT
    *,
    CASE WHEN prev_outcome IS NULL       THEN '신규'
         WHEN prev_outcome = 'churned'   THEN '재구독'
         WHEN prev_type <> pay_type      THEN '전환'
         ELSE                                 '유지' END AS entered
FROM x
""")
monthly = q("""
WITH ev AS (
    SELECT LAST_DAY(begin_date) AS month_end, pay_type,
           1 AS active_chg,
           CASE WHEN entered = '신규'   THEN 1 ELSE 0 END AS new_users,
           CASE WHEN entered = '재구독' THEN 1 ELSE 0 END AS resub,
           CASE WHEN entered = '전환'   THEN 1 ELSE 0 END AS switch_in,
           0 AS churned
    FROM periods
    UNION ALL
    SELECT LAST_DAY(stop_date), pay_type, -1, 0, 0, 0,
           CASE WHEN outcome = 'churned' THEN 1 ELSE 0 END
    FROM periods
),
m AS (
    SELECT month_end, pay_type, SUM(active_chg) AS chg, SUM(new_users) AS new_users,
           SUM(resub) AS resub, SUM(switch_in) AS switch_in, SUM(churned) AS churned
    FROM ev
    GROUP BY month_end, pay_type
)
SELECT STRFTIME(month_end, '%Y-%m') AS month, pay_type, new_users, churned, resub, switch_in,
       SUM(chg) OVER (PARTITION BY pay_type ORDER BY month_end) AS active      -- 월말 구독자
FROM m
QUALIFY month BETWEEN '2015-06' AND '2017-02'                                  -- DuckDB 문법
ORDER BY month, pay_type
""")
# 전환: 상대 방식으로 나간 수 = 상대 방식에서 들어온 수
wide = monthly.pivot(index="month", columns="pay_type")
for me, other in [("자동", "수동"), ("수동", "자동")]:
    wide[("switch_net", me)] = wide[("switch_in", me)] - wide[("switch_in", other)]
    wide[("net", me)] = wide[("new_users", me)] + wide[("resub", me)] - wide[("churned", me)] + wide[("switch_net", me)]
ITEMS = ["active", "new_users", "churned", "resub", "switch_net", "net"]
part = {name: pd.DataFrame({c: wide[(c, name)] for c in ITEMS}) for name in ["자동", "수동"]}
part["전체"] = part["자동"] + part["수동"]

# 검산: 구독자 증감 = 신규 + 재구독 - 이탈 + 전환,  전체 구독자 = 02의 구독 테이블에서 센 값
spell_active = q("""
SELECT COUNT(*) AS n FROM spells WHERE start_date <= DATE '2017-02-28' AND end_date > DATE '2017-02-28'
""")["n"][0]
print("[검산]")
for name, d in part.items():
    print(f"{name}: 증감 최대 오차 {int((d['active'].diff() - d['net']).abs().max())}명")
print(f"2017-02 구독자: 여기 {int(part['전체'].loc['2017-02', 'active']):,} / 02의 구독 테이블 {spell_active:,}")

# 검산에만 쓴 2015-06 은 뺀다
part = {k: d.loc["2015-07":] for k, d in part.items()}
months = list(part["전체"].index)
PREV, RECENT = slice("2015-12", "2016-02"), slice("2016-12", "2017-02")

# %% S1. 구독자는 몇 명이고 자동과 수동은 얼마나 되나
fig, ax = plt.subplots(figsize=(11, 4.5))
for name, color in [("전체", "#555555"), ("자동", BLUE), ("수동", ORANGE)]:
    y = part[name]["active"] / 1e4
    ax.plot(range(len(y)), y, color=color, lw=2, label=name)
    for mth in ["2016-02", "2017-02"]:
        i = months.index(mth)
        ax.annotate(f"{y.iloc[i]:.1f}만", (i, y.iloc[i]), xytext=(0, 7), textcoords="offset points", ha="center", fontsize=9)
    ax.annotate(name, (len(y) - 1, y.iloc[-1]), xytext=(12, 0), textcoords="offset points", va="center", fontsize=10)
month_ticks(ax, months)
ax.set_xlim(-0.5, len(months) + 0.8)
ax.set_ylim(0, part["전체"]["active"].max() / 1e4 * 1.18)
ax.set_ylabel("월말 구독자 (만 명)")
ax.set_title("월말 유료 구독자 수 (그달 말의 결제 방식 기준)", loc="left")
ax.legend(frameon=False, loc="upper left", ncol=3)
clean(ax)
plt.tight_layout()
save("03_S1_구독자수")

# %% S2. 신규·이탈·재구독은 달마다 얼마나 되나
LINES = [("new_users", "신규", BLUE, -8), ("churned", "이탈", ORANGE, 8), ("resub", "재구독", GREEN, 0)]
def flow_lines(ax, d, title):
    for col, name, color, dy in LINES:
        y = d[col] / 1e4
        ax.plot(range(len(y)), y, color=color, lw=2, label=name)
        ax.annotate(f"{name} {y.iloc[-1]:.1f}만", (len(y) - 1, y.iloc[-1]), xytext=(7, dy),
                    textcoords="offset points", va="center", fontsize=9)
    month_ticks(ax, months)
    ax.set_xlim(-0.5, len(months) + 2.6)
    ax.set_title(title, loc="left")
    ax.set_ylabel("월 인원 (만 명)")
    ax.legend(frameon=False, loc="upper right", ncol=3)
    clean(ax)

fig, ax = plt.subplots(figsize=(11, 4.5))
flow_lines(ax, part["전체"], "월별 신규·이탈·재구독 (전체)")
ax.set_ylim(0, None)
plt.tight_layout()
save("03_S2_월별흐름")

# %% S3. 자동과 수동으로 나누면 어떤가 (축 범위는 같다)
# 신규·재구독은 시작할 때, 이탈은 끝나기 직전의 결제 방식으로 나눈다.
fig, axes = plt.subplots(1, 2, figsize=(17, 4.8), sharey=True)
for ax, name in zip(axes, ["자동", "수동"]):
    flow_lines(ax, part[name], f"{name}결제: 월별 신규·이탈·재구독")
axes[0].set_ylim(0, None)
plt.tight_layout()
save("03_S3_자동수동흐름")

# %% S3-1 자동 → 수동, 수동 → 자동 전환 (구독을 이어 가며 방식만 바꿈)
sw = pd.DataFrame({"수동 → 자동": wide[("switch_in", "자동")], "자동 → 수동": wide[("switch_in", "수동")]}).loc["2015-07":]
fig, ax = plt.subplots(figsize=(11, 4))
for name, color in [("수동 → 자동", BLUE), ("자동 → 수동", ORANGE)]:
    ax.plot(range(len(sw)), sw[name] / 1e4, color=color, lw=2, label=name)
month_ticks(ax, months)
ax.set_ylim(0, None)
ax.set_ylabel("월 인원 (만 명)")
ax.set_title("결제 방식 전환", loc="left")
ax.legend(frameon=False)
clean(ax)
plt.tight_layout()
save("03_S3-1_방식전환")

# %% S4. 최근 3개월은 전년 동기와 무엇이 다른가 (월평균)
NAMES = {"new_users": "신규", "churned": "이탈", "resub": "재구독", "switch_net": "전환(순)", "net": "순증"}
fig, axes = plt.subplots(1, 3, figsize=(18, 4.8), sharey=True)
for ax, name in zip(axes, ["전체", "자동", "수동"]):
    cols = [c for c in NAMES if not (name == "전체" and c == "switch_net")]
    for s, dx, color, label in [(PREV, -0.2, LIGHT, "전년 동기 (2015-12 ~ 2016-02)"), (RECENT, 0.2, BLUE, "최근 3개월 (2016-12 ~ 2017-02)")]:
        v = [part[name].loc[s, c].mean() / 1e4 for c in cols]
        bars = ax.bar([i + dx for i in range(len(cols))], v, width=0.37, color=color, label=label)
        ax.bar_label(bars, fmt="%.2f", padding=3, fontsize=9)
    ax.axhline(0, color="#333333", lw=1)
    ax.set_xticks(range(len(cols)), [NAMES[c] for c in cols])
    ax.set_title(name, loc="left")
    ax.margins(y=0.15)
    clean(ax)
axes[0].set_ylabel("월평균 (만 명)")
axes[0].legend(frameon=False, loc="upper right", fontsize=9)
plt.suptitle("최근 3개월과 전년 동기 비교")
plt.tight_layout()
save("03_S4_전년동기비교")

# %% S4-1 비교표
rows = []
for name in ["전체", "자동", "수동"]:
    for c in ["new_users", "churned", "resub", "switch_net", "net"]:
        a, b = part[name].loc[PREV, c].mean(), part[name].loc[RECENT, c].mean()
        rows.append([name, NAMES[c], round(a), round(b), round(b - a), round((b / a - 1) * 100, 1) if a > 0 and c != 'switch_net' else None])
show("S4 월평균 비교", pd.DataFrame(rows, columns=["구분", "항목", "전년 동기", "최근 3개월", "차이", "변화율(%)"]))

act = pd.DataFrame({name: part[name]["active"].loc[["2016-02", "2017-02"]] for name in ["전체", "자동", "수동"]}).T
act["증가"] = act["2017-02"] - act["2016-02"]
act["증가율(%)"] = ((act["2017-02"] / act["2016-02"] - 1) * 100).round(1)
act["전체 증가 중 비중(%)"] = (act["증가"] / act.loc["전체", "증가"] * 100).round(1)
show("S4 월말 구독자", act.reset_index(names="구분"))

# 들어온 사람(신규 + 재구독) 중 재구독의 비중
share = [[name, label, round(100 * part[name].loc[s, "resub"].sum()
          / (part[name].loc[s, "resub"].sum() + part[name].loc[s, "new_users"].sum()), 1)]
         for name in ["전체", "자동", "수동"] for s, label in [(PREV, "전년 동기"), (RECENT, "최근 3개월")]]
show("S4 들어온 사람 중 재구독 비중 (전환 제외)",
     pd.DataFrame(share, columns=["구분", "기간", "재구독 비중(%)"]).pivot(index="구분", columns="기간", values="재구독 비중(%)").reset_index())
