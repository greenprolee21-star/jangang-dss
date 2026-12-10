"""시설별 배출원 모형(lib/sources.py) 테스트: 다각형 판정, 확산 핵, 맞춤이 합성 자료의 세기를 되찾는지, 배출원 파일."""
import numpy as np

from lib import plume
from lib import sources as so


def test_point_in_polygon_square():
    sq = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], float)
    px = np.array([5, -1, 11, 0.5, 9.9])
    py = np.array([5, 5, 5, 0.5, 9.9])
    assert so._inside(px, py, sq).tolist() == [True, False, False, True, True]


def test_kernel_falls_with_distance_and_is_one_at_source():
    rose = np.ones(36)
    lat0, lon0 = 36.0, 126.6
    lats = lat0 + np.array([0.0, 100, 500, 2000]) / plume.M_PER_DEG
    k = so.kernel(lats, np.full(4, lon0), np.array([[lat0, lon0]]), L=200, b=2, beta=0.1, rose=rose)
    assert abs(k[0] - 1) < 1e-9 and np.all(np.diff(k) < 0)


def test_fit_recovers_synthetic_background_and_strengths():
    rng = np.random.default_rng(3)
    K = rng.uniform(0, 1, (300, 2))
    f = rng.uniform(0, 1, 300)
    bg, Q, gamma = 6.0, np.array([40.0, 15.0]), 0.8
    z = gamma * f + np.log(bg + K @ Q) + rng.normal(0, 0.02, 300)
    ft = so.fit(K, z, f)
    assert abs(ft["bg"] - bg) / bg < 0.15
    assert np.allclose(ft["Q"], Q, rtol=0.1) and abs(ft["gamma"] - gamma) < 0.05
    fixed = so.fit(K, z, f, bg_fixed=6.0)
    assert fixed["bg"] == 6.0 and np.allclose(fixed["Q"], Q, rtol=0.1)


def test_contributions_sum_to_one():
    K = np.array([[1.0, 0.0], [0.5, 0.5]])
    ft = {"bg": 1.0, "Q": np.array([2.0, 4.0]), "gamma": 0.0}
    c = so.contributions(K, ft)
    assert np.allclose(c.sum(axis=1), 1) and np.allclose(c[0], [1 / 3, 2 / 3, 0])


def test_source_file_has_stack_and_facilities_with_sources():
    base = so.load_sources()
    allp = so.load_sources(sensitivity=True)
    assert {s["group"] for s in base} == {"굴뚝", "공장 핵심부", "원광 하역·야적장"}
    assert len(allp) > len(base) and any(s["group"] == "슬래그 후보" for s in allp)
    stack = next(s for s in base if s["kind"] == "stack")
    assert np.allclose(stack["pts"][0], plume.stack_janghang())
    for s in allp:
        assert s["source"] and s["confidence"]
        _, _, r, _ = plume.polar(s["pts"][:, 0], s["pts"][:, 1], *plume.stack_janghang())
        assert r.max() < 800                       # 모든 후보는 굴뚝에서 800 m 안 (항공사진 판독 범위)


def test_saved_comparison_has_all_models():
    cmp_ = so.load_compare()
    assert {"stack", "facilities", "stack_facilities", "with_slag", "plume_current"} <= set(cmp_["model"])
    fit_rows = cmp_[cmp_["bg_mode"] == "fit"]
    assert (fit_rows["cv_rmse_log"] > 0).all() and (fit_rows["area_gt25_ha"] > 0).all()
    sp = so.load_params()
    assert sp["GROUND_L_M"] in so.GROUND_L_M and sp["GROUND_B"] in so.GROUND_B
