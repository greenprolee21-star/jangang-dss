"""거리 감소식 모양 비교 (lib/decay_forms.py) → data/v2/decay_form_compare.csv

지도 기본값(plume_params.csv, lib/plume.py)은 건드리지 않는다. 모양마다
  타코마 Tobit 음의 로그우도·AIC·BIC·500 m 블록 5겹 교차검증 /
  장항 묶음 교차검증(모양 고정, 수준·숲 계수만 다시 맞춤) / 2012 오염분포도 AUC / 굴뚝 100·300·500 m 예측 중앙값
을 계산한다. 바람을 뺀 변형은 현재 모양과 타코마 AIC가 가장 낮은 모양에 대해 계산한다.

입력: data/external/ (scripts/fetch_analog_data.py, git 제외), data/v2/
실행: python scripts/compare_decay_forms.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import fit_plume as fp  # noqa: E402
from lib import decay_forms as dfm, field, hydro, plan2012, plume  # noqa: E402

OUT = plume.V2 / "decay_form_compare.csv"
DISTS_M = (100, 300, 500, 1000, 2000)      # 예측 중앙값을 보는 거리 (장항 실측은 0.5~2.7 km)


def main():
    # ---- 1) 타코마 ----
    d = fp.tacoma_table()
    rose_t = plume.wind_rose(pd.read_csv(fp.EXT / "wind_tacoma.csv")["dir_from_deg"])
    r_t, logw_t = d["r"].to_numpy(), np.log(plume.dir_weight(rose_t, d["th"]))
    z_t, c_t, x_t, y_t = d["z"].to_numpy(), d["cens"].to_numpy(), d["x"].to_numpy(), d["y"].to_numpy()
    print(f"타코마 구획 {len(d)}개 (측정 {(~c_t).sum()}, 굴착=하한 {c_t.sum()})")

    fits = {}
    for form in dfm.FORMS:
        fits[(form, True)] = dfm.fit_form(r_t, logw_t, z_t, c_t, form, wind=True)
    best = min((f for f in dfm.FORMS), key=lambda f: fits[(f, True)]["aic"])
    for form in dict.fromkeys(("power_offset", best)):
        fits[(form, False)] = dfm.fit_form(r_t, logw_t, z_t, c_t, form, wind=False)
    for (form, wind), s in fits.items():
        s["cv_t"] = dfm.block_cv_tacoma(x_t, y_t, r_t, logw_t, z_t, c_t, form, wind)
        by = ", ".join(f"{q:g}:{v:.1f}" for q, v in s["nll_by_r0"].items()) if len(s["nll_by_r0"]) > 1 else ""
        print(f"  {form:<13} 바람{'O' if wind else 'X'} k={s['k']} -logL={s['nll']:.1f} AIC={s['aic']:.1f} "
              f"BIC={s['bic']:.1f} 블록CV RMSE {s['cv_t']['rmse_log']:.4f}  {('r0별 -logL ' + by) if by else ''}")

    # ---- 2) 장항 ----
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    p, m, rose_j, stack = plume.load_params(), plume.load_measured(), plume.load_rose("janghang"), plume.stack_janghang()
    f = plume.forest_fraction(lats, lons)
    f_pt = plume.point_forest(m, lats, lons, f)
    z = np.log(m["as_mgkg"].to_numpy())
    grp = dfm.cv_groups(m)
    is_ou = m["ou"].apply(lambda v: isinstance(v, str)).to_numpy()
    _, _, r_j, th_j = plume.polar(m["lat"], m["lon"], *stack)
    w_j = plume.dir_weight(rose_j, th_j)
    _, _, r_g, th_g = plume._grid_xy(lats, lons, stack)
    w_g = plume.dir_weight(rose_j, th_g)
    cls = plan2012.load()

    # 현재 지도와 같은 값을 내는지 확인 (plume_params.csv 계수 → plume.grouped_cv)
    cv_ref = plume.grouped_cv(m, f_pt, p, rose_j, stack)
    T_ref = dfm.trend(r_j, w_j, dfm.current_shape(p))
    assert np.allclose(T_ref, plume.trend(r_j, w_j, p))
    chk = dfm.grouped_cv_trend(T_ref, z, f_pt, grp, is_ou, forest=True)["rmse_log"]
    print(f"확인: 현재 모양 묶음 CV(+숲) {chk:.4f} = plume.grouped_cv {cv_ref['forest_rmse_log']:.4f}")

    rows = []
    for (form, wind), s in fits.items():
        T = dfm.trend(r_j, w_j, s)
        Tg = dfm.trend(r_g, w_g, s)
        cvf = dfm.grouped_cv_trend(T, z, f_pt, grp, is_ou, forest=True)
        cvn = dfm.grouped_cv_trend(T, z, f_pt, grp, is_ou, forest=False)
        ff, fn = dfm.fit_level(T, z, f_pt, True), dfm.fit_level(T, z, f_pt, False)
        mu_f = np.where(land, ff["level"] + Tg + ff["gamma"] * f, np.nan)
        mu_n = np.where(land, fn["level"] + Tg, np.nan)
        med = dfm.median_at(s, ff["level"], DISTS_M)
        rows.append({
            "form": form, "label": dfm.FORMS[form][0] + ("" if wind else " · 바람 미반영"), "wind": wind,
            "n_params": s["k"], "r0_m": s["r0"], "b": s["b"], "L_m": s["L_m"], "wind_beta": s["beta"],
            "tacoma_n": s["n"], "tacoma_sigma": s["sigma"], "tacoma_nll": s["nll"], "tacoma_aic": s["aic"],
            "tacoma_bic": s["bic"], "tacoma_cv_rmse_log": s["cv_t"]["rmse_log"], "tacoma_cv_bias_log": s["cv_t"]["bias_log"],
            "tacoma_cv_nll_per_obs": s["cv_t"]["nll_per_obs"],
            "jh_cv_rmse_forest": cvf["rmse_log"], "jh_cv_bias_forest": cvf["bias_log"],
            "jh_cv_rmse_points_forest": cvf["rmse_points"], "jh_cv_rmse_ou_forest": cvf["rmse_ou"],
            "jh_cv_rmse_noforest": cvn["rmse_log"], "jh_cv_bias_noforest": cvn["bias_log"],
            "jh_level_forest": ff["level"], "jh_gamma_forest": ff["gamma"], "jh_resid_sd_forest": ff["resid_sd"],
            "jh_resid_sd_noforest": fn["resid_sd"],
            "auc2012_forest": plan2012.auc_red_over_yellow(np.exp(mu_f), cls, land),
            "auc2012_noforest": plan2012.auc_red_over_yellow(np.exp(mu_n), cls, land),
            **{f"median_{q}m": float(v) for q, v in zip(DISTS_M, med)},
        })
    # 비교 기준: 굴뚝에서 가까울수록 높다고만 보는 지도 (2012 AUC만 의미 있음)
    rows.append({"form": "distance_only", "label": "비교: 굴뚝 거리 순서만 (AUC만)", "wind": False,
                 "auc2012_forest": plan2012.auc_red_over_yellow(np.where(land, -r_g, np.nan), cls, land),
                 "auc2012_noforest": plan2012.auc_red_over_yellow(np.where(land, -r_g, np.nan), cls, land)})
    t = pd.DataFrame(rows)
    aic_min, bic_min = t["tacoma_aic"].min(), t["tacoma_bic"].min()
    t.insert(t.columns.get_loc("tacoma_aic") + 1, "tacoma_d_aic", t["tacoma_aic"] - aic_min)
    t.insert(t.columns.get_loc("tacoma_bic") + 1, "tacoma_d_bic", t["tacoma_bic"] - bic_min)
    t.to_csv(OUT, index=False, float_format="%.6g")
    with pd.option_context("display.width", 250, "display.max_columns", 50):
        print(t[["form", "wind", "n_params", "r0_m", "b", "L_m", "wind_beta", "tacoma_nll", "tacoma_d_aic", "tacoma_d_bic",
                 "tacoma_cv_rmse_log", "jh_cv_rmse_forest", "jh_cv_bias_forest", "jh_cv_rmse_noforest",
                 "auc2012_forest", "auc2012_noforest", "median_100m", "median_300m", "median_500m", "median_1000m"]]
              .round(4).to_string(index=False))
    print(f"저장: {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
