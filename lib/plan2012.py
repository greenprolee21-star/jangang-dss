"""2012 정화계획 오염분포도(비소 범주)로 추정 지도의 순서를 검증한다.

범주(data/v2/plan2012_as_class.npz, scripts/digitize_plan2012.py): 2 = 대책기준 초과(빨강), 1 = 우려기준 초과(노랑).
2008~09 정밀조사는 1N HCl 용출법이라 값은 왕수법 지도와 직접 비교하지 않는다. 대신
  AUC = 빨강 칸 하나와 노랑 칸 하나를 무작위로 골랐을 때 지도가 빨강 쪽을 더 높게 볼 확률 (0.5 = 구분 못함, 1 = 완벽)
으로 '어디가 더 진한가'를 맞히는지 본다. 색이 없는 칸은 기준 미만인지 조사하지 않았는지 알 수 없어 쓰지 않는다.
"""
import numpy as np
from scipy.stats import mannwhitneyu

from lib import plume

FILE = plume.V2 / "plan2012_as_class.npz"


def load() -> np.ndarray:
    return np.load(FILE)["cls"]


def auc_red_over_yellow(values: np.ndarray, cls: np.ndarray, land: np.ndarray) -> float:
    red, yel = (cls == 2) & land & np.isfinite(values), (cls == 1) & land & np.isfinite(values)
    a, b = values[red], values[yel]
    return float(mannwhitneyu(a, b).statistic / (len(a) * len(b)))


def best_split(values: np.ndarray, cls: np.ndarray, land: np.ndarray) -> tuple[float, float]:
    """빨강·노랑을 가장 잘 가르는 지도 값과 균형 정확도 ((빨강 맞힘 + 노랑 맞힘) / 2)."""
    red, yel = (cls == 2) & land, (cls == 1) & land
    a, b = values[red], values[yel]
    ts = np.quantile(np.concatenate([a, b]), np.linspace(0.02, 0.98, 97))
    ba = [0.5 * ((a > t).mean() + (b <= t).mean()) for t in ts]
    i = int(np.argmax(ba))
    return float(ts[i]), float(ba[i])


def red_share_by_distance(cls: np.ndarray, land: np.ndarray, r: np.ndarray, edges=(0, 500, 1000, 1500, 2000)) -> list:
    """굴뚝 거리 구간별, 색칠된 칸 중 빨강 비율."""
    col = (cls >= 1) & land
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = col & (r >= lo) & (r < hi)
        out.append({"from_m": lo, "to_m": hi, "colored_cells": int(m.sum()),
                    "red_share": float((cls[m] == 2).mean()) if m.any() else float("nan")})
    return out
