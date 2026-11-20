"""비교 부지 학습형 비소 지도 (회귀 크리깅).

장항에는 지점별 공개 실측이 14점뿐이라, 지도 전체의 '모양'은 실측이 촘촘한 비교 부지에서 배운다.
  1) 타코마 ASARCO 구리제련소 주변 실측 구획(약 2만 개)으로 아래 추세식의 기울기를 맞춘다.
       log(농도) = a + b·log(굴뚝 거리 + r0) + β·log(그 방향으로 바람이 부는 상대 빈도)
     이미 굴착한 구획은 '조치기준 이상이었다'는 하한으로 넣는다(중도절단 회귀, Tobit).
     추세를 빼고 남은 차이(잔차)가 거리에 따라 얼마나 닮았는지(베리오그램)도 타코마에서 배운다.
  2) 장항에는 b·r0·β·베리오그램을 그대로 쓰고, 바람 빈도만 장항 바람으로 바꾼다.
     농도 수준(절편)은 장항 매입구역 표토 96점 평균(양경 외 2014, 굴뚝 1.5 km 안 42.7 mg/kg)에 맞추고,
     지점 주변의 국지 차이는 장항 실측 14점의 잔차를 단순 크리깅해 더한다.
결과는 실측 지도가 아니라 '실측 14점에 맞춘 추정 지도'다. 수치는 모두 이 코드가 계산한다.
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
# 농도 수준 보정 영역: 굴뚝 반경 1.5 km (양경 외 2014 매입구역 조사 범위, scripts/make_field_data.py와 같음)
CAL_RADIUS_M = 1500


def stack_janghang() -> tuple[float, float]:
    """장항 굴뚝(전망산) 위치 (위도, 경도). OpenStreetMap 값 (data/reference_features.geojson)."""
    gj = json.loads((ROOT / "data" / "reference_features.geojson").read_text(encoding="utf-8"))
    lon, lat = next(f for f in gj["features"] if "굴뚝" in f["properties"]["name"])["geometry"]["coordinates"]
    return lat, lon


def load_measured() -> pd.DataFrame:
    """장항 실측 14점. 위치는 논문 지점도의 픽셀을 축척 막대로 m로 바꿔 기준점(굴뚝·제련소)에서 옮긴다.
    그림 y축은 아래로 커지므로 북쪽 거리 = (기준 y − 지점 y) × 축척."""
    m = pd.read_csv(V2 / "janghang_measured_as.csv")
    dx = (m["fig_x_px"] - m["ref_x_px"]) * m["m_per_px"]
    dy = (m["ref_y_px"] - m["fig_y_px"]) * m["m_per_px"]
    m["lat"] = m["ref_lat"] + dy / M_PER_DEG
    m["lon"] = m["ref_lon"] + dx / (M_PER_DEG * np.cos(np.radians(m["ref_lat"])))
    return m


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
    K = cov(np.hypot(xs[:, None] - xs[None, :], ys[:, None] - ys[None, :]), p)
    k = cov(np.hypot(xs[:, None] - xt[None, :], ys[:, None] - yt[None, :]), p)
    k[:, :] -= np.where(np.hypot(xs[:, None] - xt[None, :], ys[:, None] - yt[None, :]) < 1e-9, p["VARIO_NUGGET"], 0)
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


def predict_grid(lats, lons, land, measured: pd.DataFrame, p: dict, rose: np.ndarray, stack, level: float) -> dict:
    """장항 격자 예측 (log mg/kg). 농도 수준 level + 추세 + (실측 잔차의 단순 크리깅)."""
    xp, yp, r_pt, th_pt = polar(measured["lat"], measured["lon"], *stack)
    resid = np.log(measured["as_mgkg"].to_numpy()) - level - trend(r_pt, dir_weight(rose, th_pt), p)
    gx, gy, r, th = _grid_xy(lats, lons, stack)
    t = level + trend(r, dir_weight(rose, th), p)
    kr, var = krige(xp, yp, resid, gx, gy, p, known_mean=0.0)
    mu = t + kr.reshape(t.shape)
    sd = np.sqrt(var).reshape(t.shape)
    mu[~land], sd[~land] = np.nan, np.nan
    return {"mu": mu, "sd": sd, "trend": t, "resid": resid}


def calibrate_level(lats, lons, land, measured, p, rose, stack, target_mean: float, radius_m: float) -> float:
    """굴뚝 radius_m 안 육지의 예측 평균(산술)이 target_mean이 되는 농도 수준을 찾는다 (이분법)."""
    from scipy.optimize import brentq
    _, _, r, _ = _grid_xy(lats, lons, stack)
    mask = land & (r <= radius_m)

    def gap(level):
        pr = predict_grid(lats, lons, land, measured, p, rose, stack, level)
        return area_mean(pr["mu"], pr["sd"], mask)["mean_mgkg"] - target_mean
    return float(brentq(gap, -10, 30, xtol=1e-6))


def level_from_points(measured: pd.DataFrame, p: dict, rose: np.ndarray, stack) -> float:
    """농도 수준을 실측 14점에 맞춘다: 실측 log 농도 − 추세의 평균."""
    _, _, r, th = polar(measured["lat"], measured["lon"], *stack)
    return float(np.mean(np.log(measured["as_mgkg"].to_numpy()) - trend(r, dir_weight(rose, th), p)))


# 농도 수준(절편)을 무엇에 맞출지. 두 자료가 2.7배쯤 어긋나 화면에서 고르게 한다 (docs/DATA_PROVENANCE.md 3.4)
LEVEL_BASES = {"survey": "매입구역 조사 평균에 맞춤 (양경 외 2014, 96점)",
               "points": "논문 실측 14점에 맞춤 (숲 시료가 많아 높은 쪽)"}


def janghang_map(lats, lons, land, basis: str = "survey") -> dict:
    """장항 비소 추정 지도 한 벌. 반환 dict: mu, sd(log), conc(중앙값 mg/kg), level, measured 등."""
    p, m, rose, stack = load_params(), load_measured(), load_rose("janghang"), stack_janghang()
    if basis == "survey":
        target = float(pd.read_csv(ROOT / "data" / "model_params.csv").set_index("param_id").loc["CAL_AS_MEAN", "value"])
        level = calibrate_level(lats, lons, land, m, p, rose, stack, target, CAL_RADIUS_M)
    elif basis == "points":
        level = level_from_points(m, p, rose, stack)
    else:
        raise ValueError(basis)
    out = predict_grid(lats, lons, land, m, p, rose, stack, level)
    out.update(conc=np.exp(out["mu"]), level=level, basis=basis, measured=m, stack=stack)
    return out


def loocv(measured: pd.DataFrame, p: dict, rose: np.ndarray, stack, level: float | None) -> dict:
    """한 점씩 빼고 나머지로 예측해 실제값과 비교. level=None이면 수준도 남은 점들로 다시 맞춘다(points 기준).
    rk = 수준+추세+잔차 크리깅, trend = 수준+추세만, ok = 추세 없이 정규 크리깅만."""
    x, y, r, th = polar(measured["lat"], measured["lon"], *stack)
    z = np.log(measured["as_mgkg"].to_numpy())
    t0 = trend(r, dir_weight(rose, th), p)
    errs = {"rk": [], "trend": [], "ok": []}
    for i in range(len(z)):
        m = np.arange(len(z)) != i
        lv = float(np.mean(z[m] - t0[m])) if level is None else level
        t = lv + t0
        a, _ = krige(x[m], y[m], z[m] - t[m], x[i:i + 1], y[i:i + 1], p, known_mean=0.0)
        b, _ = krige(x[m], y[m], z[m], x[i:i + 1], y[i:i + 1], p)
        errs["rk"].append(t[i] + a[0] - z[i])
        errs["trend"].append(t[i] - z[i])
        errs["ok"].append(b[0] - z[i])
    out = {"n": len(z)}
    for k, e in errs.items():
        e = np.array(e)
        out[f"{k}_rmse_log"] = float(np.sqrt(np.mean(e ** 2)))
        out[f"{k}_bias_log"] = float(np.mean(e))
        out[f"{k}_median_factor"] = float(np.exp(np.median(np.abs(e))))
    out["errors_rk"] = [float(v) for v in errs["rk"]]
    return out


def area_mean(mu: np.ndarray, sd: np.ndarray, mask: np.ndarray) -> dict:
    """영역 평균. 로그정규라 산술평균 = exp(mu + sd²/2)."""
    m = mask & ~np.isnan(mu)
    return {"mean_mgkg": float(np.mean(np.exp(mu[m] + sd[m] ** 2 / 2))),
            "median_mgkg": float(np.median(np.exp(mu[m]))), "cells": int(m.sum())}
