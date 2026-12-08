"""의사결정 조건 + 목적함수 → 공법 배정 최적화 (교수님 피드백 2026-11-27).

지금까지 ③ 화면은 조합을 모두 계산해 나열만 했다. 여기서는
  1. 사전 조건(제약): 예산 상한, 기준·기한 달성 확률 하한, 쓸 수 있는 공법, 반출 비율 상한, 생태적 공법 비율 하한
  2. 목적함수: 비용 중심 · 기간 중심 · 정책 중심 · 비용 대비 효과 중 하나
을 정하면, 구역 × 공법 배정 전체(공법 4개 × 구역 3개 = 최대 64개)를 빠짐없이 계산해(완전 탐색이라 이 범위에서는
진짜 최적) 조건을 만족하는 배정 중 목적함수가 가장 좋은 것을 고른다. 2단계(하루 단위 공정 시뮬레이션 재검증과
장비 계획 최적화)는 화면(app.py)에서 lib/process_sim.py·lib/optimize.py를 불러 이어 붙인다.

계산은 모두 lib/estimate.py(문헌 범위의 효율·단가를 뽑는 몬테카를로)의 결과에서 나온다. 이 파일은 새 수치를
만들지 않는다. 조건값과 정책 가중치는 화면에서 사용자가 넣는 값이다.

지표 (배정 하나마다)
- 원가 중앙값·P90 (estimate.simulate의 원가: 관리비·이윤이 든 총사업비 단가 × 물량이라 일반관리비를 다시 곱하지 않음,
  지체상금 제외), 공기 중앙값·P90, 기준·기한 달성 확률
- 반출 물량 = 반출(F) 구역 물량 + 세척(D) 구역 물량 × 세척 불합격 비율(뽑기 중앙값)
- 생태적 공법 물량 = 식물정화(C) 구역 물량. 화학·물리적 = 세척(D)·안정화(B)·반출(F)
- 단위 원가 = 원가 중앙값 ÷ (전체 물량 × 기준·기한 달성 확률) → '프로젝트 성공 확률로 보정한 1 m³당 원가'라는 지표.
  기한 안에 실제로 처리될 기대 물량과는 다르다(성공 확률은 프로젝트 전체가 기준·기한을 다 맞출 확률)
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from lib import estimate as est, sizing

OBJECTIVES = {
    "cost": "비용 중심 · 원가 중앙값 최소",
    "time": "기간 중심 · 공기 P90 최소",
    "value": "비용 대비 효과 · 성공 확률로 보정한 1 m³당 원가 최소",
    "policy": "정책 중심 · 정책 점수 최대",
}
SHORT = {"cost": "비용 중심", "time": "기간 중심", "value": "비용 대비 효과", "policy": "정책 중심"}
KIND = {"D": "화학·물리", "B": "화학", "F": "물리 (반출)", "C": "생태"}


@dataclass
class Conditions:
    """사전 조건. None이면 그 조건은 걸지 않는다."""
    budget_eok: float | None = None          # 원가 P90 상한 (억 원)
    min_success: float = 0.0                 # 기준·기한 달성 확률 하한
    methods: tuple = ("D", "F", "C", "B")    # 쓸 수 있는 공법
    max_offsite: float | None = None         # 반출 물량 비율 상한 (0~1)
    min_eco: float = 0.0                     # 생태적 공법 물량 비율 하한 (0~1)
    weights: dict = field(default_factory=lambda: {"onsite": 1.0, "eco": 1.0, "success": 1.0})  # 정책 점수 가중치


UNIT_KEYS = {"D": "WASH_UNITS", "F": "DISP_UNITS", "B": "STAB_UNITS"}   # 공법 묶음 → 장비 수 키 (C는 장비로 못 줄인다)


def size_units(sim: dict, opts: dict, max_units: int, q: float = 0.8, fastest: bool = False,
               caps: dict | None = None) -> dict:
    """장비 1기·조 기준 공법별 개월(뽑기마다)에서, 기한 안에 끝낼 확률이 q가 되는 최소 장비 수 (상한 max_units,
    caps에 키별 상한이 있으면 그 값 — 세척 플랜트는 문헌 사례 최대 대수).

    정적 견적은 공법끼리 동시에 진행하고 개월 = 물량 ÷ (속도 × 장비 수)라서, 필요 장비 수 = ⌈개월 P80 ÷ 쓸 수 있는 개월⌉.
    쓸 수 있는 개월 = 기한 − 착수·준비 기간. fastest면 쓰는 공법의 장비를 모두 상한까지 둔다(기간 중심).
    """
    avail = max(opts["DEADLINE_MONTHS"] - opts["MOBILIZATION_MONTHS"], 1e-9)
    out = {}
    for m, key in UNIT_KEYS.items():
        g = sim["groups"][m]
        top = min(int(max_units), int((caps or {}).get(key, max_units)))
        if np.any(g) and fastest:
            out[key] = top
        elif np.any(g):
            per_one = float(np.quantile(g, q)) * opts[key]          # 지금 장비 수로 계산된 개월 → 1기·조 개월
            out[key] = int(min(max(np.ceil(per_one / avail), 1), top))
        else:
            out[key] = 1
    return out


def metrics(zones, combo: dict, mp, costs, general, opts: dict, n: int = 600, max_units: int | None = None,
            fastest: bool = False) -> dict:
    """배정 하나의 지표. 효율·단가 뽑기는 estimate.simulate와 같다 (같은 seed → 배정끼리 같은 조건에서 비교).
    max_units를 주면 장비 수도 결정 변수로 본다: 기한을 맞추는 최소 장비 수로 다시 계산한다(정적 단계의 장비 규모 산정).
    정적 원가에는 장비 시간 비용이 없어 장비 수가 원가를 바꾸지 않는다. 그 비용은 2단계(공정 시뮬레이션)에서 비교한다."""
    sim = est.simulate(zones, combo, mp, costs, general, opts, n=n)
    units = {k: int(opts[k]) for k in UNIT_KEYS.values()}
    if max_units:
        units = size_units(sim, opts, max_units, fastest=fastest, caps={"WASH_UNITS": sizing.plant_max(mp)})
        sim = est.simulate(zones, combo, mp, costs, general, {**opts, **units}, n=n)
    c, mo = sim["cost"], sim["months"]
    vol = {z.zone_id: z.volume_m3 for z in zones if z.volume_m3 > 0}
    total = sum(vol.values())
    offsite = 0.0
    for p in sim["parts"]:
        if p["method"] == "F":
            offsite += vol[p["zone_id"]]
        elif p["method"] == "D":
            offsite += vol[p["zone_id"]] * float(np.median(p["note"]))
    eco = sum(v for z, v in vol.items() if combo.get(z) == "C")
    dig = sum(v for z, v in vol.items() if combo.get(z) in ("D", "F"))            # 굴착하는 물량 (세척·반출)
    refill = sum(vol[p["zone_id"]] * (1 - float(np.median(p["note"]))) for p in sim["parts"] if p["method"] == "D")
    success = float(sim["met"].mean())
    med = float(np.median(c))
    return {"cost_p50": med, "cost_p90": float(np.quantile(c, 0.9)), "months_p50": float(np.median(mo)),
            "months_p90": float(np.quantile(mo, 0.9)), "on_time": float((sim["late"] <= 0).mean()),
            "success": success, "std_success": float(sim["std_met"].mean()),
            "offsite_share": offsite / total if total else 0.0,
            "eco_share": eco / total if total else 0.0, "volume_m3": total, "dig_m3": dig, "refill_m3": refill,
            "unit_cost": med / (total * success) if total and success > 0 else np.inf, **units}


def evaluate_all(zones, mp, costs, general, opts: dict, methods=("D", "F", "C", "B"), n: int = 600,
                 max_units: int | None = None, fastest: bool = False) -> pd.DataFrame:
    rows = []
    for combo in est.all_combos(zones, methods):
        rows.append({"배정": " / ".join(f"{k}:{v}" for k, v in combo.items()), **combo,
                     **metrics(zones, combo, mp, costs, general, opts, n, max_units, fastest)})
    return pd.DataFrame(rows)


def policy_score(df: pd.DataFrame, w: dict) -> pd.Series:
    """정책 점수 = 가중 평균(현장 처리 비율, 생태적 공법 비율, 기준·기한 달성 확률). 세 값 모두 0~1이라 정규화 없이 더한다."""
    tot = sum(max(float(v), 0.0) for v in w.values()) or 1.0
    return (w.get("onsite", 0) * (1 - df["offsite_share"]) + w.get("eco", 0) * df["eco_share"]
            + w.get("success", 0) * df["success"]) / tot


CHECKS = {   # 조건 이름 → (표 열, 통과 함수)
    "예산": lambda df, c: df["cost_p90"] <= c.budget_eok * 1e8 if c.budget_eok is not None else pd.Series(True, df.index),
    "기준·기한 달성 확률": lambda df, c: df["success"] >= c.min_success,
    "반출 비율": lambda df, c: df["offsite_share"] <= c.max_offsite if c.max_offsite is not None
    else pd.Series(True, df.index),
    "생태적 공법 비율": lambda df, c: df["eco_share"] >= c.min_eco,
}


def feasibility(df: pd.DataFrame, cond: Conditions) -> pd.DataFrame:
    out = pd.DataFrame({k: f(df, cond) for k, f in CHECKS.items()}, index=df.index)
    out["feasible"] = out.all(axis=1)
    return out


def rank(df: pd.DataFrame, objective: str, cond: Conditions) -> pd.DataFrame:
    """조건을 만족하는 배정을 목적함수 순서로. 동점이면 원가 → 공기 순."""
    d = df.join(feasibility(df, cond))
    d["policy_score"] = policy_score(d, cond.weights)
    keys = {"cost": (["cost_p50", "months_p90"], [True, True]),
            "time": (["months_p90", "cost_p50"], [True, True]),
            "value": (["unit_cost", "cost_p50"], [True, True]),
            "policy": (["policy_score", "cost_p50"], [False, True])}[objective]
    return d.sort_values(["feasible", *keys[0]], ascending=[False, *keys[1]]).reset_index(drop=True)


def blocking(df: pd.DataFrame, cond: Conditions) -> pd.DataFrame:
    """조건마다 몇 개 배정을 떨어뜨렸는지, 그 조건 하나만 풀면 몇 개가 살아나는지 (조건이 너무 빡빡할 때 원인 찾기)."""
    f = feasibility(df, cond)
    names = list(CHECKS)
    rows = []
    for k in names:
        others = f[[n for n in names if n != k]].all(axis=1)
        rows.append({"조건": k, "떨어뜨린 배정 수": int((~f[k]).sum()), "이 조건만 풀면 가능한 배정 수": int(others.sum())})
    return pd.DataFrame(rows)


def best_by_each(df: pd.DataFrame, cond: Conditions, df_fast: pd.DataFrame | None = None) -> pd.DataFrame:
    """목적함수마다 고르는 배정 (같은 조건에서 목적만 바꿨을 때 답이 어떻게 달라지는지).
    df_fast = 장비를 상한까지 둔 계산(기간 중심에 쓴다). 없으면 df를 쓴다."""
    rows = []
    for k in OBJECTIVES:
        r = rank(df_fast if (k == "time" and df_fast is not None) else df, k, cond).iloc[0]
        rows.append({"목적": SHORT[k], "고른 배정": r["배정"], "조건 만족": bool(r["feasible"]), **r.to_dict()})
    return pd.DataFrame(rows)


# ---------------- 세 가지 모드 (화면에서는 이것만 고른다) ----------------
# 사용자는 비용·기간·정책 중 하나만 고르고, 나머지 조건은 아래 기본값(가정)을 쓴다. 기본값은 화면에 그대로 보여준다.
MIN_SUCCESS = 0.8      # 기준·기한 달성 확률 하한 (가정: 열에 여덟 번은 맞추는 계획)
MAX_UNITS = 30         # 반출·안정화·굴착·되메움 조 수의 계산 상한 = 화면 입력 최댓값(lib/sizing.CAPS). 근거 있는 동시 투입
                       # 상한이 없어 이 값으로 막지 않고 기한에 맞춰 계산한다. 세척 플랜트만 문헌 사례 최대(WASH_PLANT_MAX, 5기)
MODES = {
    "cost": {"label": "비용 중심", "objective": "value", "fastest": False,
             "goal": "기준을 맞출 것으로 기대되는 1 m³당 원가가 가장 낮은 공정",
             "stage3": "기한 안 준공 목표를 맞춘 장비 계획 중 총비용 최소"},
    "time": {"label": "기간 중심", "objective": "time", "fastest": True,
             "goal": "장비를 상한까지 써서 공기(P90)가 가장 짧은 공정",
             "stage3": "준공 P80이 가장 짧은 장비 계획"},
    "policy": {"label": "정책 중심", "objective": "policy", "fastest": False,
               "goal": "반출을 줄이고(현장 처리) 생태 공법을 늘리며 기준 달성 확률이 높은 공정 (세 항목 같은 가중치)",
               "stage3": "기한 안 준공 목표를 맞춘 장비 계획 중 탄소 최소"},
}


def support_units(row, opts: dict, p: dict, max_units: int = MAX_UNITS) -> dict:
    """공정 시뮬레이션의 공유 장비(굴착·되메움) 조 수: 1단계가 정한 기한 안에 굴착·되메움을 끝낼 최소 조 수.
    굴착 1조 하루 = 속도(t/hr) × 하루 가동 시간, 되메움 1조 하루 = 하루 시공량(m³). 월 가동일은 정적 견적과 같다.
    날씨로 쉬는 날은 넣지 않은 하한이며, 실제 영향은 2단계 시뮬레이션이 보여준다."""
    days = max(opts["DEADLINE_MONTHS"] - opts["MOBILIZATION_MONTHS"], 1e-9) * opts["DAYS_PER_MONTH"]
    exc = row["dig_m3"] * opts["SOIL_BD"] / (p["EXC_RATE_T_HR"] * opts["HOURS_PER_DAY"] * days)
    bf = row["refill_m3"] / (p["BACKFILL_M3_DAY"] * days)
    return {"EXC_UNITS": int(min(max(np.ceil(exc), 1), max_units)),
            "BACKFILL_UNITS": int(min(max(np.ceil(bf), 1), max_units))}


def support_crews(zones, combo: dict, mp, opts: dict, p: dict, finish_months: float) -> dict:
    """굴착·되메움 조 수를 lib/sizing.py(장항 30년 일강수 작업 가능일 + 보정 SIZING_MARGIN, 반출·안정화 구역도 되메움)로
    정한다. finish_months = 그 배정이 끝날 것으로 보는 개월(기한, 세척 플랜트가 사례 최대에 막혀 더 걸리면 그 공기).
    support_units는 비 오는 날을 빼지 않고 세척 구역 합격토만 되메움으로 세어 조 수를 적게 잡았다."""
    fm = float(finish_months) if np.isfinite(finish_months) else float(opts["DEADLINE_MONTHS"])
    rec = sizing.recommend(zones, combo, mp, opts, p, deadline_months=max(fm, float(opts["DEADLINE_MONTHS"])))
    return {"EXC_UNITS": int(max(rec["counts"].get("exc", 0), 1)),
            "BACKFILL_UNITS": int(max(rec["counts"].get("backfill", 0), 1))}


def mode_conditions(mode: str, methods=("D", "F", "C", "B")) -> Conditions:
    return Conditions(min_success=MIN_SUCCESS, methods=tuple(methods))


def with_fastest_feasibility(df: pd.DataFrame, fast: pd.DataFrame) -> pd.DataFrame:
    """1단계 거르기의 '기한 안에 끝날 수 있나'를 장비 상한(fastest=True 표) 기준으로 판정한다 (2026-12-07).

    비용·정책 순위는 최소 장비 표(df)의 원가·출발 장비를 그대로 쓰고, 달성 확률·공기만 장비 상한 표(fast) 값으로 바꾼다.
    최소 장비로만 판정하면 장비를 늘리면 기한을 맞추는 배정(예: 구역 3 세척 + 나머지 안정화)이 2·3단계 장비 최적화 전에
    떨어졌다. 장비 수는 2·3단계(하루 단위 계산)에서 다시 정한다."""
    f = fast.set_index("배정")
    out = df.copy()
    for c in ("success", "std_success", "months_p90", "on_time"):
        if c in f:
            out[c] = out["배정"].map(f[c])
    out["unit_cost"] = np.where(out["success"] > 0, out["cost_p50"] / (out["volume_m3"] * out["success"].clip(lower=1e-9)),
                                np.inf)
    return out


def choose(df: pd.DataFrame, mode: str) -> tuple[pd.DataFrame, float]:
    """모드의 목적함수로 순위를 매긴다. 달성 확률 하한을 맞추는 배정이 없으면 하한을 '가장 높은 달성 확률'까지 낮춘다
    (반환: 순위표, 실제로 쓴 하한)."""
    cond = mode_conditions(mode)
    r = rank(df, MODES[mode]["objective"], cond)
    if r["feasible"].any():
        return r.assign(deadline_relaxed=False), cond.min_success
    # 기한 안에 기준까지 맞추는 배정이 없으면, 기준(법정 정화 기준)은 맞추고 기한만 넘기는 배정 중에서 고른다 (2026-12-07).
    # 예전에는 하한을 '가장 높은 달성 확률'(0일 수 있음)까지 낮춰, 기준을 못 맞추는 공법(위해성 승인 없는 안정화 등)이 뽑혔다.
    # 기한을 넘겨도 하루 단위 계산의 상한(process_params MAX_YEARS, 15년) 안에는 끝나야 후보로 본다 (식물정화 수십~수백 년 배정 제외)
    from lib import process_sim as _ps
    horizon_m = float(_ps.load_params()["MAX_YEARS"]) * 12
    ok = (df["std_success"] >= cond.min_success) & (df["months_p90"] <= horizon_m) if "std_success" in df else None
    if ok is not None and ok.any():
        d2 = df.assign(success=np.where(ok, df["std_success"], 0.0))
        d2["unit_cost"] = d2["cost_p50"] / (d2["volume_m3"] * d2["success"].clip(lower=1e-9))
        return rank(d2, MODES[mode]["objective"], cond).assign(deadline_relaxed=True), cond.min_success
    best = float(df["success"].max())
    cond.min_success = best
    return rank(df, MODES[mode]["objective"], cond).assign(deadline_relaxed=False), best


def pick_plan(front: pd.DataFrame, mode: str, target: float) -> tuple[dict, bool]:
    """3단계 파레토 앞면에서 모드에 맞는 장비 계획 (반환: 계획, 목표 충족 여부)."""
    det = (front["cost_undetermined"] <= 0) if "cost_undetermined" in front else np.isfinite(front["cost_p50"])
    front = front[det] if det.any() else front          # 원가 미정 회차가 있는 계획은 비용 기준 선택에서 뺀다 (검증 E06)
    pool = front[front["on_time"] >= target]
    met = not pool.empty
    pool = pool if met else front
    if mode == "time":
        r = front.sort_values(["months_p80", "cost_p50"]).iloc[0]
    elif mode == "policy":
        r = pool.sort_values(["co2_p50", "cost_p50"]).iloc[0]
    else:
        r = pool.sort_values("cost_p50").iloc[0]
    return r.to_dict(), met
