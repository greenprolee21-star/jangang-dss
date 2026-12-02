"""에너지·탄소(lib/energy.py), 장비 시간 비용(lib/fleet.py), 장비 계획 최적화(lib/optimize.py) 테스트.
작은 합성 격자(tests/test_process_sim.py의 _run)로 관계를 확인한다."""
import numpy as np
import pandas as pd

from lib import energy, fleet
from lib import optimize as opt
from lib import process_sim as ps
from tests.test_process_sim import _run, _setup, _zones, LATS, LONS, ORIGIN, STD


def test_electricity_equals_washed_tonnes_times_unit_and_shifts_change_only_price():
    one, _, o = _run({"Z1": "D", "Z2": "D"}, WASH_SHIFTS=1)
    p = ps.load_params()
    e = energy.load_params()
    a = energy.account(one, {**o, "WASH_SHIFTS": 1}, p)
    assert np.allclose(a["mwh"] * 1000, one["totals"]["ton_wash"] * e["WASH_KWH_T"], rtol=1e-6)
    assert np.allclose(a["co2_elec_t"], a["mwh"] * e["GRID_EF"])
    two, *_ = _run({"Z1": "D", "Z2": "D"}, WASH_SHIFTS=2)
    b = energy.account(two, {**o, "WASH_SHIFTS": 2}, p)
    assert np.allclose(b["mwh"], a["mwh"], rtol=1e-6)                     # 같은 흙을 씻으면 전력량은 같다
    assert b["price_per_kwh"] != a["price_per_kwh"]                       # 운전 시각이 달라 평균 단가가 다르다
    assert np.allclose(a["contract_kw"], b["contract_kw"])                # 시간당 처리량이 같으면 계약전력도 같다


def test_diesel_per_tonne_follows_standard_fuel_rates():
    res, _, o = _run({"Z1": "F"})
    p = ps.load_params()
    e, f = energy.load_params(), fleet.load_params()
    a = energy.account(res, o, p)
    n = fleet.trucks_per_crew(o, f)
    l_exc = e["EXC07_FUEL_L_HR"] / p["EXC_RATE_T_HR"]
    l_haul = (e["EXC07_FUEL_L_HR"] + n * e["DUMP15_FUEL_L_HR"]) / o["DISP_RATE_T_HR"]
    ton = res["totals"]["ton"]
    without_bf = ton * (l_exc + l_haul)
    assert (a["diesel_L"] >= without_bf - 1e-6).all()                    # 굴착·반출 연료 + 되메움 연료
    assert np.allclose(a["co2_diesel_t"], a["diesel_L"] * e["DIESEL_CO2_KG_L"] / 1000)


def test_truck_count_follows_round_trip_time():
    f = {**fleet.load_params(), "HAUL_KM": 30, "TRUCK_SPEED_KMH": 40, "TRUCK_TURN_MIN": 15.5, "TRUCK_PAYLOAD_T": 15}
    assert fleet.trucks_per_crew({"DISP_RATE_T_HR": 50}, f) == int(np.ceil(50 * (1.5 + 15.5 / 60) / 15))
    assert fleet.trucks_per_crew({"DISP_RATE_T_HR": 50}, {**f, "HAUL_KM": 1}) < fleet.trucks_per_crew({"DISP_RATE_T_HR": 50}, f)


def test_idle_days_count_gaps_between_first_and_last_work_day():
    active = np.ones(10, bool)
    curve = np.array([[0, 1, 1, 1, 2, 3, 3, 3, 3, 3]], float)            # 1·4·5일 일함 → 1~5일 현장, 2·3일 대기
    present, idle = fleet.idle_days(curve, active)
    assert present[0] == 5 and idle[0] == 2


def test_idle_days_skip_days_the_weather_stopped_work():
    active = np.ones(10, bool)
    curve = np.array([[0, 1, 1, 1, 2, 3, 3, 3, 3, 3]], float)            # 1~5일 현장, 2·3일 진척 없음
    ok = np.ones((1, 10), bool)
    ok[0, 2] = False                                                     # 2일은 비 → 유휴일이 아니다 (cost.md F3)
    present, idle = fleet.idle_days(curve, active, ok)
    assert present[0] == 5 and idle[0] == 1


def test_time_costs_are_only_plan_differences_per_execution_standard_73():
    """단가가 총사업비 단가라 반입·현장 관리비를 더하지 않는다. 차액 = 기한 대비 공기 차이 간접비(제73조①) + 유휴비(제73조⑤),
    둘에 일반관리비(제76조)."""
    res, _, o = _run({"Z1": "D", "Z2": "D"})
    p, f = ps.load_params(), fleet.load_params()
    a = fleet.time_costs(res, o, p, f)
    assert "mob" not in a and "site" not in a
    months = np.where(np.isfinite(res["months"]), res["months"], res["curves"]["E"].shape[1] / (365.25 / 12))
    want = (months - o["DEADLINE_MONTHS"]) * f["SITE_STAFF"] * f["SITE_WAGE_KRW_MONTH"] * (1 + o["GA_RATE"])
    assert np.allclose(a["sched"], want)
    assert np.allclose(a["extra"], a["sched"] + a["idle"]) and np.allclose(a["total"], res["cost"] + a["extra"])
    later = fleet.time_costs(res, {**o, "DEADLINE_MONTHS": o["DEADLINE_MONTHS"] - 6}, p, f)   # 기한이 짧으면 연장분이 크다
    assert np.allclose(later["sched"] - a["sched"], 6 * f["SITE_STAFF"] * f["SITE_WAGE_KRW_MONTH"] * (1 + o["GA_RATE"]))
    # 보유장비 유휴비 = (장비가격 × 시간당 장비손료계수) × (연간표준가동시간 ÷ 365) × 1/2 (하루)
    day = fleet.crew_idle_day(o, f)
    assert abs(day["exc"] - 115116e3 * 2085e-7 * 1250 / 365 / 2) < 1e-6       # 굴착기 0.7㎥ 약 41,100원
    assert abs(day["exc"] - 41099) < 1 and abs(fleet.idle_rate_owned(88973, 2279, 1250) - 34721) < 1   # 덤프 15 t
    assert day["wash"] == f["PLANT_IDLE_KRW_DAY"]                             # 임대장비 = 실제 임대료
    more = fleet.time_costs(res, {**o, "WASH_UNITS": 2}, p, f)               # 같은 결과를 두 기로 세면 유휴비만 는다
    assert np.allclose(more["sched"], a["sched"]) and (more["idle"] >= a["idle"] - 1e-6).all()


def test_pareto_front_and_neighbors():
    df = pd.DataFrame({"cost_p50": [1, 2, 3, 2.5], "months_p80": [10, 5, 1, 6]})
    assert opt.pareto(df).tolist() == [True, True, True, False]
    plan = {"wash": 1, "shift": 1, "exc": 1, "haul": 1, "backfill": 1, "stab": 1}
    ks = [k for k, _ in opt.neighbors(plan, {"stab": False})]
    assert "stab" not in ks and "shift" in ks and len(ks) == 5


def test_optimizer_moves_toward_shorter_schedule_on_small_site():
    mp, costs, general, o, p, w = _setup()
    zs = _zones()
    u = ps.build_units(zs, {"Z1": "D", "Z2": "D", "Z3": "F"}, LATS, LONS, STD, o["DEPTH_M"], o["SOIL_BD"], ORIGIN)
    start = {"wash": 1, "shift": 1, "exc": 1, "haul": 1, "backfill": 1, "stab": 1}
    out = opt.optimize(start, u, o, p, mp, costs, general, w, bid_won=1e9, n_screen=10, n_final=10, max_steps=3)
    path = out["path"]
    assert (np.diff(path["months_p80"]) < 0).all()                         # 걸음마다 P80이 준다
    assert out["front"]["months_p80"].min() <= path["months_p80"].iloc[0]
