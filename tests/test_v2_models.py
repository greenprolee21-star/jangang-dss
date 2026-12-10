"""v2 견적 엔진 테스트: 물리·회계 규칙이 지켜지는지 본다 (수치 자체가 아니라 관계를 시험한다)."""
import numpy as np
import pandas as pd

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
    lax = {**o, "DEADLINE_MONTHS": 1e6, "OFFSITE_OK": 1}                   # 반출정화 사유가 인정된 경우
    s1 = est.simulate(zones, combo, mp, costs, general, lax, n=300)
    s2 = est.simulate(deep, combo, mp, costs, general, {**lax, "DEPTH_M": o["DEPTH_M"] * 2}, n=300)
    assert s1["met"].all()
    no = est.simulate(zones, combo, mp, costs, general, {**lax, "OFFSITE_OK": 0}, n=300)
    assert not no["met"].any()                                             # 사유가 없으면 반출로는 기준 달성으로 보지 않는다
    assert o["OFFSITE_OK"] == 0                                            # 기본값: 장항은 법정 반출 사유에 해당하지 않음
    assert abs(np.median(s2["cost"]) / np.median(s1["cost"]) - 2) < 1e-6   # 같은 단가 뽑기, 물량 두 배


def test_stabilization_needs_risk_based_approval():
    zones, mp, costs, general, o = _setup()
    combo = {"Z1": "B", "Z2": "B", "Z3": "B"}
    no = est.simulate(zones, combo, mp, costs, general, {**o, "RISK_BASED_OK": 0, "DEADLINE_MONTHS": 1e6}, n=200)
    yes = est.simulate(zones, combo, mp, costs, general, {**o, "RISK_BASED_OK": 1, "DEADLINE_MONTHS": 1e6}, n=200)
    all_below = all(float(np.max(z.conc_mgkg)) <= o["AS_COUNTER_STD"] for z in zones)
    # 위해성 기반 경로라도 정화목표는 대책기준을 넘을 수 없다 (위해성평가 지침) → 대책기준 초과 칸이 있는 구역은 안정화로 불가
    assert not no["met"].any() and yes["met"].all() == all_below
    low = {z.zone_id: "B" for z in zones if float(np.max(z.conc_mgkg)) <= o["AS_COUNTER_STD"]}
    if low:
        ok = est.simulate(zones, low, mp, costs, general, {**o, "RISK_BASED_OK": 1, "DEADLINE_MONTHS": 1e6}, n=200)
        assert ok["met"].all()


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


def test_kriging_handles_samples_at_the_same_location():
    """양경 2014 구역 시료는 구역 중심 한 곳에 겹쳐 둔다. 너깃을 대각선에만 더해 행렬이 특이해지지 않아야 한다."""
    p = {"VARIO_NUGGET": 0.3, "VARIO_PSILL": 0.2, "VARIO_RANGE_M": 1000.0}
    xs, ys, v = np.zeros(4), np.zeros(4), np.array([1.0, 0.0, 2.0, 1.0])
    pred, _ = plume.krige(xs, ys, v, np.array([0.0]), np.array([0.0]), p, known_mean=0.0)
    assert 0 < pred[0] < 1.0                            # 평균(1.0) 쪽으로 가되 알려진 평균 0으로 줄어든다


def test_yang2014_bars_reproduce_paper_statistics():
    """Fig.3 막대에서 읽은 96점이 논문 본문·표의 통계와 맞는지 (양경 외 2014 Table 2·3, 본문)."""
    y = pd.read_csv(plume.V2 / "janghang_yang2014_as.csv")
    assert y.groupby("ou").size().to_dict() == {"OU1": 16, "OU2": 15, "OU3": 16, "OU4": 16, "OU5": 17, "OU6": 16}
    assert abs(y["as_mgkg"].mean() - 42.7) < 1.0 and abs(y["as_mgkg"].max() - 169.8) < 1.0
    assert abs(y.loc[y.ou == "OU6", "as_mgkg"].mean() - 85.9) < 1.0
    assert abs(y.loc[y.ou != "OU6", "as_mgkg"].mean() - 34.1) < 1.0
    assert (y.loc[y.ou == "OU6", "as_mgkg"] > 150).sum() == 3     # Table 3: 2지역 대책기준 초과 3점


def test_forest_points_fall_in_satellite_forest():
    """굴뚝 좌표(OSM chimney)와 지점도 읽기가 맞으면, 논문이 숲이라 한 곳은 WorldCover 숲 비율이 높고 논은 낮다."""
    lats, lons, _ = field.load_grid()
    m = plume.load_measured()
    fp = pd.Series(plume.point_forest(m, lats, lons, plume.forest_fraction(lats, lons)), index=m.index)
    ou = fp.groupby(m["ou"]).mean()
    assert ou["OU6"] > 0.5 and max(ou[["OU1", "OU2", "OU3", "OU4"]]) < 0.1
    pid = m.set_index("point_id").index
    f = pd.Series(fp.values, index=pid)
    # 기준점 여러 개로 다시 맞춘 뒤(2026-11-26) 숲 지점은 모두 숲에 든다. W-S7·W-S4는 분석 격자 북쪽 밖이라 뺀다
    assert f[["W-S8", "A-S1", "A-S2", "A-S3", "A-J1", "A-J2", "A-J3"]].min() > 0.5
    pts = m.set_index("point_id")
    outside = pts.index[pts["lat"] > lats.max()]
    assert set(outside) == {"W-S4", "W-S7"}


def test_forest_term_is_positive_and_improves_grouped_cv():
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    a = plume.janghang_map(lats, lons, land, "forest")
    b = plume.janghang_map(lats, lons, land, "noforest")
    assert a["fit"]["n"] == 110 and a["fit"]["gamma"] > 0.5 and b["fit"]["gamma"] == 0.0
    assert a["fit"]["resid_sd"] < b["fit"]["resid_sd"]
    m = a["measured"]
    cv = plume.grouped_cv(m, plume.point_forest(m, lats, lons, a["forest"]), plume.load_params(),
                          plume.load_rose("janghang"), a["stack"])
    assert cv["groups"] == 20 and cv["forest_rmse_log"] < cv["trend_rmse_log"]


def test_figure_georeference_fits_control_points():
    """논문 지점도 2개는 기준점 4~5개로 닮음 변환을 맞춘다. 기준점 잔차 60 m 이하, 축척은 축척 막대 값과 5% 안."""
    g = plume.load_gcps()
    for sid, bar in (("SRC-WOO2010", 4.2194), ("SRC-AHN2017", 5.3571)):
        t = plume.fit_georef(g[g["source_id"] == sid])
        assert t["n"] >= 4 and t["resid_m"].max() < 60
        assert abs(t["m_per_px"] / bar - 1) < 0.05 and abs(t["rotation_deg"]) < 5
    m = plume.load_measured(include_ou=False)
    assert (m["georef"].str.startswith("gcp")).all()


def test_2012_plan_map_orders_red_above_yellow():
    """2012 정화계획 오염분포도(2008~09 정밀조사 범주): 대책 초과(빨강)는 굴뚝 가까이 몰리고, 기본 지도도 빨강 칸을 더 높게 본다."""
    from lib import plan2012
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    cls = plan2012.load()
    assert cls.shape == elev.shape and (cls == 2).sum() > 1000 and (cls == 1).sum() > 1000
    LAT, LON = np.meshgrid(lats, lons, indexing="ij")
    _, _, r, _ = plume.polar(LAT, LON, *plume.stack_janghang())
    bands = plan2012.red_share_by_distance(cls, land, r)
    assert bands[0]["red_share"] > 0.7 and bands[2]["red_share"] < 0.3      # 0~0.5 km 대부분 빨강, 1~1.5 km 드묾
    conc = plume.janghang_map(lats, lons, land, "forest")["conc"]
    assert plan2012.auc_red_over_yellow(conc, cls, land) > 0.7


def test_cover_excluded_drops_built_and_water_cells_and_counts_only_exceeding_area():
    conc = np.array([[50.0, 50.0, 10.0], [50.0, np.nan, 50.0]])
    classes = np.array([[50, 80, 50], [10, 50, 40]])          # 시가지·수면·시가지(기준 미만) / 숲·바다·농경지
    out, area = sc.cover_excluded(conc, 25.0, classes, cell_ha=2.0)
    assert np.isnan(out[0]).all() and out[1, 0] == 50 and out[1, 2] == 50
    assert area == {"시가지": 2.0, "수면": 2.0}                 # 기준 미만·바다 칸은 세지 않는다
    zs = sc.zones_from_kriging(out, 25.0, 2.0, 0.3)
    assert sum(z.area_ha for z in zs) == 4.0


def test_default_depth_is_official_soil_volume_over_area():
    """정화 깊이 기본값 = 장항 정화사업 합계 정화대상토량 ÷ 오염면적 (한국환경공단 2017), 원문 단위 환산은 코드가 한다."""
    refs = est.depth_references().set_index("ref_id")
    assert abs(refs.loc["KECO2017_TOTAL", "depth_m"] - 704602 / 1123673) < 1e-12
    assert abs(refs.loc["KECO2017_NONPURCHASE", "depth_m"] - 206172 / 225784) < 1e-12
    assert abs(refs.loc["KECO2017_PURCHASE", "depth_m"] - 498430 / 897889) < 1e-12
    assert abs(refs.loc["ME2012_4KM", "depth_m"] - 943 / 2239) < 1e-12                 # 천㎥ ÷ 천㎡
    # 매입 + 비매입 = 합계 (표의 합이 맞는지)
    parts = ["KECO2017_NONPURCHASE", "KECO2017_PURCHASE"]
    assert refs.loc[parts, "area_m2"].sum() == refs.loc["KECO2017_TOTAL", "area_m2"]
    assert refs.loc[parts, "soil_m3"].sum() == refs.loc["KECO2017_TOTAL", "soil_m3"]
    _, _, general = est.load()
    assert est.defaults(general)["DEPTH_M"] == est.default_depth() == refs.loc["KECO2017_TOTAL", "depth_m"]
    assert (refs["depth_m"] > 0.3).all()                                                 # 이전 가정값 0.3 m보다 모두 깊다


def test_static_wash_reject_includes_fines_and_cost_has_no_extra_overhead():
    zones, mp, costs, general, o = _setup()
    combo = {"Z1": "D", "Z2": "D", "Z3": "D"}
    sim = est.simulate(zones, combo, mp, costs, general, o, n=300)
    assert np.array_equal(sim["cost"], sim["direct"])
    lo, hi = mp.loc["WASH_FINES", ["low", "high"]] / 100
    assert ((sim["w_fine"] >= lo) & (sim["w_fine"] <= hi)).all()
    for part, z in zip(sim["parts"], zones):
        assert (part["note"] >= sim["w_fine"] - 1e-12).all()                             # 불합격 비율 ≥ 세립분 비율
        want = eff.wash_reject_fraction(z.conc_mgkg, 25.0, sim["e_wash"], sim["w_fine"])
        assert np.allclose(part["note"], want)
