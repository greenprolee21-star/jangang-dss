"""타코마 실측으로 확산 모양(추세식·베리오그램)을 맞추고, 장항에 옮겨 검증한다.

입력: data/external/ (scripts/fetch_analog_data.py로 받은 원자료, git 제외)
출력: data/v2/plume_params.csv (맞춘 계수), data/v2/wind_rose.csv (두 부지 바람 빈도), 화면에 검증 결과

python scripts/fit_plume.py
"""
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lib import field, hydro, plume  # noqa: E402

EXT = ROOT / "data" / "external"
# 타코마 제련소 위치: 워싱턴주 생태부 정화 부지 기록(Tacoma Smelter Site)의 위경도
TACOMA_SRC = (47.29906, -122.51022)
# 굴착 구획의 하한: 워싱턴주 생태부 마당 정화 조치기준 비소 100 ppm (EPA 연구구역 기준 230 ppm보다 낮은 쪽)
CENSOR_MGKG = 100.0
MAX_R_M = 8000          # 굴뚝에서 8 km 안의 구획만 쓴다 (주소 오류로 멀리 찍힌 구획 제외)
R0_GRID = [100, 200, 300, 500, 700, 1000, 1500]
VARIO_N, VARIO_MAX_LAG = 4000, 2000.0
SEED = 0


def tacoma_table():
    t = pd.read_csv(EXT / "tacoma_subunits.csv")
    e = pd.read_csv(EXT / "tacoma_excavated.csv")
    d = pd.concat([t.assign(cens=False, z=np.log(t["as_mgkg"])),
                   e.assign(cens=True, z=math.log(CENSOR_MGKG))], ignore_index=True)
    x, y, r, th = plume.polar(d["lat"], d["lon"], *TACOMA_SRC)
    d["x"], d["y"], d["r"], d["th"] = x, y, r, th
    return d[d["r"] < MAX_R_M].reset_index(drop=True)


def design(d, rose, r0):
    return np.c_[np.ones(len(d)), np.log(d["r"] + r0), np.log(plume.dir_weight(rose, d["th"]))]


def main():
    rose_t = plume.wind_rose(pd.read_csv(EXT / "wind_tacoma.csv")["dir_from_deg"])
    rose_j = plume.wind_rose(pd.read_csv(EXT / "wind_janghang.csv")["dir_from_deg"])
    d = tacoma_table()
    z, c = d["z"].to_numpy(), d["cens"].to_numpy()
    print(f"타코마 구획 {len(d)}개 (측정 {(~c).sum()}, 굴착=하한 {c.sum()})")

    # 1) 근거리 완충 r0는 우도가 가장 큰 값으로 고른다
    fits = {r0: plume.fit_tobit(design(d, rose_t, r0), z, c) for r0 in R0_GRID}
    for r0, (b, s, nll) in fits.items():
        print(f"  r0={r0:>5} m  b={b[1]:.3f}  β={b[2]:.3f}  σ={s:.3f}  -logL={nll:.1f}")
    r0 = min(fits, key=lambda k: fits[k][2])
    coef, sigma, _ = fits[r0]

    # 2) 잔차 베리오그램 (측정 구획만, 무작위 4,000개)
    rng = np.random.default_rng(SEED)
    meas = d[~d["cens"]].reset_index(drop=True)
    resid = meas["z"].to_numpy() - design(meas, rose_t, r0) @ coef
    pick = rng.choice(len(meas), size=min(VARIO_N, len(meas)), replace=False)
    h, g, n = plume.empirical_variogram(meas["x"].to_numpy()[pick], meas["y"].to_numpy()[pick], resid[pick], VARIO_MAX_LAG)
    nug, psill, rng_m = plume.fit_variogram(h, g, n)
    print(f"베리오그램: 너깃 {nug:.3f}, 부분문턱 {psill:.3f}, 상관거리 {rng_m:.0f} m")

    p = {"DECAY_B": coef[1], "R0_M": r0, "WIND_BETA": coef[2], "VARIO_NUGGET": nug, "VARIO_PSILL": psill,
         "VARIO_RANGE_M": rng_m}

    # 3) 타코마 안에서 검증: 500 m 블록 단위로 20%를 떼어 예측 (추세만 / 추세+크리깅)
    blk = (np.floor(meas["x"] / 500).astype(int) * 1000 + np.floor(meas["y"] / 500).astype(int)).to_numpy()
    ub = np.unique(blk)
    test_b = set(rng.choice(ub, size=len(ub) // 5, replace=False))
    te = np.array([b in test_b for b in blk])
    tr_idx = rng.choice(np.where(~te)[0], size=3000, replace=False)
    te_idx = rng.choice(np.where(te)[0], size=min(1500, te.sum()), replace=False)
    t_pred = design(meas, rose_t, r0) @ coef
    xs, ys = meas["x"].to_numpy(), meas["y"].to_numpy()
    kr, _ = plume.krige(xs[tr_idx], ys[tr_idx], resid[tr_idx], xs[te_idx], ys[te_idx], p, known_mean=0.0)
    zt = meas["z"].to_numpy()[te_idx]
    rm_mean = float(np.sqrt(np.mean((meas["z"].to_numpy()[tr_idx].mean() - zt) ** 2)))
    rm_trend = float(np.sqrt(np.mean((t_pred[te_idx] - zt) ** 2)))
    rm_rk = float(np.sqrt(np.mean((t_pred[te_idx] + kr - zt) ** 2)))
    print(f"타코마 블록 검증 RMSE(log): 평균만 {rm_mean:.3f} / 추세 {rm_trend:.3f} / 추세+크리깅 {rm_rk:.3f}")

    # 4) 장항 적용: 농도 수준을 매입구역 표토 평균에 맞추고, 14점으로 검증
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    m = plume.load_measured()
    stack = plume.stack_janghang()
    target = float(pd.read_csv(ROOT / "data" / "model_params.csv").set_index("param_id").loc["CAL_AS_MEAN", "value"])
    level = plume.calibrate_level(lats, lons, land, m, p, rose_j, stack, target, plume.CAL_RADIUS_M)
    level_pts = plume.level_from_points(m, p, rose_j, stack)
    cv = plume.loocv(m, p, rose_j, stack, level)
    cv_pts = plume.loocv(m, p, rose_j, stack, None)
    LON, LAT = np.meshgrid(lons, lats)
    _, _, rr, _ = plume.polar(LAT, LON, *stack)
    near = land & (rr <= plume.CAL_RADIUS_M)
    pr_pts = plume.predict_grid(lats, lons, land, m, p, rose_j, stack, level_pts)
    am_pts = plume.area_mean(pr_pts["mu"], pr_pts["sd"], near)
    print(f"장항 농도 수준: 조사 평균 기준 {level:.3f}, 14점 기준 {level_pts:.3f} "
          f"(차이 ×{math.exp(level_pts - level):.2f}), 타코마 {coef[0]:.3f}")
    print(f"  14점 기준 지도의 굴뚝 1.5 km 안 평균 {am_pts['mean_mgkg']:.1f} mg/kg (조사 평균 {target})")
    for tag, c_ in (("조사 평균 기준", cv), ("14점 기준", cv_pts)):
        for k, name in (("rk", "추세+크리깅"), ("trend", "추세만"), ("ok", "크리깅만")):
            print(f"  [{tag}] 14점 한 점 빼기 {name}: RMSE(log) {c_[k + '_rmse_log']:.3f}, "
                  f"치우침 {c_[k + '_bias_log']:+.3f}, 중앙 오차 ×{c_[k + '_median_factor']:.2f}")

    rows = [
        ("DECAY_B", coef[1], "log 기울기", "fitted", "log(농도)의 log(거리+r0) 기울기. 거리 2배 → 농도 × 2^b"),
        ("R0_M", r0, "m", "fitted", f"근거리 완충 거리. 후보 {R0_GRID} 중 우도 최대"),
        ("WIND_BETA", coef[2], "log 기울기", "fitted", "바람 상대 빈도의 log 기울기"),
        ("TACOMA_INTERCEPT", coef[0], "log mg/kg", "fitted", "타코마 절편 (장항에는 쓰지 않고 장항 실측으로 다시 맞춤)"),
        ("RESID_SD", sigma, "log", "fitted", "추세 잔차 표준편차 (중도절단 회귀)"),
        ("VARIO_NUGGET", nug, "log²", "fitted", "잔차 베리오그램 너깃 (구면 모형)"),
        ("VARIO_PSILL", psill, "log²", "fitted", "잔차 베리오그램 부분문턱"),
        ("VARIO_RANGE_M", rng_m, "m", "fitted", "잔차 베리오그램 상관거리"),
        ("N_MEASURED", int((~c).sum()), "개", "data", "타코마 측정 구획 수 (굴뚝 8 km 안)"),
        ("N_CENSORED", int(c.sum()), "개", "data", f"굴착 구획 수: 하한 {CENSOR_MGKG:.0f} mg/kg로 사용"),
        ("CV_TACOMA_RMSE_MEAN", rm_mean, "log", "validation", "타코마 블록 검증: 평균값 하나로 예측"),
        ("CV_TACOMA_RMSE_TREND", rm_trend, "log", "validation", "타코마 블록 검증: 추세식"),
        ("CV_TACOMA_RMSE_RK", rm_rk, "log", "validation", "타코마 블록 검증: 추세+크리깅"),
        ("JH_LEVEL_SURVEY", level, "log mg/kg", "validation", "참고: 조사 평균 기준 수준 (앱은 매번 다시 계산)"),
        ("JH_LEVEL_POINTS", level_pts, "log mg/kg", "validation", "참고: 14점 기준 수준 (앱은 매번 다시 계산)"),
        ("JH_POINTS_MEAN_1500M", am_pts["mean_mgkg"], "mg/kg", "validation", "14점 기준 지도의 굴뚝 1.5 km 안 평균"),
        ("CV_JH_SURVEY_RMSE_RK", cv["rk_rmse_log"], "log", "validation", "조사 평균 기준, 14점 한 점 빼기: 수준+추세+크리깅"),
        ("CV_JH_SURVEY_BIAS_RK", cv["rk_bias_log"], "log", "validation", "같은 검증의 평균 치우침 (음수 = 모형이 실측보다 낮음)"),
        ("CV_JH_POINTS_RMSE_RK", cv_pts["rk_rmse_log"], "log", "validation", "14점 기준, 한 점 빼기: 수준+추세+크리깅"),
        ("CV_JH_POINTS_BIAS_RK", cv_pts["rk_bias_log"], "log", "validation", "같은 검증의 평균 치우침"),
        ("CV_JH_POINTS_RMSE_TREND", cv_pts["trend_rmse_log"], "log", "validation", "14점 기준: 수준+추세만"),
        ("CV_JH_RMSE_OK", cv["ok_rmse_log"], "log", "validation", "비교: 추세 없이 정규 크리깅만 (14점)"),
    ]
    pd.DataFrame(rows, columns=["param_id", "value", "unit", "status", "note"]).to_csv(
        ROOT / "data" / "v2" / "plume_params.csv", index=False, float_format="%.6g")
    pd.concat([pd.DataFrame({"site": s, "to_deg": np.arange(0, 360, 10), "rel_freq": np.round(r, 4)})
               for s, r in (("tacoma", rose_t), ("janghang", rose_j))]).to_csv(
        ROOT / "data" / "v2" / "wind_rose.csv", index=False)
    print("저장: data/v2/plume_params.csv, data/v2/wind_rose.csv")


if __name__ == "__main__":
    main()
