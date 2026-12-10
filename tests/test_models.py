import numpy as np

from lib import buildings as bld
from lib import field, hydro, remediation as rem


def test_kriging_covers_land_and_beats_naive():
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    s = field.load_samples()
    k = field.krige(s, "As", lats, lons, land)
    sf = field.surfaces(k, 25)
    assert np.isnan(sf["ratio"][~land]).all() and not np.isnan(sf["ratio"][land]).any()
    assert ((sf["p_exceed"][land] >= 0) & (sf["p_exceed"][land] <= 1)).all()
    v = field.loocv(s, "As", lats[0], lons[0])
    naive = np.std(np.log(s["As_mgkg"]))           # 평균값 하나로 찍었을 때의 오차
    assert v["rmse_log"] < naive


def test_runoff_flows_downhill_to_an_outlet():
    lats, lons, elev = field.load_grid()
    filled = hydro.fill(elev)
    d = hydro.flow_dir(filled, 10)
    i, j = int(np.argmin(abs(lats - 36.0118))), int(np.argmin(abs(lons - 126.6722)))
    path = hydro.trace(i, j, d, elev)
    zs = [filled[p] for p in path]
    assert all(a >= b for a, b in zip(zs, zs[1:]))   # 보정 지형에서 단조 감소
    end = path[-1]
    assert elev[end] <= hydro.SEA_M or end[0] in (0, elev.shape[0] - 1) or end[1] in (0, elev.shape[1] - 1)


def test_remediation_physics():
    p = rem.load_params()
    r = np.array([[0.5, 3.0], [8.0, np.nan]])
    for m in rem.METHODS:
        total, expo = rem.apply(r, m, 10, p)
        assert total[0, 0] == 0.5 and expo[0, 0] == 0.5          # 기준 이하 칸은 손대지 않음
        assert (expo[~np.isnan(r)] <= r[~np.isnan(r)] + 1e-12).all()
    assert rem.apply(r, "B", 10, p)[0][1, 0] == 8.0                # 안정화는 총량을 줄이지 않음
    assert rem.apply(r, "D", 10, p)[0][1, 0] < 8.0                 # 세척은 총량을 줄임


def test_buildings_energy_balance():
    p = rem.load_params()
    s = bld.summary(list(bld.FACILITIES), p, 1500.0, 10.0)
    assert s["pv_mwh"] > 0 and s["demand_mwh"] > 0
    assert abs(s["co2_t"] - s["pv_mwh"] * p.loc["GRID_EF", "value"]) < 1e-6


def test_mock_generator_uses_registered_calibration_targets():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("gen", Path("scripts/make_field_data.py"))
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    p = rem.load_params()
    assert gen.CAL_AS_MAX == p.loc["CAL_AS_MAX", "value"] and gen.CAL_AS_MEAN == p.loc["CAL_AS_MEAN", "value"]


def test_building_details_consistent():
    p = rem.load_params()
    monthly = [100.0] * 12
    for k in bld.FACILITIES:
        d = bld.details(k, p, sum(monthly), monthly)
        assert abs(sum(d["monthly_mwh"]) - d["gen_mwh"]) < 0.5           # 월합 = 연간
        assert d["modules"] * bld.MODULE_M2 <= d["pv_m2"] + 1e-6
        assert abs(d["net_mwh"] - (d["gen_mwh"] - d["demand_mwh"])) < 0.2
