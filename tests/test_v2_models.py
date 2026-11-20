"""v2 견적 엔진 테스트: 물리·회계 규칙이 지켜지는지 본다 (수치 자체가 아니라 관계를 시험한다)."""
import numpy as np

from lib import bid as bidm
from lib import costing
from lib import efficiency as eff
from lib import estimate as est
from lib import field, hydro, site_conditions as sc


def _setup(depth=None):
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    conc = sc.kriged_as(field.load_samples(), lats, lons, land)
    mp, costs, general = est.load()
    o = {**est.defaults(general), "standard": 25.0}
    if depth:
        o["DEPTH_M"] = depth
    zones = sc.zones_from_kriging(conc, 25.0, field.cell_area_ha(lats), o["DEPTH_M"])
    return zones, mp, costs, general, o


def test_zones_cover_exceedance_and_volume_is_area_times_depth():
    zones, *_, o = _setup()
    assert [z.zone_id for z in zones] == ["Z1", "Z2", "Z3"]
    for z in zones:
        assert abs(z.volume_m3 - z.area_ha * 1e4 * o["DEPTH_M"]) < 1e-6
        assert (z.conc_mgkg > 25).all()
    assert zones[0].mean_conc < zones[1].mean_conc < zones[2].mean_conc


def test_wash_fail_fraction_falls_as_removal_rises():
    conc = np.array([30.0, 50.0, 100.0, 200.0])
    f = eff.wash_fail_fraction(conc, 25.0, np.array([10.0, 50.0, 80.0, 90.0]))
    assert (np.diff(f) <= 0).all()
    assert f[0] == 1.0 and f[-1] == 0.0          # 10%로는 전부 실패, 90%면 200 → 20 mg/kg로 전부 달성


def test_phyto_years_match_hand_calculation():
    # 1 kg/ha·년 = 100 mg/m²·년, 흙 1.45 t/m³ × 0.3 m = 435 kg/m² → 100/435 mg/kg·년
    yrs = eff.phyto_years(np.array([25.0 + 0.2299]), 25.0, np.array([1.0]), 1.45, 0.3)
    assert abs(yrs[0, 0] - 0.2299 / (100 / 435)) < 1e-9


def test_phyto_low_end_is_derived_from_reported_values():
    mp, _, _ = est.load()
    assert abs(mp.loc["PHYTO_RM", "low"] - 2.82 / 8) < 1e-12


def test_disposal_always_meets_and_deeper_soil_costs_more():
    zones, mp, costs, general, o = _setup()
    deep, *_ = _setup(depth=o["DEPTH_M"] * 2)
    combo = {"Z1": "F", "Z2": "F", "Z3": "F"}
    lax = {**o, "DEADLINE_MONTHS": 1e6}
    s1 = est.simulate(zones, combo, mp, costs, general, lax, n=300)
    s2 = est.simulate(deep, combo, mp, costs, general, {**lax, "DEPTH_M": o["DEPTH_M"] * 2}, n=300)
    assert s1["met"].all()
    assert abs(np.median(s2["cost"]) / np.median(s1["cost"]) - 2) < 1e-6   # 같은 단가 뽑기, 물량 두 배


def test_stabilization_needs_risk_based_approval():
    zones, mp, costs, general, o = _setup()
    combo = {"Z1": "B", "Z2": "B", "Z3": "B"}
    no = est.simulate(zones, combo, mp, costs, general, {**o, "RISK_BASED_OK": 0, "DEADLINE_MONTHS": 1e6}, n=200)
    yes = est.simulate(zones, combo, mp, costs, general, {**o, "RISK_BASED_OK": 1, "DEADLINE_MONTHS": 1e6}, n=200)
    assert not no["met"].any() and yes["met"].all()


def test_more_equipment_never_lengthens_schedule():
    zones, mp, costs, general, o = _setup()
    combo = {"Z1": "D", "Z2": "D", "Z3": "F"}
    a = est.simulate(zones, combo, mp, costs, general, {**o, "WASH_UNITS": 1, "DISP_UNITS": 1}, n=200)
    b = est.simulate(zones, combo, mp, costs, general, {**o, "WASH_UNITS": 10, "DISP_UNITS": 5}, n=200)
    assert (b["months"] <= a["months"] + 1e-9).all()


def test_loss_probability_falls_as_bid_rises_and_penalty_is_capped():
    cost = np.linspace(80, 120, 1000)
    late = np.zeros(1000)
    p = [bidm.loss_probability(b, cost, late, 0.0005, 0.3)[0] for b in (70, 100, 130)]
    assert p[0] == 1.0 and 0.4 < p[1] < 0.6 and p[2] == 0.0
    assert bidm.penalty(100.0, np.array([1e6]), 0.0005, 0.3)[0] == 30.0
    b10 = bidm.bid_for_loss(0.1, cost, late, 0.0005, 0.3)
    assert abs(bidm.loss_probability(b10, cost, late, 0.0005, 0.3)[0] - 0.1) < 0.01


def test_unit_conversion_uses_cpi_and_exchange_rate():
    _, _, general = est.load()
    g = general.set_index("param_id")["value"]
    assert abs(costing.usd_to_krw_factor(general, 2006) - g["FX_KRW_PER_USD"] * g["CPI_LATEST"] / g["CPI_2006"]) < 1e-9
    assert costing.usd_to_krw_factor(general, None) == g["FX_KRW_PER_USD"]


def test_defaults_convert_source_units():
    _, _, general = est.load()
    d = est.defaults(general)
    assert d["DELAY_RATE_PER_DAY"] == 0.0005 and d["DELAY_CAP"] == 0.3 and d["GA_RATE"] == 0.06
    assert d["DAYS_PER_MONTH"] == 5 * 42 / 12
    assert abs(d["SOIL_BD"] - 2600 * 0.45359237 / 0.764554858 / 1000) < 1e-12


def test_cost_basis_uses_janghang_where_available_and_falls_back_to_frtr():
    _, costs, _ = est.load()
    jh = costing.select(costs, "JANGHANG").set_index("cost_id")
    assert jh.loc["WASH", "low"] == 235660 and jh.loc["WASH", "currency"] == "KRW"
    assert abs(jh.loc["STAB", "low"] - 164.32e8 / 128263) < 1e-6      # 사업비 ÷ 물량
    assert jh.loc["DISP", "basis"] == "FRTR" and jh.loc["PHYTO", "basis"] == "FRTR"
    us = costing.select(costs, "FRTR").set_index("cost_id")
    assert us.loc["STAB", "basis"] == "JANGHANG"          # FRTR에 시점이 맞는 안정화 단가가 없어 장항 값을 쓴다


# ---------------- 비교 부지 학습형 농도 지도 (lib/plume.py) ----------------
from lib import plume  # noqa: E402


def test_digitized_points_land_where_the_papers_say():
    """그림에서 읽은 위치 검산: 우상덕 S1은 굴뚝 북쪽 약 0.5 km, 안진성 송림숲 S2·S3은 OSM 송림산림욕장 안."""
    import json
    m = plume.load_measured().set_index("point_id")
    stack = plume.stack_janghang()
    _, _, r, th = plume.polar(m.loc["W-S1", "lat"], m.loc["W-S1", "lon"], *stack)
    assert 400 < r < 600 and (th > 330 or th < 30)
    gj = json.loads((plume.ROOT / "data" / "reference_features.geojson").read_text(encoding="utf-8"))
    ring = np.array(next(f for f in gj["features"] if f["properties"].get("kind") == "forest")["geometry"]["coordinates"][0])

    def inside(x, y):
        hit, j = False, len(ring) - 1
        for i in range(len(ring)):
            (xi, yi), (xj, yj) = ring[i], ring[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                hit = not hit
            j = i
        return hit
    assert inside(m.loc["A-S2", "lon"], m.loc["A-S2", "lat"]) and inside(m.loc["A-S3", "lon"], m.loc["A-S3", "lat"])


def test_tobit_recovers_slope_with_censored_high_values():
    rng = np.random.default_rng(1)
    x = rng.uniform(5, 9, 4000)
    z = 12 - 1.0 * x + rng.normal(0, 0.5, 4000)
    cens = z > np.log(60)                      # 높은 값은 '굴착됨'으로 가린다
    zo = np.where(cens, np.log(60), z)
    X = np.c_[np.ones_like(x), x]
    b, s, _ = plume.fit_tobit(X, zo, cens)
    naive = np.linalg.lstsq(X[~cens], zo[~cens], rcond=None)[0]
    assert abs(b[1] + 1.0) < 0.05 and abs(s - 0.5) < 0.05
    assert abs(naive[1] + 1.0) > abs(b[1] + 1.0)     # 가린 행을 버리면 기울기가 덜 가파르게 나온다


def test_kriging_with_nugget_handles_near_duplicate_samples():
    p = {"VARIO_NUGGET": 0.3, "VARIO_PSILL": 0.2, "VARIO_RANGE_M": 1000.0}
    xs, ys, v = np.array([0.0, 5.0, 3000.0]), np.array([0.0, 0.0, 0.0]), np.array([1.0, -1.0, 0.5])
    pred, var = plume.krige(xs, ys, v, np.array([2.0, 20000.0]), np.array([0.0, 0.0]), p, known_mean=0.0)
    assert abs(pred[0]) < 0.2                           # 붙어 있는 두 점(+1, −1)은 서로 상쇄
    assert abs(pred[1]) < 1e-9 and abs(var[1] - 0.5) < 1e-9   # 멀리서는 알려진 평균과 전체 분산


def test_survey_map_matches_survey_mean_and_points_map_is_higher():
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    LON, LAT = np.meshgrid(lons, lats)
    _, _, r, _ = plume.polar(LAT, LON, *plume.stack_janghang())
    near = land & (r <= plume.CAL_RADIUS_M)
    a = plume.janghang_map(lats, lons, land, "survey")
    b = plume.janghang_map(lats, lons, land, "points")
    assert abs(plume.area_mean(a["mu"], a["sd"], near)["mean_mgkg"] - 42.7) < 0.01
    assert b["level"] > a["level"]
