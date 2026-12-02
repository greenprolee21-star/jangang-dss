"""거리 감소식 모양 비교 (lib/decay_forms.py, scripts/compare_decay_forms.py) 테스트: 수치 자체보다 관계를 본다."""
import math

import numpy as np
import pandas as pd

from lib import decay_forms as dfm
from lib import field, plume


def test_power_and_exponential_decay_fall_with_distance():
    r = np.linspace(0, 5000, 201)
    assert (np.diff(dfm.power_decay(r, -1.0, 700.0)) < 0).all()
    assert (np.diff(dfm.power_decay(r, -0.6, 1.0)) < 0).all()
    assert (np.diff(dfm.exp_decay(r, 3000.0)) < 0).all()
    # 지수 항은 c(1/km)로 들고 있어도 −r/L와 같다
    s = {"form": "exp", "c": -1000.0 / 3000.0}
    assert np.allclose(dfm.shape_value(r, s), dfm.exp_decay(r, 3000.0))
    assert abs(dfm.exp_decay(3000.0, 3000.0) + 1) < 1e-12          # L만큼 가면 e⁻¹배
    s2 = {"form": "power_exp", "b": -1.0, "r0": 700.0, "c": -0.2, "beta": 0.1}
    assert (np.diff(dfm.trend(r, np.ones_like(r), s2)) < 0).all()   # 바람 평균 방향(w=1)에선 거리 항만 남는다


def test_parameter_count_and_information_criteria():
    assert {f: dfm.n_params(f) for f in dfm.FORMS} == {"power_offset": 5, "power": 4, "exp": 4, "power_exp": 6}
    assert all(dfm.n_params(f, wind=False) == dfm.n_params(f) - 1 for f in dfm.FORMS)
    aic, bic = dfm.info_criteria(100.0, 5, 1000)
    assert aic == 2 * 5 + 200 and abs(bic - (5 * math.log(1000) + 200)) < 1e-12


def test_current_shape_reproduces_plume_trend_and_grouped_cv():
    """현재 지도 계수를 이 모듈 식에 넣으면 plume.trend·plume.grouped_cv와 같은 값이 나온다."""
    lats, lons, _ = field.load_grid()
    p, m, rose, stack = plume.load_params(), plume.load_measured(), plume.load_rose("janghang"), plume.stack_janghang()
    f_pt = plume.point_forest(m, lats, lons, plume.forest_fraction(lats, lons))
    _, _, r, th = plume.polar(m["lat"], m["lon"], *stack)
    w = plume.dir_weight(rose, th)
    T = dfm.trend(r, w, dfm.current_shape(p))
    assert np.allclose(T, plume.trend(r, w, p))
    z, grp = np.log(m["as_mgkg"].to_numpy()), dfm.cv_groups(m)
    is_ou = m["ou"].apply(lambda v: isinstance(v, str)).to_numpy()
    ref = plume.grouped_cv(m, f_pt, p, rose, stack)
    for forest, key in ((True, "forest"), (False, "trend")):
        cv = dfm.grouped_cv_trend(T, z, f_pt, grp, is_ou, forest)
        assert abs(cv["rmse_log"] - ref[f"{key}_rmse_log"]) < 1e-9 and abs(cv["bias_log"] - ref[f"{key}_bias_log"]) < 1e-9
    lv = dfm.fit_level(T, z, f_pt, True)
    ref_fit = plume.fit_janghang(m, f_pt, p, rose, stack, forest=True)
    assert abs(lv["level"] - ref_fit["level"]) < 1e-9 and abs(lv["gamma"] - ref_fit["gamma"]) < 1e-9


def test_fit_form_recovers_exponential_shape_from_censored_synthetic_data():
    """지수 감소로 만든 가상 자료(상위 일부는 하한만 앎)에서 지수 모양이 L을 되찾고, AIC로도 지수가 이긴다."""
    rng = np.random.default_rng(1)
    r = rng.uniform(50, 6000, 3000)
    logw = np.log(rng.uniform(0.5, 2.0, 3000))
    z = 5.0 - r / 1500.0 + 0.2 * logw + rng.normal(0, 0.5, 3000)
    cens = z > 4.5
    z = np.where(cens, 4.5, z)
    e = dfm.fit_form(r, logw, z, cens, "exp")
    assert abs(e["L_m"] / 1500.0 - 1) < 0.1 and abs(e["beta"] - 0.2) < 0.1
    assert e["aic"] < dfm.fit_form(r, logw, z, cens, "power")["aic"]


def test_comparison_table_has_all_forms_and_consistent_columns():
    """data/v2/decay_form_compare.csv (scripts/compare_decay_forms.py 결과): 모양이 다 있고, AIC·BIC가 계수 수와 맞으며,
    현재 모양 행은 plume_params.csv의 계수·교차검증 값과 같다."""
    t = pd.read_csv(plume.V2 / "decay_form_compare.csv")
    assert set(dfm.FORMS) | {"distance_only"} <= set(t["form"])
    fit = t[t["form"] != "distance_only"]
    for row in fit.itertuples():
        assert row.n_params == dfm.n_params(row.form, bool(row.wind))
        aic, bic = dfm.info_criteria(row.tacoma_nll, int(row.n_params), int(row.tacoma_n))
        assert abs(row.tacoma_aic - aic) < 0.5 and abs(row.tacoma_bic - bic) < 0.5
        assert 0.5 <= row.auc2012_forest <= 1 and 0.5 <= row.auc2012_noforest <= 1
    assert abs(fit["tacoma_d_aic"].min()) < 1e-9
    p = plume.load_params()
    cur = fit[(fit["form"] == "power_offset") & fit["wind"]].iloc[0]
    assert cur["r0_m"] == p["R0_M"] and abs(cur["b"] - p["DECAY_B"]) < 1e-4 and abs(cur["wind_beta"] - p["WIND_BETA"]) < 1e-4
    assert abs(cur["jh_cv_rmse_forest"] - p["CV_JH_RMSE_FOREST"]) < 1e-4
