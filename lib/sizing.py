"""추천 장비 수 (정적 계산): 공법 조합과 준공 기한에서 공정마다 몇 기·조가 있어야 기한 안에 끝나는지 바로 계산한다.

⑦ 공정 시뮬레이션 기반 최적화(lib/optimize.py)는 계획마다 하루 단위 시뮬레이션을 돌려 1~2분이 걸린다. 이 모듈은
그 출발점과 ②·③ 화면의 비교용으로, 물량 ÷ (1기·조 하루 처리량 × 기한 안 작업 가능일)을 올림한 값을 낸다.

공정과 물량 (조합에서)
    세척 플랜트  = 세척(D) 구역 흙 (t)
    굴착        = 세척(D) + 반출(F) 구역 흙 (t). 굴착 장비가 두 공법 흙을 함께 판다 (lib/process_sim.py와 같음)
    반출        = 반출(F) 구역 흙 + 세척 불합격토 (t). 불합격토 = 세립분·슬러지(WASH_FINES 범위 중앙값) + 조립분 중 세척 뒤
                  기준 초과분(세척 제거율 범위 중앙값으로 계산, lib/efficiency.wash_reject_fraction)
    되메움      = 세척·반출·안정화 구역 체적 (m³). 안정화 블록의 복토·정지도 같은 조가 한다 (process_sim과 같음)
    안정화      = 안정화(B) 구역 흙 (t)
    식물정화(C)는 장비 수가 아니라 식재 인원·고사리 제거량이 공기를 정해 여기서 세지 않는다 (수십 년, ② 화면)
1기·조 하루 처리량: 처리 속도 범위의 중앙값(균등분포라 (하한 + 상한) ÷ 2) × 하루 가동 시간 (세척만 교대 수를 곱함).
    하루 반출 상한은 출처가 없어 기본 계산에 넣지 않는다(공정 감사 P13·Z04). p에 HAUL_DAY_CAP_T를 넣으면(민감도 계산,
    process_params.csv의 HAUL_DAY_CAP_SENS_T) 반출은 그 값을 넘지 못하고, 상한을 넘는 반출 조는 추천하지 않는다
작업 가능일: process_sim과 같은 달력(주 가동일, 양력 고정 공휴일, 착수·준비 기간)과 장항 일강수 30년. 착공 월 1일부터
    시작하는 30개 연도마다 굴착·운반·혼합·되메움이 가능한 날(비·한파 아님)과 세척 가능한 날(비 와도 돎, 한파는 설정대로)을
    세어 평균한다
보정 계수 SIZING_MARGIN (process_params.csv, 가정): 정적 계산은 공정이 서로 기다리지 않는다고 보지만 하루 단위 계산에서는
    굴착 → 야적 → 세척 → 되메움이 줄지어 늦어진다. 필요한 작업일에 이 계수를 곱해 장비 수를 정한다
    (scripts/calibrate_sizing.py로 기본 사례의 동적 계산에서 구한 값, 근거는 그 스크립트의 설명)
상한: 세척 플랜트는 한 현장에서 동시에 돌린 문헌 사례 최대 대수(method_params.csv WASH_PLANT_MAX = 5기, 런던 올림픽
    공원 2010. 장항 매입구역·도쿄 도요스는 3기). 동시 대수를 제한한 지침은 찾지 못해 '사례 최대'를 상한으로 쓴다.
    굴착·반출·되메움·안정화 조 수는 근거 있는 상한이 없어 화면 입력의 최댓값(30조)까지 계산으로 정한다.
    상한으로도 기한을 못 맞추면 상한 값과 그때의 정적 공기를 돌려준다.
원가 비교(compare): 단가는 총사업비 단가라 반입·현장 관리비를 더하지 않고, 기한 대비 공기 차이의 간접비(lib/fleet.schedule_delta,
    집행기준 제73조①, 일반관리비 제76조)만 더한다.
"""
import math

import numpy as np
import pandas as pd

from lib import efficiency as eff, estimate as est, fleet
from lib import process_sim as ps

STAGES = ("wash", "exc", "haul", "backfill", "stab")
LABEL = {"wash": "세척 플랜트", "exc": "굴착", "haul": "반출", "backfill": "되메움", "stab": "안정화"}
UNIT = {"wash": "기", "exc": "조", "haul": "조", "backfill": "조", "stab": "조"}
CAPS = {"wash": 60, "exc": 30, "haul": 30, "backfill": 30, "stab": 30}     # 화면 입력(app.py)의 최댓값과 같다 (세척은 plant_max로 줄인다)
WASH_DAY = ("wash",)                       # 비 오는 날에도 일하는 공정 (WASH_IN_RAIN=1일 때)
EPS = 1e-9
_DAYS_CACHE: dict = {}


def plant_max(mp) -> int:
    """세척 플랜트 상한 = 한 현장 동시 가동 문헌 사례 최대 대수 (method_params.csv WASH_PLANT_MAX)."""
    return int(mp.loc["WASH_PLANT_MAX", "high"])


def caps_for(mp) -> dict:
    """공정별 장비 상한: 세척은 문헌 사례 최대, 나머지는 화면 입력 최댓값."""
    return {**CAPS, "wash": min(CAPS["wash"], plant_max(mp))}


def mid(mp, key: str) -> float:
    """처리 속도·효율 범위의 중앙값 (균등분포 뽑기의 중앙값)."""
    return (float(mp.loc[key, "low"]) + float(mp.loc[key, "high"])) / 2


def quantities(zones, combo: dict, mp, opts: dict) -> dict:
    """공정별 물량. 무게는 t, 되메움은 m³. phyto_ha = 식물정화 면적(장비 수 계산에는 쓰지 않음)."""
    bd, std = opts["SOIL_BD"], opts["standard"]
    e_mid = np.array([mid(mp, "WASH_EFF")])
    w_mid = mid(mp, "WASH_FINES") / 100
    ton = {m: 0.0 for m in ps.SUPPORTED}
    reject, phyto_ha = 0.0, 0.0
    for z in zones:
        m = combo.get(z.zone_id)
        if m is None or z.volume_m3 <= 0:
            continue
        t = z.volume_m3 * bd
        ton[m] += t
        if m == "D":
            reject += t * float(eff.wash_reject_fraction(z.conc_mgkg, std, e_mid, w_mid)[0])
        elif m == "C":
            phyto_ha += z.area_ha
    return {"wash": ton["D"], "exc": ton["D"] + ton["F"], "haul": ton["F"] + reject,
            "backfill": (ton["D"] + ton["F"] + ton["B"]) / bd, "stab": ton["B"], "phyto_ha": phyto_ha,
            "reject_t": reject}


def day_rates(mp, opts: dict, p: dict) -> dict:
    """1기·조 하루 처리량 (t/일, 되메움은 m³/일)."""
    h = opts["HOURS_PER_DAY"]
    return {"wash": mid(mp, "WASH_RATE") * est.SHORT_TON_T * h * opts.get("WASH_SHIFTS", 1),
            "exc": p["EXC_RATE_T_HR"] * h, "haul": opts["DISP_RATE_T_HR"] * h,
            "backfill": p["BACKFILL_M3_DAY"], "stab": mid(mp, "STAB_RATE") * h}


def workable_days(opts: dict, p: dict, weather=None) -> dict:
    """착공일부터 날마다 '그날까지 쌓인 평균 작업 가능일' (process_sim과 같은 달력·날씨 규칙, 30개 연도 평균).
    반환: {"dry": (n_days,) 굴착·운반·혼합·되메움, "wash": (n_days,) 세척}. 착수·준비 기간에는 0."""
    key = (int(p["START_MONTH"]), float(p["RAIN_STOP_MM"]), int(p.get("COLD_STOP_ON", 0)), float(p["COLD_STOP_C"]),
           int(p["WASH_IN_RAIN"]), int(opts["DAYS_PER_WEEK"]), int(p["HOLIDAYS_ON"]), float(p["MAX_YEARS"]),
           float(opts["MOBILIZATION_MONTHS"]), weather is None)
    if weather is None and key in _DAYS_CACHE:
        return _DAYS_CACHE[key]
    w = ps.load_weather() if weather is None else weather
    n_days = int(p["MAX_YEARS"] * 365.25)
    _, work = ps.calendar(n_days, p["START_MONTH"], opts["DAYS_PER_WEEK"], bool(p["HOLIDAYS_ON"]))
    active = work.copy()
    active[:int(round(opts["MOBILIZATION_MONTHS"] * ps.DAYS_PER_MONTH_CAL))] = False
    t = w["date"].values
    years = np.unique(w["date"].dt.year)
    first = np.array([np.datetime64(f"{y}-{int(p['START_MONTH']):02d}-01") for y in years])
    ii = (np.searchsorted(t, first)[:, None] + np.arange(n_days)[None, :]) % len(t)
    rain = w["precip_mm"].values[ii] >= p["RAIN_STOP_MM"]
    cold = (w["tmin_c"].values[ii] <= p["COLD_STOP_C"]) if p.get("COLD_STOP_ON", 0) else np.zeros_like(rain)
    dry = active[None, :] & ~(rain | cold)
    wash = active[None, :] & (~cold if p["WASH_IN_RAIN"] else ~(rain | cold))
    out = {"dry": np.cumsum(dry.mean(axis=0)), "wash": np.cumsum(wash.mean(axis=0))}
    if weather is None:
        _DAYS_CACHE[key] = out
    return out


def _finish_day(cum: np.ndarray, need_days: float) -> float:
    """평균 작업 가능일 누적이 need_days에 닿는 날 (착공일 = 0). 상한 안에 못 닿으면 무한대."""
    if need_days <= EPS:
        return 0.0
    d = int(np.searchsorted(cum, need_days - EPS, side="left"))
    return float(d) if d < len(cum) else math.inf


def schedule(q: dict, counts: dict, rates: dict, days: dict, p: dict, opts: dict, margin: float = 1.0) -> dict:
    """주어진 장비 수의 공정별 정적 공기(개월, 착공일부터). margin을 곱한 작업일로 계산하면 보정 공기가 된다."""
    mob = opts["MOBILIZATION_MONTHS"]
    out = {}
    for k in STAGES:
        if q[k] <= EPS:
            continue
        n = max(int(counts.get(k, 0)), 0)
        per_day = rates[k] * n
        if k == "haul":
            per_day = min(per_day, p.get("HAUL_DAY_CAP_T", math.inf))
        if per_day <= 0:
            out[k] = math.inf
            continue
        cum = days["wash" if k in WASH_DAY else "dry"]
        out[k] = _finish_day(cum, margin * q[k] / per_day) / ps.DAYS_PER_MONTH_CAL
    return {"stage_months": out, "months": max(out.values()) if out else float(mob)}


def recommend(zones, combo: dict, mp, opts: dict, p: dict, weather=None, deadline_months: float | None = None,
              margin: float | None = None, caps: dict | None = None) -> dict:
    """기한 안에 끝나는 가장 작은 장비 수 (정적 계산).
    반환: counts(공정별 기·조, 안 쓰는 공정은 0), binding(가장 늦게 끝나는 공정), months(그 장비로 보정 공기, 개월),
    months_raw(보정 없는 정적 공기), attainable(상한 안에서 기한을 맞추나), limit(못 맞추면 막는 공정: 'cap', 그리고
    p에 HAUL_DAY_CAP_T를 넣은 민감도 계산에서만 'haul_day'), used, q(물량), rates, margin, deadline."""
    caps = {**caps_for(mp), **(caps or {})}
    deadline = float(opts["DEADLINE_MONTHS"] if deadline_months is None else deadline_months)
    margin = float(p.get("SIZING_MARGIN", 1.0) if margin is None else margin)
    q = quantities(zones, combo, mp, opts)
    rates = day_rates(mp, opts, p)
    days = workable_days(opts, p, weather)
    end = min(int(deadline * ps.DAYS_PER_MONTH_CAL), len(days["dry"])) - 1   # 기한 날 (착공일 = 0)
    counts, limit = {}, {}
    used = {k: q[k] > EPS for k in STAGES}
    haul_cap = p.get("HAUL_DAY_CAP_T", math.inf)                       # 기본 계산은 상한 없음 (민감도만)
    haul_max = max(1, math.ceil(haul_cap / rates["haul"] - EPS)) if math.isfinite(haul_cap) else caps["haul"]
    for k in STAGES:
        if not used[k]:
            counts[k] = 0
            continue
        avail = days["wash" if k in WASH_DAY else "dry"][end] if end >= 0 else 0.0
        top = min(caps[k], haul_max) if k == "haul" else caps[k]
        need = math.inf if avail <= EPS else math.ceil(margin * q[k] / (rates[k] * avail) - 1e-9)
        if k == "haul" and margin * q[k] / max(avail, EPS) > haul_cap + EPS:
            limit[k] = "haul_day"                                              # 조를 늘려도 하루 상한에 막힘
        elif need > caps[k]:
            limit[k] = "cap"
        counts[k] = int(max(1, min(need, top)))
    s_adj = schedule(q, counts, rates, days, p, opts, margin)
    wash_m = s_adj["stage_months"].get("wash", 0.0)
    if limit.get("wash") == "cap" and math.isfinite(wash_m) and wash_m > deadline + EPS:
        # 세척 플랜트가 사례 최대에 막혀 기한을 넘기면, 나머지 장비는 기한이 아니라 세척이 끝나는 시점에 맞춰 잡는다
        # (기한에 맞추면 세척을 기다리며 노는 장비만 늘어난다). 기한 판정(attainable·limit)은 원래 기한 기준 그대로
        rest = recommend(zones, combo, mp, opts, p, weather, deadline_months=wash_m, margin=margin, caps=caps)
        counts = {**rest["counts"], "wash": counts["wash"]}
        s_adj = schedule(q, counts, rates, days, p, opts, margin)
    s_raw = schedule(q, counts, rates, days, p, opts, 1.0)
    sm = s_adj["stage_months"]
    binding = max(sm, key=sm.get) if sm else None
    return {"counts": counts, "used": used, "binding": binding, "months": s_adj["months"], "months_raw": s_raw["months"],
            "stage_months": sm, "attainable": not limit and s_adj["months"] <= deadline + 1e-9, "limit": limit,
            "q": q, "rates": rates, "margin": margin, "deadline": deadline}


def as_inputs(rec: dict) -> dict:
    """화면 입력용 (최솟값 1): 안 쓰는 공정은 1로 둔다 (app.py 입력과 lib/optimize.py의 출발 계획이 1부터)."""
    return {k: max(1, int(rec["counts"].get(k, 0))) for k in STAGES}


def apply(rec: dict, opts: dict, p: dict) -> tuple[dict, dict]:
    """추천 장비 수를 일반 계수(opts: 세척·반출·안정화)와 공정 계수(p: 굴착·되메움)에 넣는다."""
    n = as_inputs(rec)
    return ({**opts, "WASH_UNITS": n["wash"], "DISP_UNITS": n["haul"], "STAB_UNITS": n["stab"]},
            {**p, "EXC_UNITS": n["exc"], "BACKFILL_UNITS": n["backfill"]})


def text(rec: dict) -> str:
    """'플랜트 3기 · 굴착 2조 · …' (안 쓰는 공정은 뺀다)."""
    names = {"wash": "플랜트", **{k: LABEL[k] for k in STAGES if k != "wash"}}
    return " · ".join(f"{names[k]} {rec['counts'][k]}{UNIT[k]}" for k in STAGES if rec["used"][k]) or "장비 없음"


def schedule_extra(months, opts: dict, f: dict | None = None) -> np.ndarray:
    """정적 계산에 더할 계획 간 차액 (원, 일반관리비 포함) = 기한 대비 공기 차이 × 월 간접노무비 (lib/fleet.schedule_delta,
    집행기준 제73조①·제76조). 기한보다 빠르면 음수. 장비 유휴비는 정적 계산에 대기일이 없어 넣지 않는다."""
    f = fleet.load_params() if f is None else f
    return fleet.schedule_delta(months, opts, f) * (1 + opts["GA_RATE"])


def haul_cap_sensitivity(zones, combo: dict, mp, opts: dict, p: dict, weather=None) -> dict | None:
    """민감도: 출처 없는 하루 반출 상한(HAUL_DAY_CAP_SENS_T)을 두면 추천이 어떻게 바뀌나. 반출 공정이 없으면 None."""
    cap = p.get("HAUL_DAY_CAP_SENS_T")
    if cap is None or not np.isfinite(cap):
        return None
    rec = recommend(zones, combo, mp, opts, {**p, "HAUL_DAY_CAP_T": float(cap)}, weather)
    return rec if rec["used"]["haul"] else None


def compare(zones, mp, costs, general, opts: dict, p: dict, n: int = 600, methods=("D", "F", "C", "B"),
            weather=None, loss_target: float = 0.10):
    """③ 조합 비교: 조합마다 그 조합의 추천 장비 수로 정적 견적(lib/estimate.simulate)을 돌리고, 기한 대비 공기 차이의
    간접비(제73조①, 일반관리비 포함)를 원가에 더한다. 단가에 든 반입·현장 관리비는 다시 더하지 않는다(cost.md F1·A5)."""
    f = fleet.load_params()
    rows = []
    for combo in est.all_combos(zones, methods):
        rec = recommend(zones, combo, mp, opts, p, weather)
        oo, _ = apply(rec, opts, p)
        sim = est.simulate(zones, combo, mp, costs, general, oo, n=n)
        extra = schedule_extra(sim["months"], oo, f)
        sim = {**sim, "cost": sim["cost"] + extra}
        s = est.summarize(sim, oo, loss_target)
        c = rec["counts"]
        rows.append({"조합": " / ".join(f"{k}:{v}" for k, v in combo.items()), **combo, **s,
                     "추천 플랜트": c["wash"], "추천 굴착": c["exc"], "추천 반출": c["haul"], "추천 되메움": c["backfill"],
                     "추천 안정화": c["stab"], "공기 차이 간접비(억)": float(np.median(extra)) / 1e8,
                     "추천 장비로 정적 공기(개월)": rec["months"], "추천 장비로 기한 가능": rec["attainable"],
                     "가장 늦게 끝나는 공정": LABEL.get(rec["binding"], "")})
    return pd.DataFrame(rows)
