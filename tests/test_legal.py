"""토양환경보전법 경로 조건 (lib/legal.py) 테스트."""
import numpy as np

from lib import estimate as est
from lib import legal
from tests.test_v2_models import _setup


def test_stabilization_counts_only_on_risk_route_and_below_countermeasure_standard():
    o = {"RISK_BASED_OK": 1, "AS_COUNTER_STD": 75}
    assert legal.b_allowed(np.array([30.0, 74.9]), o)
    assert not legal.b_allowed(np.array([30.0, 80.0]), o)                 # 대책기준 초과 칸이 있으면 총농도를 낮춰야 함
    assert not legal.b_allowed(np.array([30.0]), {**o, "RISK_BASED_OK": 0})  # 우려기준 경로에서는 안정화로 기준 달성 아님


def test_admin_days_follow_the_chosen_route():
    o = {"RISK_BASED_OK": 1, "OFFSITE_OK": 1, "RISK_NOTICE_DAYS": 20, "OFFSITE_REVIEW_DAYS": 10}
    assert legal.admin_days({"D"}, o) == 0
    assert legal.admin_days({"B", "D"}, o) == 20                          # 공고·공람 20일 이상
    assert legal.admin_days({"F"}, o) == 10                               # 반출정화계획 적정통보 10일 이내
    assert legal.admin_days({"B", "F"}, o) == 20                          # 따로 진행 → 긴 쪽
    assert legal.admin_days({"B"}, {**o, "RISK_BASED_OK": 0}) == 0


def test_obligations_list_the_route_specific_duties():
    o = {"RISK_BASED_OK": 1, "OFFSITE_OK": 1, "RISK_NOTICE_DAYS": 20, "OFFSITE_REVIEW_DAYS": 10, "AS_COUNTER_STD": 75}
    titles = {x["title"] for x in legal.obligations({"B"}, o)}
    assert {"위해성평가·검증", "정화목표 상한 = 대책기준", "사후관리", "토지이용 고정"} <= titles
    assert "반출정화 사유·계획 적정통보" in {x["title"] for x in legal.obligations({"F"}, o)}
    assert all(x["kind"] in ("time", "cond", "unpriced") for x in legal.obligations({"B", "F", "D"}, o))


def test_static_estimate_applies_the_countermeasure_cap_and_admin_days():
    zones, mp, costs, general, o = _setup()
    o = {**o, "DEADLINE_MONTHS": 1e6, "RISK_BASED_OK": 1}
    for z in zones:
        s = est.simulate(zones, {z.zone_id: "B"}, mp, costs, general, o, n=50)
        assert s["met"].all() == (float(np.max(z.conc_mgkg)) <= o["AS_COUNTER_STD"])
    z0 = zones[0]
    no_risk = est.simulate(zones, {z0.zone_id: "B"}, mp, costs, general, {**o, "RISK_BASED_OK": 0}, n=50)
    risk = est.simulate(zones, {z0.zone_id: "B"}, mp, costs, general, o, n=50)
    assert np.allclose(risk["months"] - no_risk["months"], o["RISK_NOTICE_DAYS"] / legal.DAYS_PER_MONTH)


def test_zone_bands_split_at_the_countermeasure_standard():
    """구역 2·3의 경계 = 대책기준 (우려기준 25 × 3 = 75 mg/kg)."""
    from lib import site_conditions as sc
    zones, mp, costs, general, o = _setup()
    assert sc.COUNTER_RATIO * 25.0 == o["AS_COUNTER_STD"]
    assert [b[2:] for b in sc.BANDS] == [(1.0, 2.0), (2.0, 3.0), (3.0, np.inf)]
    z2 = [z for z in zones if z.zone_id == "Z2"][0]
    assert len(z2.conc_mgkg) == 0 or float(np.max(z2.conc_mgkg)) <= o["AS_COUNTER_STD"] + 1e-9
