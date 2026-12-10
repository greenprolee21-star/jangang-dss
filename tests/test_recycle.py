"""재순환 모형 테스트: 물질수지와 공법별 경로 규칙."""
import numpy as np

from lib import recycle as rc
from tests.test_v2_models import _setup


def _run(combo):
    zones, mp, costs, general, o = _setup()
    return rc.simulate(zones, combo, mp, o, 1400.0, 3.0, n=300)


def test_mass_balance_holds_for_every_metal():
    r = _run({"Z1": "D", "Z2": "F", "Z3": "B"})
    for m, f in r["flow"].items():
        out = f["D_rec"] + f["D_loss"] + f["D_soil"] + f["F_out"] + f["B_fixed"] + f["C_rec"] + (f["C_plant"] - f["C_rec"]) + f["C_left"]
        assert np.allclose(out, f["in_ground"]), m


def test_disposal_and_stabilization_recover_nothing():
    for m_code in ("F", "B"):
        r = _run({"Z1": m_code, "Z2": m_code, "Z3": m_code})
        assert all(np.all(f["D_rec"] + f["C_rec"] == 0) for f in r["flow"].values())
        assert np.all(r["reuse_t"] == 0)


def test_fern_takes_up_only_arsenic():
    r = _run({"Z1": "C", "Z2": "C", "Z3": "C"})
    assert np.all(r["flow"]["As"]["C_plant"] > 0) and np.all(r["flow"]["As"]["C_rec"] == 0)   # 재 회수율 근거 철회
    assert all(np.all(r["flow"][m]["C_plant"] == 0) for m in ("Cu", "Pb", "Zn", "Cd"))


def test_washing_everything_recovers_more_than_washing_part():
    a = rc.summary(_run({"Z1": "D", "Z2": "F", "Z3": "F"})).set_index("metal")
    b = rc.summary(_run({"Z1": "D", "Z2": "D", "Z3": "D"})).set_index("metal")
    assert (b["recovered_t"] >= a["recovered_t"] - 1e-9).all()


def test_prices_converted_from_cents_per_pound():
    p = rc.load()
    pr = rc.price_usd_per_kg(p)
    assert np.isclose(pr["Cu"], float(p.loc["PRICE_CU", "low"]) / 100 / 0.45359237)
    assert pr["Cu"] > pr["Zn"] > 0


def test_best_plan_sells_only_profitable_metals():
    df = rc.summary(_run({"Z1": "D", "Z2": "D", "Z3": "D"}))
    plan = rc.best_plan(df)
    sold = df[df["name"].isin(plan["sell"])]
    assert (sold["value_eok"] > sold["cost_eok"]).all()


def test_zone_table_splits_by_target_zone_and_ranks_by_value():
    r = _run({"Z1": "D", "Z2": "F", "Z3": "D"})
    zt = rc.zone_table(r, 1400.0)
    assert set(zt["zone_id"]) == {"Z1", "Z2", "Z3"}
    assert (zt["value_eok"].diff().dropna() <= 1e-9).all()             # 값어치 큰 구역부터
    assert zt[zt["method"] == "F"]["recovered_t"].eq(0).all()          # 반출 구역은 부지 안 회수 없음
    dug = zt[zt["method"] == "D"]
    assert (dug["value_per_m3"] > 0).all()
