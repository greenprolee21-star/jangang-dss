"""비교 부지 학습형 비소 지도 (회귀).

장항에는 지점별 공개 실측이 많지 않아, 거리·바람에 따른 '모양'은 실측이 촘촘한 비교 부지에서 배운다.
  1) 타코마 ASARCO 구리제련소 주변 실측 구획(약 2만 개)으로 아래 추세식의 기울기를 맞춘다.
       log(농도) = a + b·log(굴뚝 거리 + r0) + β·log(그 방향으로 바람이 부는 상대 빈도)
     이미 굴착한 구획은 '조치기준 이상이었다'는 하한으로 넣는다(중도절단 회귀, Tobit).
     추세를 빼고 남은 차이(잔차)가 거리에 따라 얼마나 닮았는지(베리오그램)도 타코마에서 배운다.
  2) 장항에는 b·r0·β를 그대로 옮기고 바람 빈도만 장항 바람으로 바꾼다. 장항 실측 110점
     (우상덕 외 2010 8점, 안진성 외 2017 6점, 양경 외 2014 매입구역 6개 구역 96점)으로
     농도 수준(절편)과 숲 계수 γ를 맞춘다:  log C = 수준 + 추세 + γ·숲비율
     숲비율은 ESA WorldCover 2021 수목 칸의 비율이다. 숲은 먼지를 붙잡고 흙을 갈아엎지 않아 높게 나온다
     (양경 외 2014: 송림숲 구역 평균 85.9, 논·밭 구역 34.1 mg/kg).
  3) 장항 실측 잔차의 크리깅은 묶음 교차검증에서 오차를 줄이지 못해 지도에 더하지 않는다 (grouped_cv).
결과는 실측 지도가 아니라 '실측 110점에 맞춘 추정 지도'다. 수치는 모두 이 코드가 계산한다.
"""
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import curve_fit, minimize
from scipy.stats import norm

ROOT = Path(__file__).resolve().parent.parent
V2 = ROOT / "data" / "v2"
M_PER_DEG = 111320.0
# 요약 지표용 반경: 굴뚝 1.5 km (양경 외 2014 매입구역 범위)
CAL_RADIUS_M = 1500


def stack_janghang() -> tuple[float, float]:
    """장항 굴뚝(전망산) 위치 (위도, 경도). OpenStreetMap 값 (data/reference_features.geojson)."""
    gj = json.loads((ROOT / "data" / "reference_features.geojson").read_text(encoding="utf-8"))
    lon, lat = next(f for f in gj["features"] if "굴뚝" in f["properties"]["name"])["geometry"]["coordinates"]
    return lat, lon


def load_gcps() -> pd.DataFrame:
    """논문 지점도의 기준점 (그림 픽셀 ↔ 굴뚝 기준 동·북 거리 m). data/v2/figure_gcps.csv"""
    return pd.read_csv(V2 / "figure_gcps.csv")


def fit_georef(g: pd.DataFrame) -> dict:
    """기준점으로 닮음 변환(축척·회전·이동, 계수 4개)을 최소제곱으로 맞춘다. 그림 y축은 아래로 커진다.
    복소수로 쓰면 (동 + i·북) = a·(x − i·y) + b. 반환: a, b, 축척(m/px), 회전(°), 기준점별 잔차(m), 하나 빼기 잔차(m)"""
    zu = g["fig_x_px"].to_numpy() - 1j * g["fig_y_px"].to_numpy()
    zm = g["east_m"].to_numpy() + 1j * g["north_m"].to_numpy()

    def solve(u, v):
        sol, *_ = np.linalg.lstsq(np.column_stack([u, np.ones(len(u))]), v, rcond=None)
        return sol

    a, b = solve(zu, zm)
    resid = np.abs(a * zu + b - zm)
    loo = np.array([abs(np.dot(solve(np.delete(zu, i), np.delete(zm, i)), [zu[i], 1]) - zm[i])
                    for i in range(len(zu))]) if len(zu) >= 3 else np.full(len(zu), np.nan)
    return {"a": a, "b": b, "m_per_px": float(abs(a)), "rotation_deg": float(np.degrees(np.angle(a))),
            "resid_m": resid, "loo_m": loo, "n": len(zu)}


def _to_latlon(m: pd.DataFrame) -> pd.DataFrame:
    """논문 지점도 픽셀 → 위경도.
    - 기준점 여러 개가 있는 그림(figure_gcps.csv의 source_id): 닮음 변환으로 굴뚝 기준 m를 구해 옮긴다 (2026-11-26)
    - 없는 그림(양경 2014 구역 등): 축척 막대로 m로 바꿔 기준점(굴뚝·제련소)에서 옮긴다.
      그림 y축은 아래로 커지므로 북쪽 거리 = (기준 y − 지점 y) × 축척."""
    dx = (m["fig_x_px"] - m["ref_x_px"]) * m["m_per_px"]
    dy = (m["ref_y_px"] - m["fig_y_px"]) * m["m_per_px"]
    m["lat"] = m["ref_lat"] + dy / M_PER_DEG
    m["lon"] = m["ref_lon"] + dx / (M_PER_DEG * np.cos(np.radians(m["ref_lat"])))
    m["georef"] = "scale_bar"
    gcps = load_gcps()
    s_lat, s_lon = stack_janghang()
    for sid, g in gcps.groupby("source_id"):
        sel = m["source_id"] == sid
        if not sel.any():
            continue
        t = fit_georef(g)
        z = t["a"] * (m.loc[sel, "fig_x_px"].to_numpy() - 1j * m.loc[sel, "fig_y_px"].to_numpy()) + t["b"]
        m.loc[sel, "lat"] = s_lat + z.imag / M_PER_DEG
        m.loc[sel, "lon"] = s_lon + z.real / (M_PER_DEG * np.cos(np.radians(s_lat)))
        m.loc[sel, "georef"] = f"gcp{t['n']}"
    return m


def load_measured(include_ou: bool = True) -> pd.DataFrame:
    """장항 실측. 논문 지점 14점(janghang_measured_as.csv)과 양경 외 2014 구역 시료 96점
    (janghang_yang2014_as.csv: 값은 Fig.3 막대, 위치는 Fig.1 구역 중심 — 구역 안 개별 위치는 미상).
    ou 열: 구역 시료면 'OU1'~'OU6', 지점 시료면 NaN."""
    a = pd.read_csv(V2 / "janghang_measured_as.csv")
    a["ou"] = np.nan
    if include_ou:
        b = pd.read_csv(V2 / "janghang_yang2014_as.csv")
        a = pd.concat([a, b[[c for c in b.columns if c not in ("bar_x_px", "note")]]], ignore_index=True)
    return _to_latlon(a)


def load_params() -> dict:
    p = pd.read_csv(V2 / "plume_params.csv")
    return dict(zip(p["param_id"], p["value"].astype(float)))


def load_rose(site: str) -> np.ndarray:
    r = pd.read_csv(V2 / "wind_rose.csv")
    return r[r["site"] == site].sort_values("to_deg")["rel_freq"].to_numpy()


def wind_rose(dir_from_deg: np.ndarray, nbins: int = 36) -> np.ndarray:
    """바람이 '불어 가는' 방향별 상대 빈도 (평균 1). 이웃 칸과 1:2:1로 한 번 평활."""
    to = (np.asarray(dir_from_deg) + 180) % 360
    h, _ = np.histogram(to, bins=nbins, range=(0, 360))
    h = h / h.mean()
    return np.convolve(np.r_[h[-1], h, h[0]], [0.25, 0.5, 0.25], "valid")


def dir_weight(rose: np.ndarray, to_deg) -> np.ndarray:
    width = 360 / len(rose)
    return rose[((np.asarray(to_deg) % 360) // width).astype(int)]


def polar(lat, lon, src_lat: float, src_lon: float):
    """굴뚝 기준 평면 좌표(m)와 거리, 방위(북=0°, 시계방향)."""
    x = (np.asarray(lon) - src_lon) * M_PER_DEG * math.cos(math.radians(src_lat))
    y = (np.asarray(lat) - src_lat) * M_PER_DEG
    return x, y, np.hypot(x, y), np.degrees(np.arctan2(x, y)) % 360


def trend(r, w, p: dict) -> np.ndarray:
    """절편을 뺀 추세 (log mg/kg). 절편은 부지마다 다르므로 실측으로 맞춘다."""
    return p["DECAY_B"] * np.log(np.asarray(r) + p["R0_M"]) + p["WIND_BETA"] * np.log(w)


def fit_tobit(X: np.ndarray, z: np.ndarray, censored: np.ndarray):
    """중도절단 정규 회귀. censored=True인 행은 'z 이상'이라는 정보만 쓴다. 반환: (계수, 잔차 표준편차, 음의 로그우도)"""
    def nll(q):
        b, s = q[:-1], math.exp(q[-1])
        m = X @ b
        return -(norm.logpdf(z[~censored], m[~censored], s).sum() + norm.logsf(z[censored], m[censored], s).sum())
    b0 = np.linalg.lstsq(X[~censored], z[~censored], rcond=None)[0]
    res = minimize(nll, np.r_[b0, math.log(z[~censored].std())], method="L-BFGS-B")
    return res.x[:-1], math.exp(res.x[-1]), float(res.fun)


def spherical(h, nugget, psill, rng):
    h = np.asarray(h, float)
    s = np.where(h < rng, 1.5 * h / rng - 0.5 * (h / rng) ** 3, 1.0)
    return nugget + psill * s


def empirical_variogram(x, y, v, max_lag: float, nbins: int = 20):
    """반분산: 거리 구간별 0.5 × (값 차이)² 평균. 반환: (구간 중심, 반분산, 쌍 수)"""
    dx, dy = x[:, None] - x[None, :], y[:, None] - y[None, :]
    iu = np.triu_indices(len(x), 1)
    h = np.hypot(dx, dy)[iu]
    g = 0.5 * (v[:, None] - v[None, :])[iu] ** 2
    edges = np.linspace(0, max_lag, nbins + 1)
    idx = np.digitize(h, edges) - 1
    ok = (idx >= 0) & (idx < nbins)
    n = np.bincount(idx[ok], minlength=nbins)
    gs = np.bincount(idx[ok], weights=g[ok], minlength=nbins)
    keep = n > 0
    return ((edges[:-1] + edges[1:]) / 2)[keep], (gs[keep] / n[keep]), n[keep]


def fit_variogram(h, g, n):
    """구면 모형을 쌍 수 가중 최소제곱으로 맞춘다. 반환: (너깃, 부분문턱, 상관거리 m)"""
    p0 = [g[0], max(g[-1] - g[0], 1e-3), h[len(h) // 2]]
    q, _ = curve_fit(spherical, h, g, p0=p0, sigma=1 / np.sqrt(n), bounds=([0, 0, 10], [np.inf, np.inf, h[-1] * 3]))
    return tuple(float(v) for v in q)


def cov(h, p: dict) -> np.ndarray:
    """공분산 = 전체 문턱 − 베리오그램. 너깃은 거리 0(같은 시료)에서만 더해진다(측정·미세 변동)."""
    h = np.asarray(h, float)
    c = p["VARIO_PSILL"] - (spherical(h, 0.0, p["VARIO_PSILL"], p["VARIO_RANGE_M"]))
    return c + np.where(h < 1e-9, p["VARIO_NUGGET"], 0.0)


def krige(xs, ys, v, xt, yt, p: dict, known_mean: float | None = None):
    """크리깅 예측과 분산. known_mean이 있으면 단순 크리깅(평균을 아는 경우), 없으면 정규 크리깅.
    너깃을 측정 잡음으로 다뤄 가까운 두 시료 값이 달라도 식이 깨지지 않는다(PyKrige는 정확 보간이라
    20 m 안에 몰린 장항 송림숲 시료에서 가중치가 발산했다). 분산은 '새 시료 하나'의 분산(너깃 포함)이다."""
    xs, ys, v = (np.asarray(a, float) for a in (xs, ys, v))
    xt, yt = np.asarray(xt, float).ravel(), np.asarray(yt, float).ravel()
    n = len(v)
    # 너깃은 '같은 시료'(대각선)에만 더한다. 위치가 같은 서로 다른 시료(양경 2014 구역 대표 위치)는
    # 공간 상관 부분만 공유하므로 행렬이 특이해지지 않는다.
    hs = np.hypot(xs[:, None] - xs[None, :], ys[:, None] - ys[None, :])
    K = p["VARIO_PSILL"] - spherical(hs, 0.0, p["VARIO_PSILL"], p["VARIO_RANGE_M"]) + p["VARIO_NUGGET"] * np.eye(n)
    hk = np.hypot(xs[:, None] - xt[None, :], ys[:, None] - yt[None, :])
    k = p["VARIO_PSILL"] - spherical(hk, 0.0, p["VARIO_PSILL"], p["VARIO_RANGE_M"])
    total = p["VARIO_PSILL"] + p["VARIO_NUGGET"]
    if known_mean is not None:
        w = np.linalg.solve(K, k)
        pred = known_mean + w.T @ (v - known_mean)
        var = total - np.sum(w * k, axis=0)
    else:
        A = np.ones((n + 1, n + 1))
        A[:n, :n], A[n, n] = K, 0.0
        b = np.vstack([k, np.ones((1, k.shape[1]))])
        sol = np.linalg.solve(A, b)
        w, mu_l = sol[:n], sol[n]
        pred = w.T @ v
        var = total - np.sum(w * k, axis=0) - mu_l
    return pred, np.maximum(var, 1e-9)


def _grid_xy(lats, lons, stack):
    LON, LAT = np.meshgrid(lons, lats)
    return polar(LAT, LON, *stack)


# ---------------- 장항 적용: 실측 110점 + 숲 비율 ----------------
FOREST_WINDOW = 5          # 숲 비율을 구하는 창 (격자 5칸 ≈ 45 m). 1·3·9칸으로 바꿔도 검증 오차 차이 0.01 이내
OU_RADIUS_M = 70           # 양경 2014 구역(약 150 m 사각형)의 대표 반경: 구역 시료의 숲 비율은 이 원 안 평균


def load_landcover() -> dict:
    """ESA WorldCover 2021 분류 격자 (scripts/fetch_landcover.py가 분석 격자에 맞춰 저장)."""
    d = np.load(V2 / "landcover_grid.npz")
    return {"classes": d["classes"], "lats": d["lats"], "lons": d["lons"]}


def forest_fraction(lats, lons) -> np.ndarray:
    """격자 칸마다 주변(FOREST_WINDOW칸 정사각형) 중 수목(WorldCover 10) 비율 0~1."""
    from scipy.ndimage import uniform_filter
    lc = load_landcover()
    assert lc["classes"].shape == (len(lats), len(lons)), "토지피복 격자가 분석 격자와 다르다: fetch_landcover.py를 다시 실행"
    return uniform_filter((lc["classes"] == 10).astype(float), size=FOREST_WINDOW, mode="nearest")


def point_forest(m: pd.DataFrame, lats, lons, f: np.ndarray) -> np.ndarray:
    """시료마다 숲 비율. 위치를 아는 시료는 가장 가까운 칸, 양경 2014 구역 시료는 구역 대표 원 안 평균
    (구역 안 개별 위치를 모르므로 구역 전체의 기대값을 쓴다)."""
    lats, lons = np.asarray(lats), np.asarray(lons)
    LON, LAT = np.meshgrid(lons, lats)
    out = np.empty(len(m))
    for i, r in enumerate(m.itertuples()):
        if isinstance(r.ou, str):
            _, _, d, _ = polar(LAT, LON, r.lat, r.lon)
            out[i] = f[d <= OU_RADIUS_M].mean()
        else:
            out[i] = f[np.abs(lats - r.lat).argmin(), np.abs(lons - r.lon).argmin()]
    return out


def design_janghang(m: pd.DataFrame, f_pt: np.ndarray, p: dict, rose: np.ndarray, stack, forest: bool):
    """장항 회귀의 (설명변수 행렬, 고정 추세, 목표값). 거리·바람 기울기는 타코마 값을 고정해 옮기고,
    장항 실측으로는 절편(농도 수준)과 숲 계수만 맞춘다."""
    _, _, r, th = polar(m["lat"], m["lon"], *stack)
    T = trend(r, dir_weight(rose, th), p)
    X = np.column_stack([np.ones(len(m))] + ([f_pt] if forest else []))
    return X, T, np.log(m["as_mgkg"].to_numpy())


def fit_janghang(m, f_pt, p, rose, stack, forest: bool = True) -> dict:
    """최소제곱: log C − 추세 = 수준 + γ·숲비율. 반환: level, gamma, resid_sd, n"""
    X, T, z = design_janghang(m, f_pt, p, rose, stack, forest)
    c, *_ = np.linalg.lstsq(X, z - T, rcond=None)
    res = z - T - X @ c
    return {"level": float(c[0]), "gamma": float(c[1]) if forest else 0.0,
            "resid_sd": float(np.sqrt(np.sum(res ** 2) / (len(z) - X.shape[1]))), "n": len(z)}


# 화면에서 고르는 지도. 둘 다 같은 실측 110점에 맞춘다 (docs/DATA_PROVENANCE.md 3.4)
MAP_BASES = {"forest": "실측 110점 + 숲 비율 (기본)", "noforest": "실측 110점, 숲 미반영 (비교용)"}


def janghang_map(lats, lons, land, basis: str = "forest") -> dict:
    """장항 비소 추정 지도. log 농도 = 수준 + 타코마 추세(거리·바람) + γ·숲비율.
    sd는 장항 실측에 맞춘 잔차 표준편차(칸마다 같음). 반환: mu, sd(log), conc(중앙값 mg/kg), fit, forest 등."""
    if basis not in MAP_BASES:
        raise ValueError(basis)
    p, m, rose, stack = load_params(), load_measured(), load_rose("janghang"), stack_janghang()
    f = forest_fraction(lats, lons)
    fit = fit_janghang(m, point_forest(m, lats, lons, f), p, rose, stack, forest=basis == "forest")
    _, _, r, th = _grid_xy(lats, lons, stack)
    mu = fit["level"] + trend(r, dir_weight(rose, th), p) + fit["gamma"] * f
    sd = np.full(mu.shape, fit["resid_sd"])
    mu[~land], sd[~land] = np.nan, np.nan
    return {"mu": mu, "sd": sd, "conc": np.exp(mu), "fit": fit, "forest": f, "basis": basis,
            "measured": m, "stack": stack}


def grouped_cv(m: pd.DataFrame, f_pt: np.ndarray, p: dict, rose: np.ndarray, stack) -> dict:
    """묶음 단위로 빼고 맞춰 예측하는 교차검증. 묶음 = 논문 지점 하나, 또는 양경 2014 구역 하나(16점 통째로).
    모형: trend(수준+추세), forest(+숲), forest_rk(+숲+잔차 단순 크리깅). 반환: 모형별 RMSE(log)·치우침, 출처별 RMSE"""
    x, y, _, _ = polar(m["lat"], m["lon"], *stack)
    grp = np.where(m["ou"].apply(lambda v: isinstance(v, str)), m["ou"], m["point_id"])
    is_ou = m["ou"].apply(lambda v: isinstance(v, str)).to_numpy()
    err = {k: np.empty(len(m)) for k in ("trend", "forest", "forest_rk")}
    for g in np.unique(grp):
        te, tr = grp == g, grp != g
        for k, forest in (("trend", False), ("forest", True)):
            X, T, z = design_janghang(m, f_pt, p, rose, stack, forest)
            c, *_ = np.linalg.lstsq(X[tr], z[tr] - T[tr], rcond=None)
            err[k][te] = (T + X @ c)[te] - z[te]
            if forest:
                res = z[tr] - (T + X @ c)[tr]
                kr, _ = krige(x[tr], y[tr], res, x[te], y[te], p, known_mean=0.0)
                err["forest_rk"][te] = err[k][te] + kr
    out = {"n": len(m), "groups": int(len(np.unique(grp)))}
    for k, e in err.items():
        out[f"{k}_rmse_log"] = float(np.sqrt(np.mean(e ** 2)))
        out[f"{k}_bias_log"] = float(np.mean(e))
        out[f"{k}_rmse_points"] = float(np.sqrt(np.mean(e[~is_ou] ** 2)))
        out[f"{k}_rmse_ou"] = float(np.sqrt(np.mean(e[is_ou] ** 2)))
    out["errors_forest"] = err["forest"].tolist()
    return out

def area_mean(mu: np.ndarray, sd: np.ndarray, mask: np.ndarray) -> dict:
    """영역 평균. 로그정규라 산술평균 = exp(mu + sd²/2)."""
    m = mask & ~np.isnan(mu)
    return {"mean_mgkg": float(np.mean(np.exp(mu[m] + sd[m] ** 2 / 2))),
            "median_mgkg": float(np.median(np.exp(mu[m]))), "cells": int(m.sum())}
