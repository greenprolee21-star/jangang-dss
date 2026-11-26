"""v2 견적 엔진: 구역별 공법 조합 → (기준 달성, 공기, 원가) 분포 → 입찰가별 손실 확률.

한 번의 '뽑기'마다 공법 효율(세척 제거율, 고사리 제거량)과 단가를 범위 안에서 뽑아 계산한다.
같은 뽑기 안에서는 모든 구역이 같은 효율·단가를 쓴다(같은 업체·같은 장비라는 가정).
"""
import itertools
from pathlib import Path

import numpy as np
import pandas as pd

from lib import bid as bidm
from lib import costing, efficiency as eff, schedule

DATA = Path(__file__).resolve().parent.parent / "data" / "v2"
# 단위 환산 정의값 (국제 단위 정의, 출처 등록 대상 아님)
LB_KG = 0.45359237            # 1 lb (kg)
CY_M3 = 0.764554858           # 1 cubic yard (m³)
SHORT_TON_T = 0.90718474      # 1 미국 톤(short ton) = 907.18474 kg
FT2_PER_M2 = 10.7639104       # 1 m² = 10.7639 ft²


def load():
    """표 세 개를 읽고, 출처 원문 그대로 적은 값에서 모형이 쓰는 값을 계산해 채운다."""
    mp = pd.read_csv(DATA / "method_params.csv").set_index("param_id")
    # 고사리 제거량 하한 = Kohda et al. 2022 8년 누적 제거량 ÷ 8년 (원문에 연간 값이 없어 계산)
    mp.loc["PHYTO_RM", "low"] = mp.loc["PHYTO_KOHDA_TOTAL", "low"] / mp.loc["PHYTO_KOHDA_YEARS", "low"]
    costs = pd.read_csv(DATA / "unit_costs.csv")
    # 장항 대안공법 단가 = 사업비 ÷ 오염토양 물량 (보도자료에 단가가 따로 없어 계산)
    ref = pd.read_csv(DATA / "cost_references.csv").set_index("ref_id").loc["JANGHANG_ALT_2017"]
    unit = ref["amount_100m_krw"] * 1e8 / ref["soil_m3"]
    costs.loc[costs["cost_id"] == "STAB_JH", ["low", "high"]] = unit
    general = pd.read_csv(DATA / "general_params.csv")
    return mp, costs, general


def defaults(general: pd.DataFrame) -> dict:
    """원문 단위(천분율·%, 주·년)로 적힌 값을 모형 단위(비율, 월)로 바꾼다."""
    d = {r.param_id: float(r.value) for r in general.itertuples()}
    d["DELAY_RATE_PER_DAY"] = d["DELAY_RATE_PERMILLE"] / 1000
    d["DELAY_CAP"] = d["DELAY_CAP_PCT"] / 100
    d["GA_RATE"] = d["GA_RATE_PCT"] / 100
    d["DAYS_PER_MONTH"] = d["DAYS_PER_WEEK"] * d["WEEKS_PER_YEAR"] / 12
    # 토양 밀도: lb/CY → t/m³ (1 lb = 0.45359237 kg, 1 CY = 0.764554858 m³, 정의값)
    d["SOIL_BD"] = d["SOIL_DENSITY_LB_PER_CY"] * LB_KG / CY_M3 / 1000
    d.setdefault("COST_BASIS", "JANGHANG")
    return d


def simulate(zones, combo: dict, mp, costs, general, opts: dict, n: int = 2000, seed: int = 7) -> dict:
    """combo = {zone_id: 공법 기호}. opts = defaults(general)에 화면 값(standard 등)을 덮어쓴 dict."""
    rng = np.random.default_rng(seed)
    std, bd, depth = opts["standard"], opts["SOIL_BD"], opts["DEPTH_M"]
    e_wash = eff.draws(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], n, rng)
    r_phyto = eff.draws(mp.loc["PHYTO_RM", "low"], mp.loc["PHYTO_RM", "high"], n, rng)
    wash_rate = eff.draws(mp.loc["WASH_RATE", "low"], mp.loc["WASH_RATE", "high"], n, rng) * SHORT_TON_T  # 미터톤/hr
    stab_rate = eff.draws(mp.loc["STAB_RATE", "low"], mp.loc["STAB_RATE", "high"], n, rng)    # t/hr
    uc = costing.draw_unit_costs(costs, general, n, rng, opts.get("COST_BASIS", "JANGHANG"))
    soil_kg_m2 = bd * 1000 * depth
    direct = np.zeros(n)
    met = np.ones(n, bool)
    g = {k: np.zeros(n) for k in eff.METHODS}
    parts = []
    for z in zones:
        m = combo.get(z.zone_id)
        if m is None or z.volume_m3 <= 0:
            continue
        v, t = z.volume_m3, z.volume_m3 * bd
        if m == "D":
            fail = eff.wash_fail_fraction(z.conc_mgkg, std, e_wash)
            c = v * uc["WASH"] + fail * t * uc["DISP"]
            g["D"] += schedule.months_by_rate(t, wash_rate, opts["HOURS_PER_DAY"] * opts.get("WASH_SHIFTS", 1),
                                              opts["DAYS_PER_MONTH"], opts["WASH_UNITS"])
            g["F"] += schedule.months_by_rate(fail * t, opts["DISP_RATE_T_HR"], opts["HOURS_PER_DAY"],
                                              opts["DAYS_PER_MONTH"], opts["DISP_UNITS"])
            note = fail
        elif m == "F":
            c = t * uc["DISP"]
            g["F"] += schedule.months_by_rate(t, opts["DISP_RATE_T_HR"], opts["HOURS_PER_DAY"],
                                              opts["DAYS_PER_MONTH"], opts["DISP_UNITS"])
            note = np.zeros(n)
        elif m == "B":
            c = v * uc["STAB"]
            g["B"] += schedule.months_by_rate(t, stab_rate, opts["HOURS_PER_DAY"],
                                              opts["DAYS_PER_MONTH"], opts["STAB_UNITS"])
            met &= bool(opts.get("RISK_BASED_OK", 0))
            note = np.zeros(n)
        elif m == "C":
            c = z.area_ha * 1e4 * FT2_PER_M2 * uc["PHYTO"]           # 면적 단가 ($/ft² → 원/ft²) × 면적
            drop = r_phyto * 100 / soil_kg_m2                       # mg/kg·년
            years = (np.max(z.conc_mgkg) - std) / drop             # 가장 진한 칸이 기준에 닿는 해
            g["C"] = np.maximum(g["C"], years * 12)                 # 식물정화 구역은 동시에 키운다
            note = years
        else:
            raise ValueError(m)
        direct += c
        parts.append({"zone_id": z.zone_id, "method": m, "cost": c, "note": note})
    dur = schedule.total_months([v for v in g.values() if np.any(v)], opts["MOBILIZATION_MONTHS"], n)
    met &= dur <= opts["DEADLINE_MONTHS"]
    cost = direct * (1 + opts["GA_RATE"])
    return {"cost": cost, "direct": direct, "months": dur, "late": dur - opts["DEADLINE_MONTHS"],
            "met": met, "groups": g, "parts": parts, "e_wash": e_wash, "r_phyto": r_phyto}


def summarize(sim: dict, opts: dict, loss_target: float = 0.10) -> dict:
    c, mo = sim["cost"], sim["months"]
    b = bidm.bid_for_loss(loss_target, c, sim["late"], opts["DELAY_RATE_PER_DAY"], opts["DELAY_CAP"])
    return {"원가 P10(억)": np.quantile(c, .1) / 1e8, "원가 중앙값(억)": np.median(c) / 1e8,
            "원가 P90(억)": np.quantile(c, .9) / 1e8, "공기 중앙값(개월)": float(np.median(mo)),
            "공기 P90(개월)": float(np.quantile(mo, .9)), "기한 준수 확률": float((sim["late"] <= 0).mean()),
            "기준·기한 달성 확률": float(sim["met"].mean()), f"손실 {loss_target:.0%} 입찰가(억)": b / 1e8}


def all_combos(zones, methods=("D", "F", "C", "B")) -> list[dict]:
    ids = [z.zone_id for z in zones if z.volume_m3 > 0]
    return [dict(zip(ids, ms)) for ms in itertools.product(methods, repeat=len(ids))]


def compare(zones, mp, costs, general, opts, n: int = 800, methods=("D", "F", "C", "B")) -> pd.DataFrame:
    rows = []
    for combo in all_combos(zones, methods):
        s = summarize(simulate(zones, combo, mp, costs, general, opts, n=n), opts)
        rows.append({"조합": " / ".join(f"{k}:{v}" for k, v in combo.items()), **combo, **s})
    return pd.DataFrame(rows)
