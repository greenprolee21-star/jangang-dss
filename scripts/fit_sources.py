"""시설별 배출원 모형 비교 (lib/sources.py) → data/v2/source_model_compare.csv, data/v2/source_params.csv.

모형 4개(굴뚝만 / 시설만 / 굴뚝+시설 / 굴뚝+시설+슬래그 후보)를 장항 실측 110점의 묶음 교차검증으로 비교한다.
낮은 배출원의 거리 척도 L·감소 지수 b는 후보 15개 중 교차검증 오차가 가장 작은 것을 고른다.
배경 농도는 맞춘 값(기본)과, 출처 없는 고정값 5·10 mg/kg(민감도)을 함께 계산한다.
지도용 계수(source_params.csv)는 '굴뚝+시설, 배경 맞춤'의 L·b다.

실행: python scripts/fit_sources.py
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import field, hydro, plume, sources as so  # noqa: E402

MODELS = {"stack": ("굴뚝만", dict(groups=("굴뚝",))),
          "facilities": ("시설만 (공장 핵심부 + 원광 야적장)", dict(groups=("공장 핵심부", "원광 하역·야적장"))),
          "stack_facilities": ("굴뚝 + 시설 (지도 기본)", dict()),
          "with_slag": ("굴뚝 + 시설 + 슬래그 후보 (민감도)", dict(sensitivity=True))}
BG_FIXED = (5.0, 10.0)     # 출처 없는 배경값, 민감도용


def main():
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    p, m, rose = plume.load_params(), plume.load_measured(), plume.load_rose("janghang")
    f = plume.forest_fraction(lats, lons)
    f_pt = plume.point_forest(m, lats, lons, f)
    z = np.log(m["as_mgkg"].to_numpy())
    grp = so.cv_groups(m)
    cell = float(np.mean(field.cell_area_ha(lats)))
    LON, LAT = np.meshgrid(lons, lats)

    def cv_fixed(K, bg):
        err = np.empty(len(m))
        for g in np.unique(grp):
            te, tr = grp == g, grp != g
            ft = so.fit(K[tr], z[tr], f_pt[tr], bg_fixed=bg)
            err[te] = so.predict(K[te], f_pt[te], ft) - z[te]
        return float(np.sqrt(np.mean(err ** 2))), float(np.mean(err))

    rows, chosen = [], None
    for key, (label, kw) in MODELS.items():
        srcs = so.load_sources(**kw)
        sel = so.select_ground_shape(m, f_pt, srcs, p, rose)
        L, b = sel["L"] or so.GROUND_L_M[0], sel["b"] or so.GROUND_B[0]
        K, groups = so.design(m["lat"].to_numpy(), m["lon"].to_numpy(), srcs, p, rose, L, b)
        Kg, _ = so.design(LAT, LON, srcs, p, rose, L, b)
        for bg in (None,) + BG_FIXED:
            ft = so.fit(K, z, f_pt, bg_fixed=bg)
            if bg is None:
                rmse, bias = sel["cv"]["rmse_log"], sel["cv"]["bias_log"]
            else:
                rmse, bias = cv_fixed(K, bg)
            mu = so.predict(Kg, f.ravel(), ft).reshape(LAT.shape)
            area = float(((np.exp(mu) > 25) & land).sum()) * cell
            rows.append({"model": key, "label": label, "bg_mode": "fit" if bg is None else f"fixed_{bg:g}",
                         "ground_L_m": sel["L"] if sel["L"] else "", "ground_b": sel["b"] if sel["b"] else "",
                         "cv_rmse_log": round(rmse, 4), "cv_bias_log": round(bias, 4), "bg_mgkg": round(ft["bg"], 2),
                         "q_by_group": json.dumps({g: round(float(q), 3) for g, q in zip(groups, ft["Q"])}, ensure_ascii=False),
                         "gamma_forest": round(ft["gamma"], 4), "resid_sd_log": round(ft["resid_sd"], 4),
                         "area_gt25_ha": round(area, 1)})
            print(rows[-1]["label"], rows[-1]["bg_mode"], rows[-1]["cv_rmse_log"], rows[-1]["area_gt25_ha"])
        if key == "stack_facilities":
            chosen = (L, b, sel["table"])
    # 비교 기준: 지금 지도(plume, 숲 반영)의 묶음 교차검증 오차
    rows.append({"model": "plume_current", "label": "지금 지도 (굴뚝, 타코마 모양 로그 추세)", "bg_mode": "",
                 "ground_L_m": "", "ground_b": "", "cv_rmse_log": round(p["CV_JH_RMSE_FOREST"], 4),
                 "cv_bias_log": round(p["CV_JH_BIAS_FOREST"], 4), "bg_mgkg": "", "q_by_group": "", "gamma_forest": "",
                 "resid_sd_log": round(p["JH_RESID_SD"], 4), "area_gt25_ha": ""})
    out = plume.V2 / "source_model_compare.csv"
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    L, b, table = chosen
    with open(plume.V2 / "source_params.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["param_id", "value", "unit", "status", "note"])
        w.writerow(["GROUND_L_M", L, "m", "fitted", "낮은 배출원 거리 척도. 후보 50·100·200·400·800 중 묶음 교차검증으로 고름 (굴뚝+시설)"])
        w.writerow(["GROUND_B", b, "", "fitted", "낮은 배출원 감소 지수. 후보 1·2·3 중 묶음 교차검증으로 고름"])
        for t in table:
            w.writerow([f"CV_L{int(t['L'])}_B{int(t['b'])}", round(t["rmse_log"], 4), "log", "validation",
                        "굴뚝+시설 모형의 후보별 묶음 교차검증 RMSE"])
    print("saved", out)


if __name__ == "__main__":
    main()
