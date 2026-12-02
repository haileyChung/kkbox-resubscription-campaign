"""08. A/B 테스트 설계: 트랙별 대상의 기준 재구독률, 모이는 인원, 필요한 표본

07까지의 결과는 관찰 비교라 효과를 증명하지 못한다. 그래서 실험으로 확인할 대상과 크기를 계산한다.
대상은 이탈한 순간과 그날까지 알 수 있는 것으로만 고른다.

VS Code 에서 셀(# %%) 단위로 위에서부터 실행한다.
"""
# %% 준비
import os
from math import sqrt
from pathlib import Path
from statistics import NormalDist

import duckdb
import pandas as pd

pd.set_option("display.max_rows", 200, "display.max_columns", 30, "display.width", 250)
here = Path(globals().get("__file__", Path.cwd())).resolve()
os.chdir(next(p for p in [here, *here.parents] if (p / "분석_new").exists() and (p / "data").exists()))
con = duckdb.connect()
con.execute("CREATE VIEW spells AS SELECT * FROM read_parquet('data/new_spells.parquet')")
con.execute("CREATE VIEW listen AS SELECT * FROM read_parquet('data/new_listen.parquet') WHERE kind = '이탈'")

def q(sql):
    return con.sql(sql).df()

def show(title, sql):
    print(f"\n[{title}]")
    print((q(sql) if isinstance(sql, str) else sql).to_string(index=False))

def n_per_group(p, mde, alpha=0.05, power=0.8):
    """두 비율 비교에 필요한 집단당 인원 (양측)"""
    z = NormalDist().inv_cdf
    p2, pbar = p + mde, p + mde / 2
    return ((z(1 - alpha / 2) * sqrt(2 * pbar * (1 - pbar)) + z(power) * sqrt(p * (1 - p) + p2 * (1 - p2))) / mde) ** 2

def detectable_mde(p, n, alpha=0.05, power=0.8):
    """집단당 n명일 때 검출할 수 있는 최소 차이 (n_per_group 의 역산, 이분 탐색)"""
    lo, hi = 0.0001, 0.5
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if n_per_group(p, mid, alpha, power) > n else (lo, mid)
    return hi

# %% 대상 정하기와 기준 재구독률
# 2015-10-01 ~ 2016-09-30 이탈 (1년). 기준일(day0)까지 안 돌아온 사람의 다음 90일 재구독률과 월평균 인원.
con.execute("""
CREATE OR REPLACE TABLE c AS
SELECT s.*, COALESCE(l.before7, 0) AS before7,
       CASE WHEN s.end_pay_type = '자동' THEN '자동' WHEN s.end_plan_days IN (30, 31) THEN '수동 30일권' END AS track
FROM spells AS s
LEFT JOIN listen AS l ON l.msno = s.msno AND l.ref_date = s.end_date
WHERE s.end_outcome = 'churned' AND s.end_date BETWEEN DATE '2015-10-01' AND DATE '2016-09-30'
""")
TARGETS = [
    ("수동 30일권", "첫 이탈 전체",               31, "spell_no = 0"),
    ("수동 30일권", "첫 이탈 전체",               61, "spell_no = 0"),
    ("수동 30일권", "첫 이탈 + 한 달 이하 (최종 대상)", 31, "spell_no = 0 AND end_date - start_date <= 31"),
    ("수동 30일권", "첫 이탈 + 한 달 이하 (최종 대상)", 61, "spell_no = 0 AND end_date - start_date <= 31"),
    ("수동 30일권", "2번째 이상 이탈 (비교)",      61, "spell_no > 0"),
    ("자동",        "해지 전체",                   31, "end_by_cancel = 1"),
    ("자동",        "해지 + 떠나기 전 7일에 들음", 31, "end_by_cancel = 1 AND before7 >= 1"),
    ("자동",        "해지 + 떠나기 전 7일에 들음", 61, "end_by_cancel = 1 AND before7 >= 1"),
    ("자동",        "해지 + 7일간 안 들음 (비교)", 31, "end_by_cancel = 1 AND before7 = 0"),
]
rows = []
for track, name, day0, cond in TARGETS:
    r = q(f"""
    SELECT COUNT(*) / 12.0 AS per_month,
           AVG(CASE WHEN days_to_resub BETWEEN {day0} AND {day0 + 89} THEN 1 ELSE 0 END) AS base
    FROM c
    WHERE track = '{track}' AND {cond} AND (days_to_resub IS NULL OR days_to_resub >= {day0})
    """).iloc[0]
    row = {"트랙": track, "대상": name, "기준일": day0, "월 인원": round(r["per_month"]), "기준 90일 재구독(%)": round(100 * r["base"], 1)}
    for mde in (0.03, 0.05):
        n = n_per_group(r["base"], mde)
        row[f"{mde:.0%}p: 집단당"] = round(n)
        row[f"{mde:.0%}p: 2집단 모집(월)"] = round(2 * n / r["per_month"], 1)
    rows.append(row)
ab = pd.DataFrame(rows)
show("08 대상별 기준값과 필요 표본 (양측 5%, 검정력 80%)", ab)

# %% 최종 설계: 초기 이탈 고객, 31일째, 3집단(A 대조 / B 이용권 / C 이용권+자동결제), 1개월 모집
# 매일 그날 만료 31일째가 된 대상자를 A, B, C에 무작위 배정해 바로 발송한다. 1개월 동안 모인 인원을 셋으로 나눈다.
# 기간을 먼저 정했으므로 인원이 정해지고, 그 인원으로 검출할 수 있는 최소 차이(MDE)를 거꾸로 계산한다.
GROUPS, MONTHS = 3, 1
final = ab[(ab["대상"] == "첫 이탈 + 한 달 이하 (최종 대상)") & (ab["기준일"] == 31)].iloc[0]
base = final["기준 90일 재구독(%)"] / 100
recruited = final["월 인원"] * MONTHS
n_g = recruited / GROUPS
show("08 최종 설계 (양측 5%)", pd.DataFrame([{
    "모집 기간(월)": MONTHS, "모집 인원": round(recruited), "집단 수": GROUPS, "집단당": round(n_g),
    "기준 90일 재구독(%)": round(100 * base, 1),
    "검출 가능 최소 차이(%p), 검정력 80%": round(100 * detectable_mde(base, n_g), 1),
    "검출 가능 최소 차이(%p), 검정력 90%": round(100 * detectable_mde(base, n_g, power=0.9), 1),
    "참고: 3%p 검출에 필요한 모집(월)": round(GROUPS * n_per_group(base, 0.03) / final["월 인원"], 1),
}]))
# 결과 확인: 마지막 배정 후 90일(주 지표), 재구독 후 180일(유지율)이 더 걸린다.
