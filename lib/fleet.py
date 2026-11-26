"""장비 계획의 시간 비용: ⑦ 공정 시뮬레이션 결과에 '장비를 늘리면 드는 비용'을 더한다 (최적화의 비용 쪽).

단가(원/m³, 원/t)는 표준품셈처럼 '시간당 비용 ÷ 시간당 처리량'으로 만들어진 값이라, 장비가 일한 시간의 비용은 이미
단가에 들어 있다고 본다. 그래서 여기서는 단가에 없는 것만 더한다 (두 번 세지 않게).
  1. 대기 비용: 장비가 현장에 있는데 일하지 못한 날 (비, 야적장·반출 대기장이 참, 흙이 없음, 앞 공정이 늦음).
     표준품셈 8-1-7②(가동이 현저히 낮으면 관리비를 따로 산정)와 8-1-6(관리비는 하루 8시간까지)에 따라
     대기일에는 관리비(기계가격 × 관리비 계수 × 8시간)만 매긴다. 세척 플랜트는 표준품셈에 맞는 기종이 없어 가정값.
  2. 반입·반출비: 장비 1대(플랜트 1기)마다 한 번.
  3. 현장 관리비: 관리 인원 × 월 노임 × 공사 개월 (예정가격 작성기준 별표2-1 간접노무비 직접계상 방식).
  4. 지체상금: 계약금액이 주어지면 lib/bid.py 규칙으로.
조 구성: 굴착 1조 = 굴착기 0.7㎥ 1대, 반출 1조 = 상차 굴착기 0.7㎥ 1대 + 덤프 15 t n대(왕복 시간으로 계산),
되메움 1조 = 굴착기 0.6㎥ + 진동롤러 10 t (표준품셈 3-4-7), 안정화 1조 = 굴착기 1.0㎥(혼합 장비 대신, 가정).
계수: data/v2/fleet_params.csv. 운전원 노임·살수차·핸드가이드 롤러는 넣지 않았다.
"""
import math

import numpy as np
import pandas as pd

from lib import bid as bidm
from lib import estimate as est

FILE = est.DATA / "fleet_params.csv"
EPS = 1e-6


def load_table() -> pd.DataFrame:
    return pd.read_csv(FILE)


def load_params() -> dict:
    return {r.param_id: float(r.value) for r in load_table().itertuples()}


def mgmt_day(price_kkrw: float, coef_e7: float, hours: float) -> float:
    """대기일 하루 관리비 (원) = 기계가격(천원 → 원) × 관리비 계수 × 시간."""
    return price_kkrw * 1000 * coef_e7 * 1e-7 * hours


def truck_cycle_h(f: dict) -> float:
    return 2 * f["HAUL_KM"] / f["TRUCK_SPEED_KMH"] + f["TRUCK_TURN_MIN"] / 60


def trucks_per_crew(opts: dict, f: dict) -> int:
    """반출 1조(시간당 DISP_RATE_T_HR t)를 맞추는 덤프 대수 = 올림(시간당 t × 왕복 시간 ÷ 적재량)."""
    return max(1, math.ceil(opts["DISP_RATE_T_HR"] * truck_cycle_h(f) / f["TRUCK_PAYLOAD_T"] - EPS))


def crew_idle_day(opts: dict, f: dict) -> dict:
    """조·기마다 대기일 하루 비용 (원)."""
    h = f["IDLE_HOURS_PER_DAY"]
    exc07 = mgmt_day(f["EXC07_PRICE"], f["EXC_MGMT_E7"], h)
    return {"exc": exc07,
            "haul": exc07 + trucks_per_crew(opts, f) * mgmt_day(f["DUMP15_PRICE"], f["DUMP_MGMT_E7"], h),
            "stab": mgmt_day(f["EXC10_PRICE"], f["EXC_MGMT_E7"], h),
            "backfill": mgmt_day(f["EXC06_PRICE"], f["EXC_MGMT_E7"], h) + mgmt_day(f["ROLLER10_PRICE"], f["ROLLER_MGMT_E7"], h),
            "wash": f["PLANT_IDLE_KRW_DAY"]}


def idle_days(curve: np.ndarray | None, active: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """누적 곡선(회차 × 날)에서 (현장에 있던 작업일, 그중 일 못 한 작업일). 처음 일한 날 ~ 마지막 일한 날을 현장에 있던 기간으로 본다."""
    if curve is None:
        return np.zeros(0), np.zeros(0)
    R, T = curve.shape
    act = active[:T]
    prog = (np.diff(curve, axis=1, prepend=0.0) > EPS) & act[None, :]
    present, idle = np.zeros(R), np.zeros(R)
    for r in range(R):
        days = np.flatnonzero(prog[r])
        if not len(days):
            continue
        a, b = days[0], days[-1]
        present[r] = act[a:b + 1].sum()
        idle[r] = present[r] - len(days)
    return present, idle


def time_costs(res: dict, opts: dict, p: dict, f: dict, bid_won: float | None = None) -> dict:
    """회차별 시간 비용 (원). p = 공정 계수(EXC_UNITS, BACKFILL_UNITS 포함), opts = 일반 계수(WASH_UNITS 등)."""
    cur = res["curves"]
    R, T = cur["E"].shape
    active = res["work"].copy()
    active[:res["mob_days"]] = False
    day = crew_idle_day(opts, f)
    units = {"exc": p["EXC_UNITS"], "haul": opts["DISP_UNITS"], "stab": opts.get("STAB_UNITS", 1),
             "backfill": p["BACKFILL_UNITS"], "wash": opts["WASH_UNITS"]}
    keys = {"exc": "E", "haul": "H", "stab": "Bmix", "backfill": "Bfill", "wash": "W"}
    idle, present = {}, {}
    for k, c in keys.items():
        pr, idl = idle_days(cur.get(c), active)
        present[k] = pr if len(pr) else np.zeros(R)
        idle[k] = idl if len(idl) else np.zeros(R)
    idle_cost = sum(idle[k] * day[k] * units[k] for k in keys)
    used = {k: bool((present[k] > 0).any()) for k in keys}
    n_trucks = trucks_per_crew(opts, f)
    machines = (units["exc"] * used["exc"] + units["haul"] * (1 + n_trucks) * used["haul"]
                + units["stab"] * used["stab"] + 2 * units["backfill"] * used["backfill"])
    mob = machines * f["MOB_MACHINE_KRW"] + units["wash"] * used["wash"] * f["PLANT_MOB_KRW"]
    months = np.where(np.isfinite(res["months"]), res["months"], T / (365.25 / 12))
    site = f["SITE_STAFF"] * f["SITE_WAGE_KRW_MONTH"] * months
    pen = np.zeros(R)
    if bid_won is not None:
        late_m = np.where(np.isfinite(res["late_days"]), res["late_days"], np.inf) / bidm.DAYS_PER_MONTH
        pen = bidm.penalty(bid_won, late_m, opts["DELAY_RATE_PER_DAY"], opts["DELAY_CAP"])
    ga = 1 + opts["GA_RATE"]
    extra = (idle_cost + mob + site) * ga
    return {"idle": idle_cost * ga, "mob": np.full(R, mob * ga), "site": site * ga, "penalty": pen,
            "extra": extra, "total": res["cost"] + extra + pen, "idle_days": idle, "present_days": present,
            "trucks_per_crew": n_trucks, "day_cost": day}
