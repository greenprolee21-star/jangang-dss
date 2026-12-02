"""추천 장비 수(lib/sizing.py) 테스트: 방향(물량·기한), 정적 능력 충족, 안 쓰는 공정, 상한을 본다.
합성 구역(tests/test_process_sim.py의 _zones)의 체적만 키워 장비가 여러 대 필요하게 만든다."""
import math
from dataclasses import replace

import numpy as np
import pytest

from lib import estimate as est, fleet, sizing
from tests.test_process_sim import _setup, _zones


def _case(scale=300.0, deadline=36, **over):
    mp, costs, general, o, p, w = _setup(MOBILIZATION_MONTHS=1, DEADLINE_MONTHS=deadline, **over)
    zs = [replace(z, volume_m3=z.volume_m3 * scale) for z in _zones()]
    return zs, mp, costs, general, o, p, w


def _rec(combo, scale=300.0, deadline=36, margin=None, **over):
    zs, mp, _, _, o, p, w = _case(scale, deadline, **over)
    return sizing.recommend(zs, combo, mp, o, p, w, margin=margin), zs, mp, o, p, w


COMBOS = [{"Z1": "D", "Z2": "D", "Z3": "D"}, {"Z1": "D", "Z2": "F", "Z3": "B"}, {"Z1": "B", "Z2": "B", "Z3": "F"}]


@pytest.mark.parametrize("combo", COMBOS)
def test_more_volume_or_shorter_deadline_never_needs_fewer_units(combo):
    base, *_ = _rec(combo, scale=30)
    bigger, *_ = _rec(combo, scale=60)
    shorter, *_ = _rec(combo, scale=30, deadline=18)
    for k in sizing.STAGES:
        assert bigger["counts"][k] >= base["counts"][k]
        assert shorter["counts"][k] >= base["counts"][k]
    assert sum(bigger["counts"].values()) > sum(base["counts"].values())     # 실제로 장비가 늘어나는 범위인지


@pytest.mark.parametrize("combo", COMBOS)
def test_counts_meet_static_capacity_and_are_the_smallest_such(combo):
    rec, zs, mp, o, p, w = _rec(combo, scale=15)          # 세척 플랜트 사례 최대(5기) 안에서 기한을 맞추는 물량
    assert rec["attainable"]
    days = sizing.workable_days(o, p, w)
    end = int(rec["deadline"] * 365.25 / 12) - 1
    for k in sizing.STAGES:
        if not rec["used"][k]:
            continue
        n, q, r = rec["counts"][k], rec["q"][k], rec["rates"][k]
        avail = days["wash" if k in sizing.WASH_DAY else "dry"][end]
        cap_day = min(n * r, p.get("HAUL_DAY_CAP_T", math.inf)) if k == "haul" else n * r
        assert rec["margin"] * q <= cap_day * avail + 1e-6                  # 기한 안 작업 가능일에 다 처리한다
        if n > 1:                                                           # 하나 적으면 못 한다 (가장 작은 수)
            assert rec["margin"] * q > (n - 1) * r * avail
    assert rec["months"] <= rec["deadline"] + 1e-9


def test_unused_stages_are_zero_and_inputs_fall_back_to_one():
    rec, *_ = _rec({"Z1": "F", "Z2": "F", "Z3": "F"})
    assert rec["counts"]["wash"] == 0 and rec["counts"]["stab"] == 0
    assert rec["counts"]["exc"] >= 1 and rec["counts"]["haul"] >= 1 and rec["counts"]["backfill"] >= 1
    assert sizing.as_inputs(rec)["wash"] == 1 and sizing.as_inputs(rec)["stab"] == 1
    assert "플랜트" not in sizing.text(rec) and "안정화" not in sizing.text(rec)
    b, *_ = _rec({"Z1": "B", "Z2": "B", "Z3": "B"})
    assert b["counts"]["wash"] == b["counts"]["exc"] == b["counts"]["haul"] == 0
    assert b["counts"]["stab"] >= 1 and b["counts"]["backfill"] >= 1          # 안정화 블록도 복토·정지
    c, *_ = _rec({"Z1": "C", "Z2": "C", "Z3": "C"})                           # 식물정화는 장비 수를 세지 않는다
    assert all(v == 0 for v in c["counts"].values()) and c["q"]["phyto_ha"] > 0


def test_reject_haul_follows_median_wash_efficiency():
    rec, zs, mp, o, _, _ = _rec({"Z1": "D", "Z2": "D", "Z3": "D"})
    e = np.array([(mp.loc["WASH_EFF", "low"] + mp.loc["WASH_EFF", "high"]) / 2])
    w = (mp.loc["WASH_FINES", "low"] + mp.loc["WASH_FINES", "high"]) / 200
    from lib import efficiency as eff
    want = sum(z.volume_m3 * o["SOIL_BD"] * (w + (1 - w) * eff.wash_fail_fraction(z.conc_mgkg, o["standard"], e)[0])
               for z in zs)                                                 # 세립분 + 기준 초과 조립분
    assert math.isclose(rec["q"]["haul"], want, rel_tol=1e-9)
    assert rec["q"]["haul"] >= w * rec["q"]["wash"] - 1e-6
    assert math.isclose(rec["q"]["wash"], rec["q"]["exc"], rel_tol=1e-12)


def test_caps_and_haul_day_limit_are_respected():
    rec, _, mp0, *_ = _rec({"Z1": "D", "Z2": "D", "Z3": "F"}, scale=20000, deadline=6)
    assert not rec["attainable"]
    for k in sizing.STAGES:
        assert rec["counts"][k] <= sizing.caps_for(mp0)[k]
    assert "haul_day" not in rec["limit"].values()                           # 기본 계산에는 하루 반출 상한이 없다
    haul_only, *_ = _rec({"Z1": "F", "Z2": "F", "Z3": "F"}, scale=20000, deadline=6)   # 세척 없이 반출만 (플랜트 상한과 무관)
    assert haul_only["counts"]["haul"] == sizing.CAPS["haul"] and haul_only["limit"].get("haul") == "cap"
    # 민감도: 출처 없는 상한(HAUL_DAY_CAP_SENS_T)을 넣으면 그 상한을 채우는 조 수까지만 추천하고 하루 반출 상한으로 막힌다
    zs, mp, _, _, o, p, w = _case(20000, 6)
    sens = sizing.haul_cap_sensitivity(zs, {"Z1": "D", "Z2": "D", "Z3": "F"}, mp, o, p, w)
    haul_max = math.ceil(p["HAUL_DAY_CAP_SENS_T"] / (o["DISP_RATE_T_HR"] * o["HOURS_PER_DAY"]))
    assert sens["counts"]["haul"] <= haul_max and sens["limit"].get("haul") == "haul_day"
    assert sizing.haul_cap_sensitivity(zs, {"Z1": "B", "Z2": "B", "Z3": "B"}, mp, o, p, w) is None   # 반출 없음
    capped, *_ = _rec({"Z1": "D", "Z2": "D", "Z3": "D"}, scale=20000, deadline=6)
    assert capped["counts"]["wash"] == sizing.plant_max(mp0) and capped["limit"].get("wash") == "cap"
    assert capped["months"] > 6


def test_wash_plants_never_exceed_literature_case_max():
    """세척 플랜트 상한 = 한 현장 동시 가동 문헌 사례 최대(method_params WASH_PLANT_MAX, 5기). 나머지 공정은 입력 상한."""
    rec, _, mp, *_ = _rec({"Z1": "D", "Z2": "D", "Z3": "D"}, scale=3000, deadline=12)
    assert sizing.plant_max(mp) == 5
    assert rec["counts"]["wash"] == 5 and rec["limit"].get("wash") == "cap" and not rec["attainable"]
    assert sizing.caps_for(mp)["backfill"] == sizing.CAPS["backfill"]           # 굴착·되메움 등은 사례 상한이 없다
    # 플랜트가 막히면 나머지 장비는 세척이 끝나는 시점에 맞춘다: 기한에 맞춘 것보다 적고, 세척보다 늦게 끝나지 않는다
    zs, mp_, _, _, o, p, w = _case(3000, 12)
    to_deadline = sizing.recommend(zs, {"Z1": "D", "Z2": "D", "Z3": "D"}, mp_, o, p, w, caps={"wash": 60})
    assert rec["counts"]["backfill"] <= to_deadline["counts"]["backfill"]
    assert rec["months"] <= rec["stage_months"]["wash"] + 1.0
    from lib import optimize as opt
    assert opt.unit_caps(mp)["wash"] == 5
    plan = {"wash": 5, "shift": 1, "exc": 3, "haul": 3, "backfill": 3, "stab": 1}
    grown = {k for k, _ in opt.neighbors(plan, {}, opt.unit_caps(mp))}
    assert "wash" not in grown and {"exc", "haul", "backfill"} <= grown          # 플랜트는 더 못 늘리고 나머지는 늘린다


def test_two_shifts_and_margin_move_plant_count_the_right_way():
    one, *_ = _rec({"Z1": "D", "Z2": "D", "Z3": "D"}, WASH_SHIFTS=1)
    two, *_ = _rec({"Z1": "D", "Z2": "D", "Z3": "D"}, WASH_SHIFTS=2)
    assert two["counts"]["wash"] <= one["counts"]["wash"]
    lo, *_ = _rec({"Z1": "D", "Z2": "D", "Z3": "D"}, margin=1.0)
    hi, *_ = _rec({"Z1": "D", "Z2": "D", "Z3": "D"}, margin=2.0)
    assert all(hi["counts"][k] >= lo["counts"][k] for k in sizing.STAGES)
    assert lo["months_raw"] <= lo["months"] + 1e-9


def test_compare_adds_only_schedule_difference_and_uses_each_combos_fleet():
    """③ 원가 = 정적 원가(총사업비 단가 × 물량, 일반관리비 없음) + 기한 대비 공기 차이 간접비 (반입·현장 관리비는 단가에 있음)."""
    zs, mp, costs, general, o, p, w = _case(scale=300)
    f = fleet.load_params()
    assert np.allclose(sizing.schedule_extra([o["DEADLINE_MONTHS"]], o, f), 0.0)           # 기한 그대로면 차액 0
    more = sizing.schedule_extra([o["DEADLINE_MONTHS"] + 10.0], o, f)
    assert np.allclose(more, 10 * f["SITE_STAFF"] * f["SITE_WAGE_KRW_MONTH"] * (1 + o["GA_RATE"]))
    assert sizing.schedule_extra([o["DEADLINE_MONTHS"] - 5.0], o, f)[0] < 0                # 단축이면 음수 (제73조①)
    combo = {"Z1": "D", "Z2": "F", "Z3": "B"}
    rec = sizing.recommend(zs, combo, mp, o, p, w)
    df = sizing.compare(zs, mp, costs, general, o, p, n=50, weather=w)
    assert len(df) == len(est.all_combos(zs))
    row = df[df["조합"] == "Z1:D / Z2:F / Z3:B"].iloc[0]
    assert (row["추천 플랜트"], row["추천 반출"], row["추천 안정화"]) == (rec["counts"]["wash"], rec["counts"]["haul"],
                                                                rec["counts"]["stab"])
    oo = sizing.apply(rec, o, p)[0]
    sim = est.simulate(zs, combo, mp, costs, general, oo, n=50)
    assert np.allclose(sim["cost"], sim["direct"])                                          # 단가에 일반관리비를 곱하지 않는다
    want = np.median(sim["cost"] + sizing.schedule_extra(sim["months"], oo, f)) / 1e8
    assert np.isclose(row["원가 중앙값(억)"], want)
    assert np.isclose(row["공기 차이 간접비(억)"], np.median(sizing.schedule_extra(sim["months"], oo, f)) / 1e8)
