"""계산 오류 수정 회귀 테스트 (docs/CALCULATION_FIX_PLAN_FOR_CLAUDE_2026-12-04.md의 R01·R03·R05·R07·R08 등).

기대값은 시뮬레이터를 다시 부르지 않고 손계산 식(물량 × 단가, 물량 ÷ 하루 능력, 처리량 × 연료 원단위)으로 만든다.
합성 격자(tests/test_process_sim)의 비현실적인 입력은 오류를 떼어 보려는 것이며 장항 설정이 아니다.
"""
import numpy as np

from lib import efficiency as eff
from lib import energy, fleet
from lib import process_plan as pp
from lib import process_sim as ps
from tests.test_process_sim import LATS, LONS, ORIGIN, STD, _run, _setup, _zones

FREE = dict(RAIN_STOP_MM=1e9, DAYS_PER_WEEK=7, HOLIDAYS_ON=0, STOCKPILE_CAP_M3=1e9, QUEUE_CAP_M3=1e9,
            TREATED_PILE_CAP_M3=1e9, WASH_BATCH_SD=0)


def test_r01_backfill_after_excavation_ends_is_recorded_until_done():
    """굴착 계통이 먼저 끝나도 되메움 곡선이 끝까지 남는다: 완료 회차의 최종 되메움 = 식물정화 밖 블록 체적."""
    res, zs, o = _run({"Z1": "D", "Z2": "D", "Z3": "F"}, n=3)
    u = res["units"]
    target = (u.ton[u.method != "C"] / o["SOIL_BD"]).sum()
    done = res["complete"]
    assert done.all()
    assert np.allclose(res["curves"]["Bfill"][done, -1], target, rtol=1e-9, atol=1e-6)
    assert res["curves"]["E"].shape[1] >= np.nanmax(res["finish_day"]) + 1
    for k in ("E", "W", "H", "Bfill", "cost"):                       # 누적 곡선은 줄지 않는다
        assert (np.diff(res["curves"][k], axis=1) >= -1e-6).all()


def test_r03_first_planting_cost_lands_on_the_planting_day():
    """순수 식물정화: 첫 식재일에 비용이 오르고, 곡선 마지막 값 = 집행액 = 면적 × 면적 단가 (테스트용 큰 제거량)."""
    res, zs, o = _run({"Z1": "C"}, n=3, mp_over={"PHYTO_RM": (1000, 1000)})
    from lib import estimate as est
    first = np.nanmin(res["phyto_start"], axis=1).astype(int)
    c = res["curves"]["cost"]
    assert (c[np.arange(3), first] > 0).all() and (c[np.arange(3), first - 1] == 0).all()
    want = res["units"].area_ha.sum() * 1e4 * est.FT2_PER_M2 * res["uc"]["PHYTO"]
    assert np.allclose(c[:, -1], want) and np.allclose(res["spent_cost"], want)
    assert any("식물정화" in x for x in res["unpriced"])           # 해마다 다시 심는 비용은 미산정으로 표시


def test_r07_short_horizon_spend_is_not_the_completion_cost():
    """계산 상한이 짧아 못 끝낸 세척: 집행액은 일부, 완공원가(장항 정화단가) = 전체 세척 물량 × 단가 (손계산)."""
    res, zs, o = _run({"Z1": "D"}, n=4, MAX_YEARS=0.05, **FREE)
    assert (res["status"] == "horizon_exceeded").all() and np.isnan(res["months"]).all()
    # 장항 단가: 세립분은 단가에 포함, 기준 초과 조립분은 반출 단가 (아직 안 씻은 흙은 그 회차 세척률의 기댓값으로)
    e = np.rint(res["e_site"] / ps.EFF_STEP) * ps.EFF_STEP
    coarse = eff.wash_reject_fraction(zs[0].conc_mgkg, STD, e, res["w_fine"]) - res["w_fine"]
    want = zs[0].volume_m3 * res["uc"]["WASH"] + coarse * zs[0].volume_m3 * o["SOIL_BD"] * res["uc"]["DISP"]
    assert np.allclose(res["direct"], want, rtol=1e-6)
    assert (res["spent_cost"] < want).all() and np.allclose(res["curves"]["cost"][:, -1], res["spent_cost"])
    assert (res["cost_status"] == "estimated_remaining").all()


def test_r08_daily_excavation_is_not_capped_by_an_implementation_step_limit():
    """제약이 없는 날 굴착량 = min(하루 능력, 남은 물량), 블록이 12개를 넘어도 (예전에는 하루 12블록에서 끊김)."""
    mp, costs, general, o, p, w = _setup(EXC_UNITS=30, MOBILIZATION_MONTHS=0, **FREE)
    u = ps.build_units(_zones(), {"Z1": "F", "Z2": "F", "Z3": "F"}, LATS, LONS, STD, o["DEPTH_M"], o["SOIL_BD"],
                       ORIGIN, block_cells=4)
    assert u.n > 12
    res = ps.simulate(u, {**o, "DISP_RATE_T_HR": 1e6}, mp, costs, general, p, w, n_runs=2)
    day1 = np.diff(res["curves"]["E"], axis=1, prepend=0.0)[:, 0]
    assert np.allclose(day1, min(res["caps"]["exc_day"], res["totals"]["ton"]))
    # 블록을 더 잘게 나눠도 같은 총량을 같은 날 끝낸다 (블록별 검증·계절 효과가 없는 반출 공정)
    u2 = ps.build_units(_zones(), {"Z1": "F", "Z2": "F", "Z3": "F"}, LATS, LONS, STD, o["DEPTH_M"], o["SOIL_BD"],
                        ORIGIN, block_cells=2)
    r2 = ps.simulate(u2, {**o, "DISP_RATE_T_HR": 1e6}, mp, costs, general, p, w, n_runs=2)
    e1 = np.argmax(res["curves"]["E"] >= res["totals"]["ton"] - 1e-6, axis=1)
    e2 = np.argmax(r2["curves"]["E"] >= r2["totals"]["ton"] - 1e-6, axis=1)
    assert np.array_equal(e1, e2)


def test_backfill_start_is_first_backfill_day_and_utilization_window_matches():
    """되메움 시작 = 되메움 곡선이 처음 오른 날 (예전: 첫 블록 완료일). 가동률 분자·분모가 같은 구간."""
    res, zs, o = _run({"Z1": "D", "Z2": "F"}, n=3, **FREE)
    s, e = pp.stage_times(res)["backfill"]
    bf = res["curves"]["Bfill"]
    first = np.argmax(bf > 1e-6, axis=1)
    assert np.array_equal(s, first) and (s <= np.nanmin(res["backfill"], axis=1)).all()
    k = pp.stage_kpis(res, o["SOIL_BD"]).set_index("key").loc["backfill"]
    assert 0 < k["가동률"] <= 1 + 1e-9


def test_energy_daily_records_sum_to_totals_including_switched_haul():
    """회차별 전체 경유 = 공정별 총처리량 × 연료 원단위 (전환 반출 포함, 손계산)."""
    res, zs, o = _run({"Z1": "D", "Z2": "B"}, n=3, STAB_TARGET_RED=1e9, STAB_FAIL_TO_DISP=1, **FREE)
    p = ps.load_params()
    e, f = energy.load_params(), fleet.load_params()
    a = energy.account(res, o, p, e, f)
    assert (res["totals"]["switched_ton"] > 0).all()
    assert np.allclose(res["curves"]["SW"][:, -1], res["totals"]["switched_ton"])
    cur, T = res["curves"], res["curves"]["E"].shape[1]
    d = lambda k: np.clip(np.diff(cur[k][:, :T], axis=1, prepend=0.0), 0, None)
    n_tr = fleet.trucks_per_crew(o, f)
    l_exc = e["EXC07_FUEL_L_HR"] / p["EXC_RATE_T_HR"]
    l_haul = (e["EXC07_FUEL_L_HR"] + n_tr * e["DUMP15_FUEL_L_HR"]) / o["DISP_RATE_T_HR"]
    l_bf = (e["EXC06_FUEL_L_HR"] + e["ROLLER10_FUEL_L_HR"] + e["ROLLER07_FUEL_L_HR"] + 0.5 * e["WATER_FUEL_L_HR"]) \
        * o["HOURS_PER_DAY"] / p["BACKFILL_M3_DAY"]
    want = (cur["E"][:, -1] * l_exc + cur["H"][:, -1] * l_haul + cur["Bfill"][:, -1] * l_bf
            + (d("Bmix") * (e["EXC10_FUEL_L_HR"] / res["stab_rate"][:, None])).sum(axis=1)
            + cur["SW"][:, -1] * (l_exc + l_haul))
    assert np.allclose(a["diesel_L"], want, rtol=1e-9)


def test_r05_small_completed_site_has_no_negative_cost():
    """작은 완공 사례: 기한이 길어도 원가가 음수가 되지 않는다 (예전: 기한 대비 단축 간접비를 빼서 음수)."""
    res, zs, o = _run({"Z1": "D"}, n=2, **FREE)
    p, f = ps.load_params(), fleet.load_params()
    for dl in (36, 120):
        tc = fleet.time_costs(res, {**o, "DEADLINE_MONTHS": dl}, p, f)
        assert (tc["total"] > 0).all()
    assert np.allclose(res["direct"], zs[0].volume_m3 * res["uc"]["WASH"])


def test_optimizer_moves_from_unfinished_to_finishing_plan_and_keeps_low_carbon_candidates():
    """탐색: 상한 초과(inf) → 끝나는 계획이면 옮긴다 (예전: inf − inf = NaN으로 멈춤). 정책 반례: B는 비용·기간에서 지지만
    탄소가 낮아 탄소를 본 앞면에 남는다. 원가 미정 계획은 비용순 추천에서 빠진다."""
    import pandas as pd
    from lib import decision as dc
    from lib import optimize as om
    inf = np.inf
    assert om.improves({"months_p80": inf, "unfinished": 1.0}, {"months_p80": 30.0, "unfinished": 0.0})
    assert om.improves({"months_p80": inf, "unfinished": 0.6}, {"months_p80": inf, "unfinished": 0.3})
    assert not om.improves({"months_p80": 30.0, "unfinished": 0}, {"months_p80": 29.8, "unfinished": 0})
    df = pd.DataFrame({"cost_p50": [100.0, 110.0], "months_p80": [10.0, 11.0], "co2_p50": [100.0, 10.0]})
    assert list(om.pareto(df)) == [True, False] and list(om.pareto(df, "cost_p50", "months_p80", "co2_p50")) == [True, True]
    front = pd.DataFrame({"cost_p50": [inf, 120.0], "months_p80": [20.0, 30.0], "on_time": [0.9, 0.9],
                          "co2_p50": [1.0, 5.0]})
    plan, met = dc.pick_plan(front, "cost", 0.8)
    assert plan["cost_p50"] == 120.0 and met


def test_e01_partial_backfill_inside_horizon_is_kept_when_no_block_finishes():
    """E01: 되메움 1 m³/일, 상한 0.1년(36일) → 어느 블록도 못 끝나도 2~35일 되메움 34 m³가 남는다 (손계산)."""
    from tests.test_process_sim import WASH_FREE
    r, _, _ = _run({"Z1": "F"}, n=1, MAX_YEARS=.1, BACKFILL_M3_DAY=1, BACKFILL_UNITS=1, **WASH_FREE)
    assert r["status"][0] == "horizon_exceeded"
    assert r["curves"]["Bfill"].shape[1] == 36 and np.isclose(r["curves"]["Bfill"][0, -1], 34.0)


def test_e02_switched_haul_is_spread_over_days_within_capacity():
    """E02: 순수 안정화 강제 실패 → 반출 전환. 날마다 판 무게 ≤ 하루 능력(80 t), 합계 = 블록 무게, 실패 확정 전 0."""
    r, _, _ = _run({"Z1": "B"}, n=1, STAB_TARGET_RED=1e9, STAB_FAIL_TO_DISP=1, EXC_RATE_T_HR=10, DISP_RATE_T_HR=10,
                   EXC_UNITS=1, DISP_UNITS=1, HOURS_PER_DAY=8, RAIN_STOP_MM=1e9, DAYS_PER_WEEK=7, HOLIDAYS_ON=0)
    daily = np.diff(r["curves"]["SW"], axis=1, prepend=0.0)
    assert daily.max() <= min(r["caps"]["exc_day"], r["caps"]["haul_day"]) + 1e-6
    assert np.isclose(r["curves"]["SW"][0, -1], r["units"].ton.sum())
    assert (daily[0, :1] == 0).all()                                    # 첫날은 아직 실패가 확정되지 않았다


def test_e03_reuse_excludes_fines_like_the_process_simulation():
    """E03: 100 t, 40 mg/kg, 조립분 제거율 50% → 조립분 20 mg/kg 합격, 세립분 15% → 다시 쓰는 흙 85 t (손계산)."""
    from lib import efficiency as eff
    rej = eff.wash_reject_fraction(np.array([40.0]), 25.0, np.array([50.0]), 0.15)
    assert np.isclose(100 * (1 - rej[0]), 85.0)
    for w, c, want in ((0.0, 40.0, 100.0), (1.0, 40.0, 0.0), (0.0, 1000.0, 0.0)):   # 경계: 세립분 0/100%, 조립분 전부 불합격
        assert np.isclose(100 * (1 - eff.wash_reject_fraction(np.array([c]), 25.0, np.array([50.0]), w)[0]), want)


def test_e04_undetermined_runs_give_a_loss_range_not_zero():
    """E04: 입찰가 100, 원가 [50, 미정] → 손실 확률 0~50%, 기대 이익 미정, 목표 10%는 정할 수 없음."""
    from lib import bid
    r = bid.loss_range(100, np.array([50.0, np.nan]), np.array([0.0, np.inf]), .001, .3)
    assert (r["lo"], r["hi"]) == (0.0, 0.5) and np.isnan(r["profit_mean"]) and r["profit_mean_known"] == 50.0
    assert np.isnan(bid.bid_for_loss(.1, np.array([50.0, np.nan]), np.array([0.0, np.inf]), .001, .3))
    assert np.isnan(bid.bid_for_loss(.1, np.array([np.nan, np.nan]), np.array([0.0, 0.0]), .001, .3))
    b = bid.bid_for_loss(.1, np.array([50.0, 60.0]), np.array([0.0, 0.0]), .001, .3)
    assert bid.loss_range(b, np.array([50.0, 60.0]), np.array([0.0, 0.0]), .001, .3)["hi"] <= .1
