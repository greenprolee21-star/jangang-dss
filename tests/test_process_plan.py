"""공정 계획 분석(lib/process_plan.py)과 새 굴착 순서(lib/process_sim.build_units) 테스트.

test_process_sim.py와 같은 작은 합성 격자(20 × 20 칸, 10 m)로 관계를 시험한다.
"""
import numpy as np
import pytest

from lib import process_plan as pp
from lib import process_sim as ps
from tests.test_process_sim import LATS, LONS, ORIGIN, STD, _run, _setup, _zones


@pytest.fixture(scope="module")
def mixed():
    res, zs, o = _run({"Z1": "D", "Z2": "D", "Z3": "F"}, n=30, STOCKPILE_CAP_M3=800, QUEUE_CAP_M3=300)
    return res, o


def test_gantt_follows_flow_and_backfill_end_is_completion(mixed):
    res, _ = mixed
    t = pp.stage_times(res)
    for k in ("exc", "wash", "haul", "backfill"):
        s, e = t[k]
        assert (s <= e).all()
    assert (t["exc"][0] >= res["mob_days"] - 1).all()                 # 착수·준비 뒤에 굴착
    assert np.allclose(t["backfill"][1], res["finish_day"])            # 되메움이 끝난 날 = 준공
    assert (t["wash"][1] <= t["backfill"][1]).all()
    g = pp.gantt(res)
    assert list(g["key"])[0] == "prep" and (g["end_p10"] <= g["end_p50"] + 1e-9).all()


def test_criticality_shares_sum_to_one_and_tail_nonnegative(mixed):
    c = pp.criticality(mixed[0])
    assert abs(sum(c["share"].values()) + c["tie"] + c["unfinished"] - 1) < 1e-9
    assert c["tail_days"] >= 0


def test_utilization_is_a_fraction_and_bottleneck_is_most_utilized(mixed):
    res, o = mixed
    k = pp.stage_kpis(res, o["SOIL_BD"])
    u = k["가동률"].dropna()
    assert ((u > 0) & (u <= 1 + 1e-9)).all()
    bn = pp.bottleneck(k)
    assert k.set_index("key").loc[bn, "가동률"] == u[k["key"].isin(["exc", "wash", "haul", "stab", "backfill"])].max()


def test_mass_flow_balances(mixed):
    mf = pp.mass_flow(mixed[0])
    assert mf["coarse_ok"] + mf["fines"] + mf["coarse_fail"] == pytest.approx(mf["wash_in"], rel=1e-6)
    assert mf["backfilled"] == pytest.approx(mf["coarse_ok"], rel=1e-6)           # 같은 회차라 정확히 맞는다
    assert mf["hauled"] == pytest.approx(mf["fines"] + mf["coarse_fail"] + mf["disp_direct"], rel=1e-6)


def test_control_lines_are_ordered_and_cumulative(mixed):
    res, o = mixed
    cl = pp.control_lines(res, "wash", o["SOIL_BD"])
    assert (np.diff(cl["p50"]) >= -1e-6).all()
    assert ((cl["p10"] <= cl["p50"] + 1e-6) & (cl["p50"] <= cl["p90"] + 1e-6)).all()
    assert cl["pct_p50"].iloc[-1] == pytest.approx(1.0)
    assert pp.control_lines(res, "verify", o["SOIL_BD"]) is None


def _units(order, **kw):
    mp, costs, general, o, p, w = _setup()
    return ps.build_units(_zones(), {"Z1": "D", "Z2": "D", "Z3": "F"}, LATS, LONS, STD, o["DEPTH_M"], o["SOIL_BD"],
                          ORIGIN, order, block_cells=2, **kw)


def test_new_orders_need_their_inputs_and_keep_the_same_blocks():
    with pytest.raises(ValueError):
        _units("upwind")
    with pytest.raises(ValueError):
        _units("upslope")
    elev = np.add.outer(np.arange(20.0)[::-1], np.zeros(20))          # 행 0이 가장 높은 경사
    base = sorted(pp.block_key(_units("zone_asc")))
    for k in ps.ORDERS:
        u = _units(k, elev=elev, wind_to=(0.0, 1.0))
        assert sorted(pp.block_key(u)) == base
    hi = _units("conc_desc")
    assert (np.diff(hi.conc_mean) <= 1e-9).all()
    up = _units("upslope", elev=elev)
    z = [elev[c[:, 0], c[:, 1]].mean() for c in up.cells]
    assert (np.diff(z) <= 1e-9).all()


def test_upwind_sweep_moves_between_neighbouring_blocks():
    """바람이 북쪽으로 불면 남쪽 띠부터 지그재그로 훑어, 옆 블록으로만 옮긴다(띠가 바뀔 때도 끝에서 이어짐)."""
    u = _units("upwind", wind_to=(0.0, 1.0))
    xy = pp.block_xy(u, ORIGIN)
    step = np.hypot(*np.diff(xy, axis=0).T)
    assert step.max() < 20 * 1.5                                        # 블록 한 변(20 m)의 1.5배 안쪽
    assert (np.diff(xy[:, 1]) >= -1e-6).all()                           # 북쪽(바람 아래)으로만 나아간다


def test_water_exposure_is_lower_when_digging_from_the_top():
    elev = np.add.outer(np.arange(20.0)[::-1], np.zeros(20))          # 행 0이 가장 높다 → 물은 행 번호가 큰 쪽으로
    mp, costs, general, o, p, w = _setup()
    out = {}
    for k in ("upslope", "zone_desc"):
        u = ps.build_units(_zones(), {"Z1": "F", "Z2": "F", "Z3": "F"}, LATS, LONS, STD, o["DEPTH_M"], o["SOIL_BD"],
                           ORIGIN, k, block_cells=2, elev=elev)
        res = ps.simulate(u, o, mp, costs, general, p, w, n_runs=10)
        down = pp.downstream_pairs(u, elev, 10)
        wind = pp.wind_pairs(u, ORIGIN, np.ones(36))
        out[k] = pp.order_metrics(res, ORIGIN, down, wind, STD)
    assert out["upslope"]["water"] < out["zone_desc"]["water"]


def test_wind_axis_is_a_unit_vector():
    ex, ny = pp.wind_axis()
    assert np.hypot(ex, ny) == pytest.approx(1.0)
    assert 0 <= pp.wind_to_deg() < 360
