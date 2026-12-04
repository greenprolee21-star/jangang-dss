"""장항 실제 정화 사업 실적과 모형 비교 (검증용, data/v2/janghang_actuals.csv).

실적 값은 기사·논문에서 옮겨 verify/claims.csv에 등록했다. 이 파일은 그 값과 모형 계수로 비교만 계산한다.
1. 세척 플랜트 1기 처리속도: 모형 범위(FRTR, 미국 톤/hr) → m³/hr 환산 vs 장항 3공구 시간당 평균
2. 매입구역 세척 기간: 실적 물량 ÷ (모형 처리속도 × 하루 가동 시간 × 월 가동일 × 실적 설비 수) vs 착수~완료 연월 범위
3. 세척 후 반출 비율: 모형(장항 추정 지도의 세척 구역, 문헌 세척률 범위) vs 실적 '20%대'
4. 비매입구역 월 처리량: 실적 물량 ÷ 실적 기간 (모형 1기 월 처리량과 비교)
"""
import numpy as np
import pandas as pd

from lib import efficiency as eff
from lib import estimate as est

FILE = est.DATA / "janghang_actuals.csv"


def load() -> dict:
    return {r.actual_id: float(r.value) for r in pd.read_csv(FILE).itertuples()}


def months_between(y0: int, m0: int, y1: int, m1: int) -> int:
    """y0년 m0월 1일 착수 ~ y1년 m1월 말 완료까지 개월 수."""
    return (y1 - y0) * 12 + (m1 - m0) + 1


def compare(mp, opts: dict, zones) -> pd.DataFrame:
    a = load()
    bd = opts["SOIL_BD"]
    lo_t, hi_t = (mp.loc["WASH_RATE", k] * est.SHORT_TON_T for k in ("low", "high"))     # 미터톤/hr
    lo_m3, hi_m3 = lo_t / bd, hi_t / bd
    hrs, days = opts["HOURS_PER_DAY"], opts["DAYS_PER_MONTH"]
    plants = a["JH_B_PLANTS"]
    v = a["JH_B_WASH_M3"]
    mo_fast, mo_slow = (v / (r * hrs * days * plants) for r in (hi_m3, lo_m3))
    mo_actual_rate = v / (a["JH_B_RATE_M3H"] * hrs * days * plants)
    y0, m0, y1 = int(a["JH_B_START_YEAR"]), int(a["JH_B_START_MONTH"]), int(a["JH_B_END_YEAR"])
    act_lo, act_hi = months_between(y0, m0, y1, 1), months_between(y0, m0, y1, 12)   # 완료 월이 없어 1~12월 범위

    rng = np.random.default_rng(7)
    e = eff.draws(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], 2000, rng)
    act = [z for z in zones if z.volume_m3 > 0]
    tot = sum(z.volume_m3 for z in act)
    w_fine = eff.draws(mp.loc["WASH_FINES", "low"], mp.loc["WASH_FINES", "high"], 2000, rng) / 100
    # 세척 후 반출 비율 = 세립분·슬러지 + (1 − 세립분) × 기준 초과 조립분 (공정 시뮬레이션과 같은 식, 검증 E03)
    fail = sum(z.volume_m3 * eff.wash_reject_fraction(z.conc_mgkg, opts["standard"], e, w_fine) for z in act) / tot
    nb_month = a["JH_NB_SOIL_M3"] / a["JH_NB_MONTHS"]
    per_plant_month = (lo_m3 * hrs * days, hi_m3 * hrs * days)

    return pd.DataFrame([
        {"항목": "세척 플랜트 1기 처리속도 (m³/hr)", "모형": f"{lo_m3:,.0f} ~ {hi_m3:,.0f}",
         "장항 실적": f"{a['JH_B_RATE_M3H']:g} (3공구 시간당 평균)",
         "대조": "범위 안" if lo_m3 <= a["JH_B_RATE_M3H"] <= hi_m3 else "범위 밖",
         "실적 출처": "V2-JH_B_RATE_M3H"},
        {"항목": f"매입구역 세척 {v / 1e4:,.1f}만 m³(계획 물량) · 설비 {plants:g}대 기간 (개월)",
         "모형": f"{mo_fast:,.0f} ~ {mo_slow:,.0f} (장항 실적 속도면 {mo_actual_rate:,.0f})",
         "장항 실적": f"{act_lo} ~ {act_hi} ({y0}.{m0:02d} 착수 ~ {y1}년 완료, 출처마다 완료 시점 다름)",
         "대조": "겹침" if mo_fast <= act_hi and mo_slow >= act_lo else ("모형이 더 빠름" if mo_slow < act_lo else "모형이 더 느림"),
         "실적 출처": "V2-JH_B_WASH_M3 · V2-JH_B_PLANTS · V2-JH_B_START_YEAR · V2-JH_B_START_MONTH · V2-JH_B_END_YEAR"},
        {"항목": "세척 후 기준 미달로 반출하는 비율", "모형": f"{np.quantile(fail, .1):.0%} ~ {np.quantile(fail, .9):.0%} (중앙 "
                                                     f"{np.median(fail):.0%})",
         "장항 실적": f"{a['JH_B_FAIL_PCT']:g}~{a['JH_B_FAIL_PCT'] + 9:g}% ('{a['JH_B_FAIL_PCT']:g}%대', 공구별)",
         "대조": "겹침" if np.quantile(fail, .1) <= (a["JH_B_FAIL_PCT"] + 9) / 100 and np.quantile(fail, .9) >= a["JH_B_FAIL_PCT"] / 100
         else "모형이 더 높음" if np.quantile(fail, .1) > (a["JH_B_FAIL_PCT"] + 9) / 100 else "모형이 더 낮음",
         "실적 출처": "V2-JH_B_FAIL_PCT"},
        {"항목": "비매입구역 월 처리량 (m³/월)", "모형": f"플랜트 1기 {per_plant_month[0]:,.0f} ~ {per_plant_month[1]:,.0f}",
         "장항 실적": f"{nb_month:,.0f} ({a['JH_NB_SOIL_M3'] / 1e4:,.1f}만 m³ ÷ {a['JH_NB_MONTHS']:g}개월)",
         "대조": f"플랜트 약 {nb_month / per_plant_month[1]:.1f} ~ {nb_month / per_plant_month[0]:.1f}기 분량",
         "실적 출처": "V2-JH_NB_SOIL_M3 · V2-JH_NB_MONTHS"},
    ])
