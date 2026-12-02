"""조건·목적함수 최적화(lib/decision.py) 테스트: 수치 자체가 아니라 규칙이 지켜지는지 본다."""
import numpy as np

from lib import decision as dc
from lib import estimate as est
from tests.test_v2_models import _setup


def _all(max_units=10, fastest=False, methods=("D", "F", "C", "B")):
    zones, mp, costs, general, o = _setup()
    return dc.evaluate_all(zones, mp, costs, general, o, methods=methods, n=200, max_units=max_units, fastest=fastest), o


def test_exhaustive_search_covers_every_assignment_and_respects_allowed_methods():
    df, _ = _all(methods=("D", "F"))
    assert len(df) == 2 ** 3
    assert set(df[["Z1", "Z2", "Z3"]].to_numpy().ravel()) <= {"D", "F"}


def test_sized_equipment_meets_deadline_more_often_than_one_unit():
    zones, mp, costs, general, o = _setup()
    combo = {"Z1": "D", "Z2": "D", "Z3": "F"}
    one = dc.metrics(zones, combo, mp, costs, general, o, n=200)
    sized = dc.metrics(zones, combo, mp, costs, general, o, n=200, max_units=30)
    assert sized["WASH_UNITS"] >= 1 and sized["on_time"] >= one["on_time"]
    assert sized["on_time"] >= 0.8 - 1e-9          # 기한을 P80으로 맞추게 장비 수를 정했으므로


def test_fastest_sizing_is_never_slower():
    a, _ = _all()
    b, _ = _all(fastest=True)
    assert (b["months_p90"] <= a["months_p90"] + 1e-6).all()


def test_shares_are_fractions_and_disposal_only_is_fully_offsite():
    df, _ = _all()
    assert df["offsite_share"].between(0, 1).all() and df["eco_share"].between(0, 1).all()
    f = df[(df[["Z1", "Z2", "Z3"]] == "F").all(axis=1)].iloc[0]
    c = df[(df[["Z1", "Z2", "Z3"]] == "C").all(axis=1)].iloc[0]
    assert np.isclose(f["offsite_share"], 1) and np.isclose(c["eco_share"], 1) and c["offsite_share"] == 0


def test_rank_puts_feasible_first_and_orders_by_objective():
    df, _ = _all()
    cond = dc.Conditions(min_success=0.5)
    r = dc.rank(df, "cost", cond)
    feas = r[r["feasible"]]
    assert r["feasible"].iloc[: len(feas)].all()
    assert (np.diff(feas["cost_p50"].to_numpy()) >= -1e-6).all()
    assert (feas["success"] >= 0.5).all()


def test_policy_score_prefers_ecological_when_only_eco_is_weighted():
    df, _ = _all()
    cond = dc.Conditions(weights={"onsite": 0, "eco": 1, "success": 0})
    top = dc.rank(df, "policy", cond).iloc[0]
    assert np.isclose(top["eco_share"], df["eco_share"].max())


def test_blocking_counts_match_feasibility():
    df, _ = _all()
    cond = dc.Conditions(min_success=0.9, max_offsite=0.1, budget_eok=1)
    b = dc.blocking(df, cond).set_index("조건")
    assert b.loc["예산", "떨어뜨린 배정 수"] == len(df)        # 1억 원으로 되는 배정은 없다
    assert not dc.feasibility(df, cond)["feasible"].any()


def test_unit_cost_is_cost_over_expected_achieved_volume():
    df, _ = _all()
    ok = df[df["success"] > 0].iloc[0]
    assert np.isclose(ok["unit_cost"], ok["cost_p50"] / (ok["volume_m3"] * ok["success"]))
    assert np.isinf(df[df["success"] == 0]["unit_cost"]).all()


def test_static_cost_ignores_equipment_count():
    """정적 원가에는 장비 시간 비용이 없다 (그 비용은 2단계 공정 시뮬레이션에서 비교한다고 화면에 적는다)."""
    zones, mp, costs, general, o = _setup()
    combo = {"Z1": "D", "Z2": "F", "Z3": "F"}
    a = est.simulate(zones, combo, mp, costs, general, {**o, "WASH_UNITS": 1}, n=200)
    b = est.simulate(zones, combo, mp, costs, general, {**o, "WASH_UNITS": 9}, n=200)
    assert np.allclose(a["cost"], b["cost"])


def test_support_units_grow_with_volume_and_shrink_with_longer_deadline():
    from lib import process_sim as ps
    df, o = _all()
    p = ps.load_params()
    r = df[(df[["Z1", "Z2", "Z3"]] == "D").all(axis=1)].iloc[0]
    short = dc.support_units(r, {**o, "DEADLINE_MONTHS": 12}, p, max_units=60)
    long_ = dc.support_units(r, {**o, "DEADLINE_MONTHS": 120}, p, max_units=60)
    assert short["EXC_UNITS"] >= long_["EXC_UNITS"] >= 1 and short["BACKFILL_UNITS"] >= long_["BACKFILL_UNITS"] >= 1
    assert r["refill_m3"] <= r["dig_m3"]                 # 되메우는 흙은 판 흙보다 많을 수 없다


def test_wash_plants_capped_at_case_max_and_crews_follow_finish_time():
    """세척 플랜트는 문헌 사례 최대(5기)를 넘지 않는다. 굴착·되메움 조 수(support_crews, 날씨·보정 반영)는
    끝나는 시점이 늦을수록 줄고, 비 오는 날을 빼지 않던 support_units보다 적지 않다."""
    from dataclasses import replace
    from lib import process_sim as ps, sizing
    zones, mp, costs, general, o = _setup()
    big = [replace(z, volume_m3=z.volume_m3 * 3000) for z in zones]
    combo = {"Z1": "D", "Z2": "D", "Z3": "D"}
    m = dc.metrics(big, combo, mp, costs, general, o, n=200, max_units=30, fastest=True)
    assert m["WASH_UNITS"] == sizing.plant_max(mp) == 5
    p = ps.load_params()
    soon = dc.support_crews(big, combo, mp, o, p, o["DEADLINE_MONTHS"])
    late = dc.support_crews(big, combo, mp, o, p, o["DEADLINE_MONTHS"] * 3)
    assert soon["BACKFILL_UNITS"] >= late["BACKFILL_UNITS"] >= 1 and soon["EXC_UNITS"] >= late["EXC_UNITS"] >= 1
    old = dc.support_units(m, o, p, max_units=30)
    assert soon["EXC_UNITS"] >= old["EXC_UNITS"] and soon["BACKFILL_UNITS"] >= old["BACKFILL_UNITS"]
