"""장비 계획 사이의 비용 차액: ⑦ 공정 시뮬레이션 결과에 '계획이 달라서 생기는 비용'만 더한다 (최적화의 비용 쪽).

기본 단가는 총사업비 단가다. 장항 정화단가 235,660원/m³ × 128,263 m³ = 302.26억 원으로 기존 공법 사업비와 같고(SRC-KECO2017),
FRTR RACER 단가에는 동원 거리 입력과 'TOTAL MARKED-UP COSTS'가 있으며(SRC-FRTR-WASHPDF), EPA 지침의 단가에도 동원·해체와 업체
마크업이 들어 있다(SRC-EPA-FSCOST2000). 그래서 반입·반출비, 현장 관리비, 일반관리비를 단가 위에 다시 더하지 않는다
(docs/evidence_audit/cost.md F1·E9). 계획끼리는 다음 차액만 비교한다 (정부 입찰·계약 집행기준 제73조·제76조, SRC-LAW-EXEC73).
  1. 공기 변화 간접비 (제73조①): 2026-12-04부터 넣지 않는다(미산정). 기준 공기로 발주 기한을 쓰면 계약 기한만 바꿔도 같은
     공사의 원가가 바뀌고 음수 원가까지 나와서다. 단가의 기준 공기 근거가 생기면 schedule_delta로 다시 넣는다.
  2. 장비 유휴비 (제73조⑤): 보유장비 = (장비가격 × 시간당 장비손료계수) × (연간표준가동시간 ÷ 365일) × 유휴일수 × 1/2,
     임대장비(세척 플랜트) = 유휴 기간 중 실제로 부담한 임대료(PLANT_IDLE_KRW_DAY, 가정).
     유휴일 = 현장에 있던 기간(처음 일한 날 ~ 마지막 일한 날)의 작업일 중 날씨로는 일할 수 있었는데 진척이 없는 날
     (야적장·대기장·적치장이 참, 흙이 없음, 앞 공정이 늦음). 비·한파로 쉰 날은 손료계수의 연간표준가동시간에 이미 들어 있다고 보고
     빼며(cost.md F3), 주말·공휴일도 세지 않는다(집행기준의 유휴일수를 달력일로 세면 더 커진다, 해석 [미확인]).
  3. 일반관리비 (제76조): 1·2에 계약문서의 일반관리비율(GA_RATE, 6% 가정)을 곱한다. 이윤율은 넣지 않았다.
  4. 지체상금: 계약금액이 주어지면 lib/bid.py 규칙으로.
조 구성: 굴착 1조 = 굴착기 0.7㎥ 1대, 반출 1조 = 상차 굴착기 0.7㎥ 1대 + 덤프 15 t n대(왕복 시간으로 계산),
되메움 1조 = 굴착기 0.6㎥ + 진동롤러 10 t (표준품셈 3-4-7), 안정화 1조 = 굴착기 1.0㎥(혼합 장비 대신, 가정).
계수: data/v2/fleet_params.csv. 운전원 노임(표준품셈 8-1-7②)·살수차·핸드가이드 롤러는 넣지 않았다.
"""
import math

import numpy as np
import pandas as pd

from lib import bid as bidm
from lib import estimate as est

FILE = est.DATA / "fleet_params.csv"
EPS = 1e-6
DAYS_PER_YEAR = 365                      # 제73조⑤ 식의 '365일'
KEYS = {"exc": "E", "haul": "H", "stab": "Bmix", "backfill": "Bfill", "wash": "W"}   # 공정 → 누적 곡선


def load_table() -> pd.DataFrame:
    return pd.read_csv(FILE)


def load_params() -> dict:
    return {r.param_id: float(r.value) for r in load_table().itertuples()}


def idle_rate_owned(price_kkrw: float, loss_e7: float, annual_h: float) -> float:
    """보유장비 유휴일 하루 비용 (원) = (장비가격 × 시간당 장비손료계수) × (연간표준가동시간 ÷ 365일) × 1/2 (제73조⑤ 2호)."""
    return price_kkrw * 1000 * loss_e7 * 1e-7 * annual_h / DAYS_PER_YEAR / 2


def truck_cycle_h(f: dict) -> float:
    return 2 * f["HAUL_KM"] / f["TRUCK_SPEED_KMH"] + f["TRUCK_TURN_MIN"] / 60


def trucks_per_crew(opts: dict, f: dict) -> int:
    """반출 1조(시간당 DISP_RATE_T_HR t)를 맞추는 덤프 대수 = 올림(시간당 t × 왕복 시간 ÷ 적재량)."""
    return max(1, math.ceil(opts["DISP_RATE_T_HR"] * truck_cycle_h(f) / f["TRUCK_PAYLOAD_T"] - EPS))


def crew_idle_day(opts: dict, f: dict) -> dict:
    """조·기마다 유휴일 하루 비용 (원, 일반관리비 전)."""
    exc = lambda price: idle_rate_owned(price, f["EXC_LOSS_E7"], f["EXC_ANNUAL_H"])
    dump = idle_rate_owned(f["DUMP15_PRICE"], f["DUMP_LOSS_E7"], f["DUMP_ANNUAL_H"])
    roller = idle_rate_owned(f["ROLLER10_PRICE"], f["ROLLER_LOSS_E7"], f["ROLLER_ANNUAL_H"])
    return {"exc": exc(f["EXC07_PRICE"]),
            "haul": exc(f["EXC07_PRICE"]) + trucks_per_crew(opts, f) * dump,
            "stab": exc(f["EXC10_PRICE"]),
            "backfill": exc(f["EXC06_PRICE"]) + roller,
            "wash": f["PLANT_IDLE_KRW_DAY"]}


def idle_days(curve: np.ndarray | None, active: np.ndarray, ok: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """누적 곡선(회차 × 날)에서 (현장에 있던 작업일, 그중 일할 수 있었는데 진척이 없는 작업일).
    처음 일한 날 ~ 마지막 일한 날을 현장에 있던 기간으로 본다. ok = (회차, 날) 날씨로 일할 수 있는 날 (없으면 모두 가능)."""
    if curve is None:
        return np.zeros(0), np.zeros(0)
    R, T = curve.shape
    act = active[:T]
    can = act[None, :] if ok is None else act[None, :] & ok[:, :T]
    prog = (np.diff(curve, axis=1, prepend=0.0) > EPS) & can
    present, idle = np.zeros(R), np.zeros(R)
    for r in range(R):
        days = np.flatnonzero(prog[r])
        if not len(days):
            continue
        a, b = days[0], days[-1]
        present[r] = act[a:b + 1].sum()
        idle[r] = can[min(r, len(can) - 1), a:b + 1].sum() - len(days)
    return present, idle


def schedule_delta(months, opts: dict, f: dict) -> np.ndarray:
    """공기 변화 간접비 (원, 일반관리비 전) = (공기 − 기준 공기) × 간접노무 인원 × 월 임금 (제73조①).
    기준 공기 = 발주 준공 기한 (가정). 상한 안에 못 끝난 회차(무한대)는 호출하는 쪽에서 계산한 마지막 날로 바꿔 넣는다."""
    return (np.asarray(months, float) - opts["DEADLINE_MONTHS"]) * f["SITE_STAFF"] * f["SITE_WAGE_KRW_MONTH"]


def time_costs(res: dict, opts: dict, p: dict, f: dict, bid_won: float | None = None) -> dict:
    """회차별 계획 차액 (원). p = 공정 계수(EXC_UNITS, BACKFILL_UNITS 포함), opts = 일반 계수(WASH_UNITS 등)."""
    cur = res["curves"]
    R, T = cur["E"].shape
    active = res["work"].copy()
    active[:res["mob_days"]] = False
    day = crew_idle_day(opts, f)
    units = {"exc": p["EXC_UNITS"], "haul": opts["DISP_UNITS"], "stab": opts.get("STAB_UNITS", 1),
             "backfill": p["BACKFILL_UNITS"], "wash": opts["WASH_UNITS"]}
    weather = {"wash": res.get("wash_ok")}
    idle, present = {}, {}
    for k, c in KEYS.items():
        pr, idl = idle_days(cur.get(c), active, weather.get(k, res.get("dry")))
        present[k] = pr if len(pr) else np.zeros(R)
        idle[k] = idl if len(idl) else np.zeros(R)
    idle_cost = sum(idle[k] * day[k] * units[k] for k in KEYS)
    # 공기 변화 간접비(제73조①)는 넣지 않는다: '기준 공기'로 쓰던 발주 기한은 계약 조건일 뿐, 단가가 어느 공기를 전제로
    # 만들어졌는지 근거가 없다. 기한만 바꿔도 같은 공사의 원가가 바뀌는(기한이 길면 음수 원가까지) 오류가 났다(검증 R05·R06).
    # 근거 있는 기준 공기를 찾기 전까지 이 항목은 '미산정'이다 (0원이라는 뜻이 아님).
    sched = np.zeros(R)
    pen = np.zeros(R)
    if bid_won is not None:
        late_m = np.where(np.isfinite(res["late_days"]), res["late_days"], np.inf) / bidm.DAYS_PER_MONTH
        pen = bidm.penalty(bid_won, late_m, opts["DELAY_RATE_PER_DAY"], opts["DELAY_CAP"])
    ga = 1 + opts["GA_RATE"]
    extra = (idle_cost + sched) * ga
    return {"idle": idle_cost * ga, "sched": sched * ga, "penalty": pen, "extra": extra,
            "total": res["cost"] + extra + pen, "idle_days": idle, "present_days": present,
            "trucks_per_crew": trucks_per_crew(opts, f), "day_cost": day, "sched_status": "미산정 (기준 공기 근거 없음)"}
