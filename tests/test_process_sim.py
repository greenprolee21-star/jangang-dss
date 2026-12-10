"""공정 시뮬레이션(lib/process_sim.py) 테스트: 물질수지·정적 계산과의 일치·방향·날씨를 본다.

작은 합성 격자(20 × 20 칸, 10 m)에 구역을 만들어 빠르게 돌린다. 수치 자체가 아니라 관계를 시험한다.
"""
import numpy as np
import pytest

from lib import efficiency as eff
from lib import estimate as est
from lib import process_sim as ps
from lib.site_conditions import Zone

STD = 25.0
DLAT = 10 / 111320
LATS = 36.0 + np.arange(20) * DLAT
LONS = 126.66 + np.arange(20) * 10 / (111320 * np.cos(np.radians(36.0)))
ORIGIN = (36.0, 126.66)


def _zones(seed=0):
    rng = np.random.default_rng(seed)
    zs = []
    for zid, rows, lo, hi in [("Z1", slice(0, 8), 26, 50), ("Z2", slice(8, 14), 50, 100),
                              ("Z3", slice(14, 20), 100, 300)]:
        m = np.zeros((20, 20), bool)
        m[rows, :] = True
        conc = rng.uniform(lo, hi, m.sum())
        area = m.sum() * (DLAT * 111320) ** 2 / 1e4
        zs.append(Zone(zid, zid, area, area * 1e4 * est.default_depth(), conc, m))   # build_units와 같은 기본 깊이
    return zs


def _setup(**over):
    mp, costs, general = est.load()
    o = {**est.defaults(general), "standard": STD, "MOBILIZATION_MONTHS": 0}
    p = ps.load_params()
    for k, v in over.items():
        (o if k in o else p)[k] = v
    return mp.copy(), costs, general, o, p, ps.load_weather()


def _run(combo, n=40, mp_over=None, basis="JANGHANG", **over):
    mp, costs, general, o, p, w = _setup(**over)
    for k, (lo, hi) in (mp_over or {}).items():
        mp.loc[k, ["low", "high"]] = [lo, hi]
    zs = _zones()
    u = ps.build_units(zs, combo, LATS, LONS, STD, o["DEPTH_M"], o["SOIL_BD"], ORIGIN)
    return ps.simulate(u, o, mp, costs, general, p, w, n_runs=n, basis=basis), zs, o


def test_mass_balance_holds_every_day_and_capacities_are_respected():
    res, *_ = _run({"Z1": "D", "Z2": "D", "Z3": "F"}, STOCKPILE_CAP_M3=800, QUEUE_CAP_M3=300, TREATED_PILE_CAP_M3=600)
    c = res["curves"]
    # 판 흙 = 검증을 마친 흙 + 반출한 흙 + 야적장 + 반출 대기 + 처리토 적치장(검증 대기)
    assert np.abs(c["E"] - (c["back"] + c["H"] + c["stock"] + c["queue"] + c["vpile"])).max() < 1e-6
    assert (c["stock"] <= res["caps"]["stock_t"] + 1e-6).all()
    assert (c["queue"] <= res["caps"]["queue_t"] + 1e-6).all()
    assert (c["vpile"] <= res["caps"]["treated_t"] + 1e-6).all()
    assert (c["vpile"][:, -1] <= 1e-6).all()                            # 끝나면 검증 대기 흙이 없다
    assert np.allclose(c["E"][:, -1], res["totals"]["ton"])            # 끝나면 모두 파냈다
    assert np.allclose(res["totals"]["hauled"] + res["totals"]["backfilled"], res["totals"]["ton"])


WASH_FREE = dict(RAIN_STOP_MM=1e9, DAYS_PER_WEEK=7, HOLIDAYS_ON=0, WASH_BATCH_SD=0, STOCKPILE_CAP_M3=1e9, QUEUE_CAP_M3=1e9,
                 EXC_RATE_T_HR=1e6, TREATED_PILE_CAP_M3=1e9, WASH_VERIFY_DAYS=0, DISP_RATE_T_HR=1e6)


def test_reduces_to_static_rate_model_without_weather_or_limits():
    """비·휴일·용량 제한·배치 흔들림이 없으면 세척 공기 = 물량 ÷ 하루 처리량, 원가 = 정적 공식."""
    res, zs, o = _run({"Z1": "D", "Z2": "D"}, RAIN_STOP_MM=1e9, DAYS_PER_WEEK=7, HOLIDAYS_ON=0, WASH_BATCH_SD=0,
                      STOCKPILE_CAP_M3=1e9, QUEUE_CAP_M3=1e9, EXC_RATE_T_HR=1e6, TREATED_PILE_CAP_M3=1e9,
                      WASH_VERIFY_DAYS=0, DISP_RATE_T_HR=1e6)
    t = res["totals"]["ton_wash"]
    days = np.ceil(t / res["caps"]["wash_day"] - 1e-9)                  # 첫날 파고 다음 날부터 씻는다
    last_wash = np.argmax(res["curves"]["W"] >= t - 1e-6, axis=1)      # 불합격분 반출은 그다음 날
    assert np.array_equal(last_wash, days)
    assert (np.nanmax(res["clean"], axis=1) <= days + 1).all()
    # 장항 정화단가에는 세립분 처분비만 들어 있다고 보고, 기준 초과 조립분은 반출 단가로 더한다 (costing.wash_covers_fines)
    e = np.rint(res["e_site"] / ps.EFF_STEP) * ps.EFF_STEP
    expect = 0.0
    for z in zs[:2]:
        coarse = eff.wash_reject_fraction(z.conc_mgkg, STD, e, res["w_fine"]) - res["w_fine"]
        expect = expect + z.volume_m3 * res["uc"]["WASH"] + coarse * z.volume_m3 * o["SOIL_BD"] * res["uc"]["DISP"]
    assert np.allclose(res["direct"], expect, rtol=1e-6)
    assert np.array_equal(res["cost"], res["direct"])                    # 총사업비 단가라 일반관리비를 다시 곱하지 않는다
    assert res["totals"]["hauled"].min() > 0                             # 불합격토는 그래도 실제로 실어 낸다 (트럭·시간)


def test_frtr_basis_charges_wash_rejects_at_haul_price():
    """FRTR 세척 단가에는 잔류물 처분이 없어 불합격토(세립분 + 기준 초과 조립분)를 반출 단가로 더한다 (정적 공식과 같음)."""
    res, zs, o = _run({"Z1": "D", "Z2": "D", "Z3": "F"}, basis="FRTR", **WASH_FREE)
    e = np.rint(res["e_site"] / ps.EFF_STEP) * ps.EFF_STEP               # 시뮬레이터가 쓰는 0.1 % 눈금
    expect = zs[2].volume_m3 * o["SOIL_BD"] * res["uc"]["DISP"]          # 반출 공법 구역
    for z in zs[:2]:
        fail = eff.wash_reject_fraction(z.conc_mgkg, STD, e, res["w_fine"])     # 세립분 + 기준 초과 조립분
        expect += z.volume_m3 * res["uc"]["WASH"] + fail * z.volume_m3 * o["SOIL_BD"] * res["uc"]["DISP"]
    assert np.allclose(res["direct"], expect, rtol=1e-6)                 # 불합격 비율 표가 float32
    jh, _, _ = _run({"Z1": "D", "Z2": "D", "Z3": "F"}, **WASH_FREE)
    ej = np.rint(jh["e_site"] / ps.EFF_STEP) * ps.EFF_STEP
    expect_jh = zs[2].volume_m3 * o["SOIL_BD"] * jh["uc"]["DISP"]
    for z in zs[:2]:                                                     # 장항: 세립분은 단가에 포함, 기준 초과 조립분만 반출비
        coarse = eff.wash_reject_fraction(z.conc_mgkg, STD, ej, jh["w_fine"]) - jh["w_fine"]
        expect_jh = expect_jh + z.volume_m3 * jh["uc"]["WASH"] + coarse * z.volume_m3 * o["SOIL_BD"] * jh["uc"]["DISP"]
    assert np.allclose(jh["direct"], expect_jh, rtol=1e-6)


def test_more_plants_finish_sooner_and_lower_rain_threshold_finishes_later():
    base, *_ = _run({"Z1": "D", "Z2": "D", "Z3": "D"}, EXC_RATE_T_HR=1e4)
    more, *_ = _run({"Z1": "D", "Z2": "D", "Z3": "D"}, EXC_RATE_T_HR=1e4, WASH_UNITS=3)
    assert np.median(more["finish_day"]) < np.median(base["finish_day"])
    dry, *_ = _run({"Z3": "F"}, RAIN_STOP_MM=10)
    wet, *_ = _run({"Z3": "F"}, RAIN_STOP_MM=1)
    assert np.median(wet["finish_day"]) > np.median(dry["finish_day"])
    assert wet["counts"]["rain"].mean() > dry["counts"]["rain"].mean()


def test_better_washing_sends_less_soil_offsite():
    lo, *_ = _run({"Z2": "D", "Z3": "D"}, mp_over={"WASH_EFF": (30, 30)}, WASH_BATCH_SD=0)
    hi, *_ = _run({"Z2": "D", "Z3": "D"}, mp_over={"WASH_EFF": (70, 70)}, WASH_BATCH_SD=0)
    assert hi["totals"]["hauled"].mean() < lo["totals"]["hauled"].mean()


def test_block_stages_are_in_order_and_planting_falls_in_season():
    res, *_ = _run({"Z1": "D", "Z2": "F"})
    for a, b in (("exc_start", "exc_end"), ("exc_end", "clean"), ("clean", "backfill"), ("backfill", "plant")):
        assert (res[a] <= res[b]).all()
    md = res["dates"].month * 100 + res["dates"].day
    pd_ = md[res["plant"].astype(int).ravel()]
    p = ps.load_params()
    assert (((pd_ >= p["PLANT_SPRING_START"]) & (pd_ <= p["PLANT_SPRING_END"]))
            | ((pd_ >= p["PLANT_FALL_START"]) & (pd_ <= p["PLANT_FALL_END"]))).all()
    curves = ps.area_curves(res)
    assert (np.diff(curves["clean_p50"]) >= -1e-9).all()                 # 정화 완료 면적은 줄지 않는다
    assert curves["planted_p50"].iloc[-1] == curves["clean_p50"].iloc[-1]


def test_rain_stop_days_match_30_year_record():
    """10 mm 이상 강수일은 장항 30년(ERA5) 평균 연 33일 안팎이어야 한다."""
    p, w = ps.load_params(), ps.load_weather()
    rain, _, _ = ps.weather_stops(w, 200, 3653, 3, p, np.random.default_rng(1))
    per_year = rain.mean() * 365.25
    assert 28 < per_year < 38


def test_all_four_methods_become_blocks():
    zs = _zones()
    u = ps.build_units(zs, {"Z1": "D", "Z2": "B", "Z3": "C"}, LATS, LONS, STD, 0.3, 1.54, ORIGIN)
    assert u.skipped == [] and set(u.zone) == {"Z1", "Z2", "Z3"}
    assert abs(u.area_ha.sum() - sum(z.area_ha for z in zs)) < 1e-9
    isc = u.method == "C"
    assert (u.need_kg_ha[isc] > 0).all() and (u.need_kg_ha[~isc] == 0).all()


NO_LIMITS = dict(RAIN_STOP_MM=1e9, DAYS_PER_WEEK=7, HOLIDAYS_ON=0, STAB_BATCH_SD=0, STAB_CURE_DAYS=0,
                 STAB_TEST_DAYS=0)


def test_stabilization_reduces_to_static_rate_model_when_every_block_passes():
    """비·휴일·양생이 없고 모두 합격이면 안정화 공기 = 물량 ÷ 하루 처리량, 원가 = m³ × 안정화 단가."""
    res, zs, o = _run({"Z2": "B"}, STAB_TARGET_RED=-1e9, **NO_LIMITS)
    t = res["totals"]["ton_stab"]
    days = np.ceil(t / res["caps"]["stab_day"] - 1e-9)
    assert np.array_equal(np.nanmax(res["exc_end"], axis=1) + 1, days)
    assert np.array_equal(np.nanmax(res["clean"], axis=1) + 1, days)        # 양생·시험 0일
    assert np.allclose(res["totals"]["stab_mixed"], t)
    assert np.allclose(res["direct"], zs[1].volume_m3 * res["uc"]["STAB"])
    assert not res["failed"].any() and (res["passes"][:, res["units"].method == "B"] == 1).all()
    assert np.allclose(res["curves"]["cost"][:, -1], res["direct"])


def test_failed_stabilization_is_retried_then_flagged():
    res, *_ = _run({"Z2": "B"}, STAB_TARGET_RED=1e9, STAB_MAX_RETRY=2, STAB_FAIL_TO_DISP=0, **NO_LIMITS)
    isb = res["units"].method == "B"
    assert (res["passes"][:, isb] == 3).all() and res["failed"][:, isb].all()
    assert np.allclose(res["totals"]["stab_mixed"], 3 * res["totals"]["ton_stab"])   # 세 번 섞음
    assert np.isnan(res["clean"][:, isb]).all() and np.isnan(res["months"]).all()
    # 일부만 불합격: 재처리한 블록이 생기고, 섞은 양 = 블록 무게 × 섞은 횟수
    mid, *_ = _run({"Z2": "B"}, STAB_TARGET_RED=57, STAB_BATCH_SD=15, mp_over={"STAB_RED": (57, 57)})
    passes = mid["passes"][:, mid["units"].method == "B"]
    assert (passes > 1).any() and (passes == 1).any()
    assert np.allclose(mid["totals"]["stab_mixed"], passes @ mid["units"].ton[mid["units"].method == "B"])


def test_stabilization_runs_beside_excavation_and_responds_to_cure_and_fleet():
    d_only, *_ = _run({"Z1": "D"}, WASH_BATCH_SD=0)
    both, *_ = _run({"Z1": "D", "Z2": "B"}, WASH_BATCH_SD=0)
    isd = both["units"].method == "D"
    assert np.array_equal(both["clean"][:, isd], d_only["clean"], equal_nan=True)   # 장비가 따로 움직인다
    short, *_ = _run({"Z2": "B"}, STAB_TARGET_RED=-1e9, STAB_CURE_DAYS=7)
    long_, *_ = _run({"Z2": "B"}, STAB_TARGET_RED=-1e9, STAB_CURE_DAYS=60)
    assert np.array_equal(short["exc_end"], long_["exc_end"], equal_nan=True)
    assert np.nanmedian(long_["finish_day"]) > np.nanmedian(short["finish_day"])
    more, *_ = _run({"Z2": "B"}, STAB_TARGET_RED=-1e9, STAB_UNITS=3)
    last = lambda r: np.nanmax(r["exc_end"], axis=1)                           # 마지막 블록을 다 섞은 날
    assert np.median(last(more)) < np.median(last(short))


def test_failed_stabilization_switches_to_dig_and_haul_after_main_excavation():
    res, *_ = _run({"Z1": "D", "Z2": "B"}, STAB_TARGET_RED=1e9, STAB_FAIL_TO_DISP=1, WASH_BATCH_SD=0)
    m = res["units"].method
    assert res["switched"][:, m == "B"].all() and not np.isnan(res["clean"]).any()
    assert np.allclose(res["totals"]["switched_ton"], res["totals"]["ton_stab"])
    assert (np.nanmin(res["clean"][:, m == "B"], axis=1) > np.nanmax(res["exc_end"][:, m == "D"], axis=1)).all()
    assert np.isfinite(res["months"]).all()
    # 집행액 = 처음 섞기(재처리는 단가 미정이라 넣지 않고 무게만 센다) + 전환 반출 + 세척
    flag, *_ = _run({"Z1": "D", "Z2": "B"}, STAB_TARGET_RED=1e9, STAB_FAIL_TO_DISP=0, WASH_BATCH_SD=0)
    assert np.allclose(res["spent_cost"] - flag["spent_cost"], res["totals"]["switched_ton"] * res["uc"]["DISP"])
    assert np.allclose(res["curves"]["cost"][:, -1], res["spent_cost"])
    assert (res["status"] == "complete").all() and np.allclose(res["direct"], res["spent_cost"])
    assert (res["remix_ton"] > 0).all() and any("재처리" in x for x in res["unpriced"])
    # 전환하지 않으면 실패 블록이 남아 준공·완공원가가 정해지지 않는다 (검증 R02)
    assert (flag["status"] == "unresolved_failure").all() and np.isnan(flag["months"]).all()
    assert np.isnan(flag["direct"]).all() and (flag["cost_status"] == "undetermined").all()


def test_phyto_years_match_static_rule_with_full_seasons():
    """월동하고(다시 심지 않음) 첫해에 모두 심으면, 블록이 끝나는 해 = 올림(빼낼 양 ÷ 연 제거량)."""
    res, *_ = _run({"Z1": "C"}, PHYTO_REPLANT=0, PHYTO_CREW=1e6, **NO_LIMITS)
    u = res["units"]
    p = ps.load_params()
    off = ps._jan1_days(0, int(p["START_MONTH"]) * 100 + 1)
    yrs = np.ceil(u.need_kg_ha[None, :] / res["r_phyto"][:, None] - 1e-6).astype(int)
    expect = np.vectorize(lambda y: ps._jan1_days(y - 1, p["PHYTO_HARVEST"]) - off)(yrs).astype(float)
    expect[yrs > p["PHYTO_MAX_YEARS"]] = np.nan                                # 상한 초과
    assert np.array_equal(res["clean"], expect, equal_nan=True)
    assert np.isfinite(expect).any() and np.isnan(expect).any()
    assert (res["phyto_start"] == ps._jan1_days(0, p["PHYTO_PLANT_START"]) - off).all()
    # 원가 = 면적 × 면적 단가 (정적 견적과 같음)
    ft2 = u.area_ha.sum() * 1e4 * est.FT2_PER_M2
    assert np.allclose(res["direct"], ft2 * res["uc"]["PHYTO"])


def test_phyto_replanting_with_a_small_crew_is_slower_and_is_counted():
    kw = dict(mp_over={"PHYTO_RM": (5, 5)})
    fast, *_ = _run({"Z1": "C"}, PHYTO_REPLANT=0, PHYTO_CREW=1e6, **kw)
    slow, *_ = _run({"Z1": "C"}, PHYTO_REPLANT=1, PHYTO_CREW=4, **kw)
    assert (np.nanmedian(slow["clean"], axis=1) > np.nanmedian(fast["clean"], axis=1)).all()
    assert (slow["replant_ha"] > 0).all() and (fast["replant_ha"] == 0).all()
    curves = ps.area_curves(slow)
    assert curves["phyto_p50"].max() > 0


def test_vegetation_establishes_after_planting():
    res, *_ = _run({"Z1": "D"})
    p = ps.load_params()
    assert np.allclose(res["established"] - res["plant"], p["VEG_ESTABLISH_MONTHS"] * ps.DAYS_PER_MONTH_CAL,
                       equal_nan=True)


def test_backfill_queue_respects_crew_capacity_and_order():
    """되메움은 정화 완료 다음 날부터, 조 능력(m³/일) 안에서만 진행된다."""
    res, *_ = _run({"Z1": "D", "Z2": "F"}, BACKFILL_UNITS=1, BACKFILL_M3_DAY=50)
    ok = ~np.isnan(res["backfill"])
    assert (res["backfill"][ok] > res["clean"][ok]).all()
    D = res["curves"]["Bfill"]
    assert (np.diff(D, axis=1) <= 50 + 1e-6).all()                      # 하루 처리량 ≤ 능력
    fast, *_ = _run({"Z1": "D", "Z2": "F"}, BACKFILL_UNITS=4, BACKFILL_M3_DAY=290)
    assert np.nanmedian(fast["finish_day"]) < np.nanmedian(res["finish_day"])


def test_schedule_summary_marks_unfinished_runs_as_capped_delay():
    res = {"months": np.array([10.0, 20.0, np.nan]), "late_days": np.array([-5.0, 100.0, np.nan]),
           "cost": np.array([1.0, 2.0, 3.0]), "runs": 3}
    s = ps.schedule_summary(res, 12)
    assert s["unfinished"] == 1 / 3 and s["on_time"] == 1 / 3
    assert np.isinf(s["late_months"][2]) and abs(s["late_months"][1] - 100 / (365 / 12)) < 1e-9
    assert s["months_p50"] == 20.0 and np.isnan(s["months_p90"])     # nearest-rank: 3회 중 2번째 = 20, P90 순위는 미완료


def test_quantile_is_nearest_rank_over_all_runs_with_unfinished_last():
    """공통 분위수 (검증 R04): 전체 N회 표본, 보간 없음, 미완료는 맨 뒤 → 그 순위면 '상한 초과'(inf)."""
    mo = np.array([1, 2, 3, 4, 5, 6, 7, 8, 9, np.nan])
    assert (ps.pq(mo, .5), ps.pq(mo, .8), ps.pq(mo, .9)) == (5.0, 8.0, 9.0) and np.isinf(ps.pq(mo, .95))
    for q in (.5, .8, .9):                                   # 유한한 분위수 t까지 끝난 비율 ≥ q (분모 = 전체 N)
        assert (np.nan_to_num(mo, nan=np.inf) <= ps.pq(mo, q)).mean() >= q
    assert np.isinf(ps.pq([1, 2, 3, np.nan, np.nan], .8)) and np.isinf(ps.pq([np.nan] * 4, .8))
    assert ps.pq([7.0], .9) == 7.0 and ps.pq([2, 2, 2], .5) == 2.0
    for bad in ((), ):
        with pytest.raises(ValueError):
            ps.pq(bad, .5)
    with pytest.raises(ValueError):
        ps.pq([1, 2], 0)


def test_two_shift_wash_plant_doubles_only_washing_capacity():
    """세척 플랜트 2교대: 세척 하루 능력만 2배, 굴착·반출은 그대로. 정적 계산의 세척 공기는 절반."""
    one, zs, o = _run({"Z1": "D", "Z2": "D"}, WASH_SHIFTS=1)
    two, *_ = _run({"Z1": "D", "Z2": "D"}, WASH_SHIFTS=2)
    assert np.allclose(two["caps"]["wash_day"], 2 * one["caps"]["wash_day"])
    assert two["caps"]["exc_day"] == one["caps"]["exc_day"] and two["caps"]["haul_day"] == one["caps"]["haul_day"]
    assert np.median(two["finish_day"]) <= np.median(one["finish_day"])
    mp, costs, general = est.load()
    s1 = est.simulate(zs[:2], {"Z1": "D", "Z2": "D"}, mp, costs, general, {**o, "WASH_SHIFTS": 1}, n=200)
    s2 = est.simulate(zs[:2], {"Z1": "D", "Z2": "D"}, mp, costs, general, {**o, "WASH_SHIFTS": 2}, n=200)
    assert np.allclose(s2["groups"]["D"], s1["groups"]["D"] / 2)


def test_wash_reject_is_fines_plus_coarse_still_above_standard():
    """세척 불합격토 = 세립분·슬러지 질량비 × 투입 + 조립분 중 세척 뒤 기준 초과분 (입도 분획 물질수지)."""
    kw = dict(WASH_BATCH_SD=0, RAIN_STOP_MM=1e9, QUEUE_CAP_M3=1e9, TREATED_PILE_CAP_M3=1e9)
    clean_coarse, *_ = _run({"Z1": "D", "Z2": "D"}, mp_over={"WASH_EFF": (99.9, 99.9)}, **kw)
    t = clean_coarse["totals"]["ton_wash"]
    assert np.allclose(clean_coarse["totals"]["hauled"], clean_coarse["w_fine"] * t)      # 조립분은 모두 합격
    p = ps.load_params()
    mp, *_ = est.load()
    lo, hi = mp.loc["WASH_FINES", ["low", "high"]] / 100
    assert ((clean_coarse["w_fine"] >= lo) & (clean_coarse["w_fine"] <= hi)).all()
    no_fines, *_ = _run({"Z1": "D", "Z2": "D"}, mp_over={"WASH_EFF": (30, 30), "WASH_FINES": (0, 0)}, **kw)
    with_fines, *_ = _run({"Z1": "D", "Z2": "D"}, mp_over={"WASH_EFF": (30, 30), "WASH_FINES": (20, 20)}, **kw)
    # 세립분 20%를 빼면 남은 80%의 조립분만 기준 초과 여부를 본다: 반출 = 0.2 t + 0.8 × (세립분 0일 때 반출)
    assert np.allclose(with_fines["totals"]["hauled"], 0.2 * t + 0.8 * no_fines["totals"]["hauled"], rtol=1e-5)
    for r in (clean_coarse, no_fines, with_fines):                     # 끝나면 판 흙 = 되메움 가능 + 반출
        assert np.allclose(r["totals"]["hauled"] + r["totals"]["backfilled"], r["totals"]["ton"])


def test_verification_wait_delays_backfill_and_treated_pile_can_block_washing():
    kw = dict(WASH_BATCH_SD=0, RAIN_STOP_MM=1e9, DAYS_PER_WEEK=7, HOLIDAYS_ON=0, QUEUE_CAP_M3=1e9)
    now, *_ = _run({"Z1": "D"}, WASH_VERIFY_DAYS=0, TREATED_PILE_CAP_M3=1e9, **kw)
    wait, *_ = _run({"Z1": "D"}, WASH_VERIFY_DAYS=7, TREATED_PILE_CAP_M3=1e9, **kw)
    d = wait["units"].method == "D"
    assert np.array_equal(wait["exc_end"], now["exc_end"], equal_nan=True)      # 세척까지는 같다
    gap = wait["clean"][:, d] - now["clean"][:, d]
    assert (gap >= 0).all() and (gap <= 7 + 1e-9).all()                       # 늦어도 검증 7일까지 (반출이 늦으면 덜)
    assert (wait["clean"][:, d] >= wait["exc_end"][:, d] + 7).all()            # 다 씻은 뒤 7일은 기다린다
    assert np.median(gap) >= 6                                                 # 검증 없으면 불합격분 반출(다음 날)이 끝
    assert (wait["backfill"][:, d] > wait["clean"][:, d]).all()
    assert wait["curves"]["vpile"].max() > 0 and now["curves"]["vpile"].max() < 1e-6
    tiny, *_ = _run({"Z1": "D"}, WASH_VERIFY_DAYS=7, TREATED_PILE_CAP_M3=50, **kw)
    assert (tiny["counts"]["pile_full"] > 0).all()                              # 적치장이 차서 세척이 멈춘 날
    assert np.median(tiny["finish_day"]) > np.median(wait["finish_day"])
    assert (tiny["curves"]["vpile"] <= tiny["caps"]["treated_t"] + 1e-6).all()


def test_haul_has_no_daily_cap_by_default_and_cap_only_applies_when_given():
    p = ps.load_params()
    assert "HAUL_DAY_CAP_T" not in p and p["HAUL_DAY_CAP_SENS_T"] > 0          # 출처 없는 상한은 민감도 전용
    free, _, o = _run({"Z3": "F"}, DISP_UNITS=40)
    assert free["caps"]["haul_day"] == o["DISP_RATE_T_HR"] * o["HOURS_PER_DAY"] * 40
    capped, *_ = _run({"Z3": "F"}, DISP_UNITS=40, HAUL_DAY_CAP_T=500)
    assert capped["caps"]["haul_day"] == 500
    assert (np.diff(capped["curves"]["H"], axis=1) <= 500 + 1e-6).all()
