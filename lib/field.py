"""전역 토양오염 지도: 시료 지점 → 정규 크리깅(로그 농도) → 전 영역 예측·불확실성·초과 확률·등고선.

수치는 크리깅 모형이 낸다. 시료가 없는 곳도 예측하되, 시료에서 멀수록 불확실성이 커지는 것을 함께 보여준다.
"""
import math
from pathlib import Path

import contourpy
import numpy as np
import pandas as pd
from pykrige.ok import OrdinaryKriging
from scipy.stats import norm

DATA = Path(__file__).resolve().parent.parent / "data"
SUBS = ["As", "Cd", "Pb", "Cu"]
CLASSES = [  # (상한 배수, 이름, RGBA)
    (1, "기준 이하", [46, 125, 50, 150]),
    (2, "1~2배", [253, 216, 53, 175]),
    (5, "2~5배", [251, 140, 0, 185]),
    (10, "5~10배", [229, 57, 53, 195]),
    (math.inf, "10배 초과", [136, 14, 79, 205]),
]
LEVELS = [1, 2, 5, 10]


def load_grid():
    d = np.load(DATA / "dem_grid.npz")
    return d["lats"], d["lons"], d["elev"]


def load_samples() -> pd.DataFrame:
    return pd.read_csv(DATA / "mock_samples.csv")


def to_xy(lat, lon, lat0, lon0):
    """간이 국지 평면 좌표(m). 2 km 범위에서 EPSG:5186과의 차이는 1 m 수준."""
    x = (np.asarray(lon) - lon0) * 111320 * math.cos(math.radians(lat0))
    y = (np.asarray(lat) - lat0) * 111320
    return x, y


def krige(samples: pd.DataFrame, sub: str, lats, lons, land) -> dict:
    lat0, lon0 = lats[0], lons[0]
    x, y = to_xy(samples["lat"], samples["lon"], lat0, lon0)
    z = np.log(samples[f"{sub}_mgkg"].to_numpy())
    ok = OrdinaryKriging(x, y, z, variogram_model="spherical", nlags=10)
    gx, _ = to_xy(np.full(len(lons), lat0), lons, lat0, lon0)
    _, gy = to_xy(lats, np.full(len(lats), lon0), lat0, lon0)
    mu, var = ok.execute("grid", gx, gy)
    mu, sd = np.asarray(mu), np.sqrt(np.maximum(np.asarray(var), 1e-9))
    mu[~land], sd[~land] = np.nan, np.nan
    return {"mu": mu, "sd": sd, "variogram": ok.variogram_model_parameters.tolist()}


def surfaces(k: dict, standard: float) -> dict:
    """예측 농도(중앙값), 기준 대비 배수, 초과 확률, 불확실성 배수(×/÷)."""
    conc = np.exp(k["mu"])
    return {"conc": conc, "ratio": conc / standard,
            "p_exceed": 1 - norm.cdf((math.log(standard) - k["mu"]) / k["sd"]),
            "unc_factor": np.exp(k["sd"])}


def loocv(samples: pd.DataFrame, sub: str, lat0, lon0) -> dict:
    """한 점씩 빼고 예측해 실제값과 비교 (자료 B 성과지표: 보간 정확도)."""
    x, y = to_xy(samples["lat"], samples["lon"], lat0, lon0)
    z = np.log(samples[f"{sub}_mgkg"].to_numpy())
    err = []
    for i in range(len(z)):
        m = np.ones(len(z), bool)
        m[i] = False
        ok = OrdinaryKriging(x[m], y[m], z[m], variogram_model="spherical", nlags=10)
        p, _ = ok.execute("points", x[i:i + 1], y[i:i + 1])
        err.append(float(p[0]) - z[i])
    err = np.array(err)
    return {"rmse_log": float(np.sqrt(np.mean(err ** 2))),
            "median_factor": float(np.exp(np.median(np.abs(err)))), "n": len(z)}


def class_of(r: float) -> int:
    for i, (hi, _, _) in enumerate(CLASSES):
        if r <= hi:
            return i
    return len(CLASSES) - 1


def cells(lats, lons, values: np.ndarray, color_fn, extra: dict | None = None, stride: int = 2) -> pd.DataFrame:
    """격자 → 지도 셀 표 (stride로 솎아 화면 속도 확보)."""
    rows = []
    for i in range(0, len(lats), stride):
        for j in range(0, len(lons), stride):
            v = values[i, j]
            if np.isnan(v):
                continue
            row = {"pos": [float(lons[j]), float(lats[i])], "v": float(v), "fill": color_fn(v), "i": i, "j": j}
            if extra:
                row.update({k: float(a[i, j]) for k, a in extra.items()})
            rows.append(row)
    return pd.DataFrame(rows)


def contour_paths(lats, lons, ratio: np.ndarray) -> pd.DataFrame:
    """기준 대비 1·2·5·10배 등농도선."""
    z = np.where(np.isnan(ratio), 0, ratio)
    gen = contourpy.contour_generator(x=lons, y=lats, z=z)
    rows = []
    for lv in LEVELS:
        for line in gen.lines(lv):
            if len(line) > 3:
                rows.append({"path": line.tolist(), "level": f"기준 {lv}배",
                             "color": CLASSES[min(LEVELS.index(lv) + 1, 4)][2][:3] + [255]})
    return pd.DataFrame(rows)


def cell_area_ha(lats) -> float:
    return (abs(lats[1] - lats[0]) * 111320) ** 2 / 10000
