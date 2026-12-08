"""장비 계획 최적화: ⑦ 공정 시뮬레이션을 계획마다 돌려 비용·공기·탄소를 비교한다 (시뮬레이션 기반 최적화).

결정 변수: 세척 플랜트 수, 세척 교대(1·2), 굴착 조, 반출 조, 되메움 조, 안정화 조
평가: 계획마다 같은 난수(같은 seed → 같은 날씨 연도·효율·단가)로 돌려, 계획 차이가 운이 아니라 계획 때문이게 한다
  총비용 = 처리 원가(단가 × 물량, 단가는 반입·현장 관리·업체 관리비가 든 총사업비 단가) + 계획 간 차액(lib/fleet.py: 기한 대비
          공기 차이의 간접비 = 집행기준 제73조①, 장비 유휴비 = 제73조⑤, 둘에 일반관리비 = 제76조) + 지체상금
  공기 = 준공 P80 (10번 중 8번은 그 안에 끝나는 개월). 상한 안 미완료는 무한대
  탄소 = 경유 + 전력 (lib/energy.py)
찾는 방법
  1. 병목 따라가기: 지금 계획에서 장비 하나씩(+1 조·기, 또는 2교대) 늘린 후보를 모두 평가하고, 지체상금을 뺀 비용
     1원당 P80 공기가 가장 많이 주는 후보로 옮긴다(P80을 0.5개월 넘게 줄이는 후보 중에서). 그런 후보가 없고 기한 안 준공 확률이
     목표보다 낮으면 확률을 1원당 가장 많이 올리는 후보로 옮긴다. 둘 다 없으면 멈춘다. 각 걸음에서 늘린 장비가 그때의 병목이다
  2. 지나온 모든 계획에서 (총비용, P80 공기)의 파레토 앞면을 고르고, 그 계획들을 더 많은 반복으로 다시 계산한다
  3. 추천: 기한 안 준공 확률이 목표 이상인 계획 중 총비용이 가장 낮은 것. 목표를 맞추는 계획이 없으면 가장 빠른 계획
     (P80이 가장 짧은 것, 같으면 총비용이 낮은 것. 그 P80이 이 장비 범위에서 가능한 기한이다)
"""
import numpy as np
import pandas as pd

from lib import energy, fleet, sizing
from lib import process_sim as ps

KEYS = ("wash", "shift", "exc", "haul", "backfill", "stab")
LABEL = {"wash": "세척 플랜트", "shift": "세척 2교대", "exc": "굴착 조", "haul": "반출 조", "backfill": "되메움 조",
         "stab": "안정화 조"}
# 장비 상한: 세척 플랜트는 한 현장 동시 가동 문헌 사례 최대(method_params.csv WASH_PLANT_MAX, 5기), 나머지는 근거 있는 상한이
# 없어 화면 입력 최댓값(lib/sizing.CAPS, 30조)까지 늘릴 수 있게 둔다 (예전 값 6은 근거가 없었다)
MAX_UNITS = sizing.CAPS["exc"]


def unit_caps(mp) -> dict:
    return sizing.caps_for(mp)


def apply(plan: dict, opts: dict, p: dict) -> tuple[dict, dict]:
    oo = {**opts, "WASH_UNITS": plan["wash"], "WASH_SHIFTS": plan["shift"], "DISP_UNITS": plan["haul"],
          "STAB_UNITS": plan["stab"]}
    pp = {**p, "EXC_UNITS": plan["exc"], "BACKFILL_UNITS": plan["backfill"]}
    return oo, pp


def evaluate(plan: dict, units, opts, p, mp, costs, general, weather, n_runs: int, bid_won: float,
             f: dict, e: dict, tariff, seed: int = 7) -> dict:
    oo, pp = apply(plan, opts, p)
    res = ps.simulate(units, oo, mp, costs, general, pp, weather, n_runs=n_runs, seed=seed, basis=oo["COST_BASIS"])
    tc = fleet.time_costs(res, oo, pp, f, bid_won)
    en = energy.account(res, oo, pp, e, f, tariff)
    mo = res["months"]
    done = np.isfinite(mo)
    tot = res["totals"]
    off = (np.asarray(tot["hauled"], float) + np.asarray(tot["switched_ton"], float)) / max(float(units.ton.sum()), 1e-9)
    # 공통 분위수(ps.pq): 전체 N회, 미완료·원가 미정은 맨 뒤 → 그 순위면 inf (= 상한 초과 / 미정)
    return {**plan, "runs": res["runs"], "months_p50": ps.pq(mo, .5), "months_p80": ps.pq(mo, .8),
            "on_time": ps.on_time_share(res), "unfinished": float((~done).mean()),
            "cost_p50": ps.pq(tc["total"], .5), "cost_p90": ps.pq(tc["total"], .9),
            "cost_undetermined": float(np.isnan(tc["total"]).mean()),
            "direct_p50": ps.pq(res["cost"], .5), "extra_p50": float(np.median(tc["extra"])),
            "penalty_p50": float(np.median(tc["penalty"])), "co2_p50": float(np.median(en["co2_t"])),
            "mwh_p50": float(np.median(en["mwh"])), "elec_p50": float(np.median(en["elec_krw"])),
            "offsite_p50": float(np.median(off))}       # 부지 밖으로 나간 흙 ÷ 정화할 흙 전체 (하루 단위 계산, 회차 중앙값)


def shortening(base: dict, c: dict) -> float:
    """P80 공기를 얼마나 줄였나 (개월). 둘 다 상한 초과(inf)면 inf − inf 대신 미완료 비율이 준 만큼을 큰 값으로 본다."""
    b, x = base["months_p80"], c["months_p80"]
    if np.isfinite(b) and np.isfinite(x):
        return b - x
    if not np.isfinite(b) and np.isfinite(x):
        return 1e6                                     # 상한 초과 → 끝나는 계획
    if np.isfinite(b) and not np.isfinite(x):
        return -1e6
    return (base["unfinished"] - c["unfinished"]) * 1e3


def improves(base: dict, c: dict, min_months: float = 0.5) -> bool:
    """다음 걸음으로 옮길 만큼 나아졌나: P80이 0.5개월 넘게 줄거나, 상한 초과에서 끝나는 계획이 되거나,
    둘 다 상한 초과면 미완료 비율이 줄었을 때 (NaN 비교로 탐색이 멈추지 않게)."""
    b, x = base["months_p80"], c["months_p80"]
    if np.isfinite(b) and np.isfinite(x):
        return b - x > min_months
    if not np.isfinite(b) and np.isfinite(x):
        return True
    if not np.isfinite(b) and not np.isfinite(x):
        return c["unfinished"] < base["unfinished"] - 1e-9
    return False


def neighbors(plan: dict, has: dict, caps: dict | None = None) -> list:
    """장비 하나만 늘린 계획들. has = 그 공정이 쓰이는지 (세척·안정화가 없으면 늘리지 않음). caps = 공정별 상한."""
    caps = caps or {k: MAX_UNITS for k in KEYS}
    out = []
    for k in KEYS:
        if not has.get(k, True):
            continue
        q = dict(plan)
        if k == "shift":
            if plan["shift"] >= 2:
                continue
            q["shift"] = 2
        else:
            if plan[k] >= caps.get(k, MAX_UNITS):
                continue
            q[k] = plan[k] + 1
        out.append((k, q))
    return out


def pareto(df: pd.DataFrame, x: str = "cost_p50", y: str = "months_p80", *more: str) -> pd.Series:
    """모든 축이 작을수록 좋은 파레토 앞면 표시 (축은 2개 이상)."""
    vals = df[[x, y, *more]].to_numpy(float)
    front = np.ones(len(df), bool)
    for i in range(len(df)):
        dom = (vals <= vals[i]).all(axis=1) & (vals < vals[i]).any(axis=1)
        front[i] = not dom.any()
    return pd.Series(front, index=df.index)


def optimize(start: dict, units, opts, p, mp, costs, general, weather, bid_won: float, target: float = 0.8,
             n_screen: int = 60, n_final: int = 200, max_steps: int = 8, progress=None) -> dict:
    f, e, tariff = fleet.load_params(), energy.load_params(), energy.load_tariff()
    dig = bool(np.isin(units.method, ["D", "F"]).any())
    # 안정화 실패 블록을 굴착·반출로 바꾸면 순수 안정화 계획도 굴착·반출 장비를 쓴다 (검증 E05)
    sw = bool((units.method == "B").any()) and bool(p.get("STAB_FAIL_TO_DISP", 1))
    has = {"wash": bool((units.method == "D").any()), "shift": bool((units.method == "D").any()),
           "stab": bool((units.method == "B").any()), "exc": dig or sw, "haul": dig or sw, "backfill": True}
    seen = {}
    caps = unit_caps(mp)
    start = {**start, "wash": min(int(start["wash"]), caps["wash"])}     # 출발 계획도 사례 최대를 넘지 않게

    def ev(plan, n):
        key = (tuple(plan[k] for k in KEYS), n)
        if key not in seen:
            seen[key] = evaluate(plan, units, opts, p, mp, costs, general, weather, n, bid_won, f, e, tariff)
        return seen[key]

    cur = dict(start)
    path = [{"step": 0, "changed": "시작", **ev(cur, n_screen)}]
    for step in range(1, max_steps + 1):
        cands = [(k, ev(q, n_screen)) for k, q in neighbors(cur, has, caps)]
        if progress:
            progress(step / (max_steps + 1))
        if not cands:
            break
        base = path[-1]
        # 걸음 규칙: 지체상금을 뺀 비용(처리 원가 + 계획 간 차액)을 1원 더 쓸 때 P80 공기가 가장 많이 주는 장비를 늘린다.
        # 지체상금은 상한(계약금액의 30%)에 닿으면 계획끼리 차이가 없어 걸음 규칙에서 뺀다 (총비용 비교에는 넣는다)
        def gain(c):
            dm = shortening(base, c)
            dc = (c["cost_p50"] - c["penalty_p50"]) - (base["cost_p50"] - base["penalty_p50"])
            if not np.isfinite(dc):                     # 원가 미정 후보는 싸다고 보지 않는다
                dc = np.inf if not np.isfinite(c["cost_p50"]) else -np.inf
            return dm / max(dc, 1e6) if dc > 0 else dm * 1e3
        # 공기를 실제로 줄이는(0.5개월 넘게) 후보 중에서 1원당 단축이 가장 큰 것으로 옮긴다 (2026-12-07). 예전에는 1원당 단축이
        # 가장 큰 후보 하나만 보고, 그 후보가 0.5개월을 못 줄이면 크게 줄이는 다른 장비(예: 세척 플랜트)가 있어도 멈췄다.
        better = [(kk, c) for kk, c in cands if improves(base, c)]
        if better:
            k, best = max(better, key=lambda c: gain(c[1]))
        elif base["on_time"] < target:
            # P80은 더 줄지 않지만 기한 안 준공 확률이 목표보다 낮으면, 확률을 올리는 장비를 늘린다 (2026-12-07).
            # 예: 안정화 실패 회차가 꼬리를 만들어 P80이 멈춰도 안정화 조를 늘리면 기한 안에 끝나는 회차가 늘어난다.
            # 반복 수가 적은 거르기 단계의 흔들림을 쫓지 않도록 2회차(2/n) 넘게 오른 후보만 본다.
            def on_gain(c):
                d_on = c["on_time"] - base["on_time"]
                dc = (c["cost_p50"] - c["penalty_p50"]) - (base["cost_p50"] - base["penalty_p50"])
                if not np.isfinite(dc):
                    dc = np.inf if not np.isfinite(c["cost_p50"]) else -np.inf
                return d_on / max(dc, 1e6) if dc > 0 else d_on * 1e3
            up = [(kk, c) for kk, c in cands if c["on_time"] > base["on_time"] + 2.0 / n_screen - 1e-9]
            if not up:
                break
            k, best = max(up, key=lambda c: on_gain(c[1]))
        else:
            break
        cur = {kk: best[kk] for kk in KEYS}
        path.append({"step": step, "changed": LABEL[k], **best})
    allp = pd.DataFrame([v for (key, n), v in seen.items() if n == n_screen])
    allp["front"] = pareto(allp)
    allp["front_co2"] = pareto(allp, "cost_p50", "months_p80", "co2_p50")   # 탄소까지 본 앞면 (정책 모드가 탄소로 고를 후보)
    allp["_late"] = 1 - allp["on_time"]
    allp["front_on"] = pareto(allp, "cost_p50", "months_p80", "_late")      # 기한 안 준공 확률까지 본 앞면 (P80이 같아도 확률이 높은 계획)
    keep = allp["front"] | allp["front_co2"] | allp["front_on"]
    final = pd.DataFrame([ev({k: int(r[k]) for k in KEYS}, n_final) for _, r in allp[keep].iterrows()])
    if progress:
        progress(1.0)
    # 비용순 추천은 원가가 모든 회차에서 정해지는 계획만 (원가 미정 회차가 하나라도 있으면 조건부 후보, 검증 E06)
    determined = final["cost_undetermined"] <= 0
    ok = final[(final["on_time"] >= target) & determined]
    exploratory = False
    if len(ok):          # 목표를 맞추는 계획 중 총비용이 가장 낮은 것
        rec = ok.sort_values("cost_p50").iloc[0].to_dict()
    else:                # 목표를 맞추는 확정 계획이 없으면 가장 빠른 계획을 '탐색용 대안'으로 (목표 달성으로 표시하지 않음)
        rec = final.sort_values(["months_p80", "cost_p50"]).iloc[0].to_dict()
        exploratory = True
    return {"path": pd.DataFrame(path), "all": allp, "front": final.sort_values("cost_p50"), "recommended": rec,
            "target_met": bool(len(ok)), "exploratory": exploratory, "n_evaluated": len(seen),
            "n_cost_undetermined": int((~determined).sum())}
