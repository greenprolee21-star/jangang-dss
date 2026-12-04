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


def block_split(d: pd.DataFrame, size_m: float = 500.0, frac: float = 0.2, seed: int = SEED):
    """측정·굴착(중도절단) 구획 모두를 같은 500 m 블록에 넣고, 블록의 frac를 검증용으로 뗀다 → (검증 여부, 블록 번호)."""
    blk = (np.floor(d["x"] / size_m).astype(int) * 100000 + np.floor(d["y"] / size_m).astype(int)).to_numpy()
    ub = np.unique(blk)
    rng = np.random.default_rng(seed)
    test_b = set(rng.choice(ub, size=int(len(ub) * frac), replace=False))
    return np.array([b in test_b for b in blk]), blk


def tacoma_block_cv(d: pd.DataFrame, rose, seed: int = SEED, n_train: int = 3000, n_test: int = 1500) -> dict:
    """공간 블록 검증. r0 후보 선택·중도절단 추세 적합·잔차 베리오그램을 모두 훈련 블록만으로 하고, 검증 블록의 측정 구획은
    예측 평가에만 쓴다 (검증 자료의 농도를 바꿔도 훈련 계수는 그대로)."""
    te, blk = block_split(d, seed=seed)
    tr = d[~te].reset_index(drop=True)
    fits = {r0: plume.fit_tobit(design(tr, rose, r0), tr["z"].to_numpy(), tr["cens"].to_numpy()) for r0 in R0_GRID}
    r0 = min(fits, key=lambda k: fits[k][2])
    coef = fits[r0][0]
    rng = np.random.default_rng(seed)
    trm = tr[~tr["cens"]].reset_index(drop=True)                       # 훈련 블록의 측정 구획
    tem = d[te & ~d["cens"].to_numpy()].reset_index(drop=True)          # 검증 블록의 측정 구획 (평가만)
    res_tr = trm["z"].to_numpy() - design(trm, rose, r0) @ coef
    pick = rng.choice(len(trm), size=min(VARIO_N, len(trm)), replace=False)
    h, g, n = plume.empirical_variogram(trm["x"].to_numpy()[pick], trm["y"].to_numpy()[pick], res_tr[pick], VARIO_MAX_LAG)
    nug, psill, rng_m = plume.fit_variogram(h, g, n)
    tr_idx = rng.choice(len(trm), size=min(n_train, len(trm)), replace=False)
    te_idx = rng.choice(len(tem), size=min(n_test, len(tem)), replace=False)
    kr, _ = plume.krige(trm["x"].to_numpy()[tr_idx], trm["y"].to_numpy()[tr_idx], res_tr[tr_idx],
                        tem["x"].to_numpy()[te_idx], tem["y"].to_numpy()[te_idx],
                        {"VARIO_NUGGET": nug, "VARIO_PSILL": psill, "VARIO_RANGE_M": rng_m}, known_mean=0.0)
    zt = tem["z"].to_numpy()[te_idx]
    t_pred = design(tem, rose, r0) @ coef
    t_pred = t_pred[te_idx]
    return {"r0": r0, "coef": coef, "vario": (nug, psill, rng_m), "train_blocks": set(blk[~te]), "test_blocks": set(blk[te]),
            "rmse_mean": float(np.sqrt(np.mean((trm["z"].to_numpy()[tr_idx].mean() - zt) ** 2))),
            "rmse_trend": float(np.sqrt(np.mean((t_pred - zt) ** 2))),
            "rmse_rk": float(np.sqrt(np.mean((t_pred + kr - zt) ** 2)))}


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

    # 3) 타코마 안에서 검증: 500 m 블록 단위로 20%를 먼저 떼고, r0·추세·베리오그램은 나머지 블록만으로 다시 맞춰 예측
    #    (예전에는 전체 자료로 맞춘 계수로 검증 블록을 예측해 검증 누수가 있었다. 위 1)·2)의 전체 적합값은 배포용 계수다)
    cvt = tacoma_block_cv(d, rose_t)
    rm_mean, rm_trend, rm_rk = cvt["rmse_mean"], cvt["rmse_trend"], cvt["rmse_rk"]
    print(f"타코마 블록 검증 RMSE(log, 훈련 블록만으로 적합 r0={cvt['r0']}): 평균만 {rm_mean:.3f} / 추세 {rm_trend:.3f} / "
          f"추세+크리깅 {rm_rk:.3f}")

    # 4) 장항 적용: 실측 110점으로 농도 수준·숲 계수를 맞추고 묶음 교차검증
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    m = plume.load_measured()
    stack = plume.stack_janghang()
    f = plume.forest_fraction(lats, lons)
    f_pt = plume.point_forest(m, lats, lons, f)
    fit_f = plume.fit_janghang(m, f_pt, p, rose_j, stack, forest=True)
    fit_n = plume.fit_janghang(m, f_pt, p, rose_j, stack, forest=False)
    cv = plume.grouped_cv(m, f_pt, p, rose_j, stack)
    LON, LAT = np.meshgrid(lons, lats)
    _, _, rr, _ = plume.polar(LAT, LON, *stack)
    near = land & (rr <= plume.CAL_RADIUS_M)
    mp = plume.janghang_map(lats, lons, land, "forest")
    am = plume.area_mean(mp["mu"], mp["sd"], near)
    print(f"장항 (실측 {fit_f['n']}점): 수준 {fit_f['level']:.3f}, 숲 계수 γ {fit_f['gamma']:.3f} "
          f"(숲 100% ×{math.exp(fit_f['gamma']):.2f}), 잔차 sd {fit_f['resid_sd']:.3f} / 숲 미반영 sd {fit_n['resid_sd']:.3f}")
    print(f"  숲 반영 지도의 굴뚝 1.5 km 안 육지 평균 {am['mean_mgkg']:.1f} mg/kg")
    for k, name in (("trend", "수준+추세"), ("forest", "+숲"), ("forest_rk", "+숲+크리깅")):
        print(f"  묶음 교차검증 {name}: RMSE(log) {cv[k + '_rmse_log']:.3f} (지점 {cv[k + '_rmse_points']:.3f}, "
              f"구역 {cv[k + '_rmse_ou']:.3f}), 치우침 {cv[k + '_bias_log']:+.3f}")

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
        ("CV_TACOMA_RMSE_MEAN", rm_mean, "log", "validation", "타코마 블록 검증(훈련 블록만으로 적합): 평균값 하나로 예측"),
        ("CV_TACOMA_RMSE_TREND", rm_trend, "log", "validation", "타코마 블록 검증(훈련 블록만으로 적합): 추세식"),
        ("CV_TACOMA_RMSE_RK", rm_rk, "log", "validation", "타코마 블록 검증(훈련 블록만으로 적합): 추세+크리깅"),
        ("JH_N", fit_f["n"], "개", "data", "장항 실측 시료 수 (논문 지점 14 + 양경 2014 구역 96)"),
        ("JH_LEVEL", fit_f["level"], "log mg/kg", "fitted", "장항 농도 수준 (숲 반영). 앱은 매번 다시 계산"),
        ("JH_GAMMA_FOREST", fit_f["gamma"], "log", "fitted", "숲비율 계수: 숲 100% 칸은 exp(γ)배"),
        ("JH_RESID_SD", fit_f["resid_sd"], "log", "fitted", "장항 잔차 표준편차 (숲 반영). 지도 불확실성으로 쓴다"),
        ("JH_LEVEL_NOFOREST", fit_n["level"], "log mg/kg", "fitted", "비교: 숲 미반영 수준"),
        ("JH_RESID_SD_NOFOREST", fit_n["resid_sd"], "log", "fitted", "비교: 숲 미반영 잔차 표준편차"),
        ("JH_MEAN_1500M", am["mean_mgkg"], "mg/kg", "validation", "숲 반영 지도의 굴뚝 1.5 km 안 육지 평균"),
        ("CV_JH_GROUPS", cv["groups"], "개", "validation", "묶음 교차검증 묶음 수 (지점 14 + 구역 6)"),
        ("CV_JH_RMSE_TREND", cv["trend_rmse_log"], "log", "validation", "묶음 교차검증: 수준+추세 (숲 미반영)"),
        ("CV_JH_RMSE_FOREST", cv["forest_rmse_log"], "log", "validation", "묶음 교차검증: +숲 (기본 지도)"),
        ("CV_JH_RMSE_FOREST_RK", cv["forest_rk_rmse_log"], "log", "validation", "묶음 교차검증: +숲+잔차 크리깅 (지도에 안 씀)"),
        ("CV_JH_RMSE_POINTS_TREND", cv["trend_rmse_points"], "log", "validation", "같은 검증, 논문 지점 14점만: 숲 미반영"),
        ("CV_JH_RMSE_POINTS_FOREST", cv["forest_rmse_points"], "log", "validation", "같은 검증, 논문 지점 14점만: +숲"),
        ("CV_JH_BIAS_FOREST", cv["forest_bias_log"], "log", "validation", "+숲 모형의 평균 치우침 (양수 = 모형이 실측보다 높음)"),
    ]
    pd.DataFrame(rows, columns=["param_id", "value", "unit", "status", "note"]).to_csv(
        ROOT / "data" / "v2" / "plume_params.csv", index=False, float_format="%.6g")
    pd.concat([pd.DataFrame({"site": s, "to_deg": np.arange(0, 360, 10), "rel_freq": np.round(r, 4)})
               for s, r in (("tacoma", rose_t), ("janghang", rose_j))]).to_csv(
        ROOT / "data" / "v2" / "wind_rose.csv", index=False)
    print("저장: data/v2/plume_params.csv, data/v2/wind_rose.csv")


if __name__ == "__main__":
    main()
