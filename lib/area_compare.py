"""추정 지도의 기준 초과 면적을 공식 오염면적과 같은 조건(범위·토지피복·기준)으로 비교하는 도구.

scripts/compare_area_official.py가 쓴다. 지도와 기본 설정은 바꾸지 않는다(진단용).
- implied_threshold: 지도 면적이 공식 면적과 같아지는 농도 문턱 (권고값이 아니라 진단값)
- confusion: 같은 격자에서 두 범주 지도의 겹침 (둘 다 / 지도만 / 공식만 / 둘 다 아님)
- shapley: 차이를 요인별로 나눌 때 순서 의존을 없애는 평균 기여 (요인 2~3개라 모든 순서를 다 센다)
"""
from itertools import permutations

import numpy as np

SECTORS = ("북", "북동", "동", "남동", "남", "남서", "서", "북서")


def area_ha(mask: np.ndarray, cell_ha: float) -> float:
    return float(np.count_nonzero(mask) * cell_ha)


def over(conc: np.ndarray, threshold) -> np.ndarray:
    """conc > threshold 인 칸 (NaN은 False). threshold는 수 하나 또는 칸별 배열."""
    return np.where(np.isnan(conc), False, conc > threshold)


def implied_threshold(conc: np.ndarray, domain: np.ndarray, target_ha: float, cell_ha: float) -> float:
    """domain 안에서 'conc > T' 면적이 target_ha(가장 가까운 칸 수)가 되는 T.
    지도 값이 있는 칸 전체가 target보다 작으면 어떤 T로도 맞출 수 없어 NaN."""
    v = np.sort(conc[domain & np.isfinite(conc)])[::-1]
    n = int(round(target_ha / cell_ha))
    if len(v) == 0 or n > len(v) or n < 0:
        return float("nan")
    if n == len(v):
        return float(v[-1]) - 1e-9
    if n == 0:
        return float(v[0])
    return float(0.5 * (v[n - 1] + v[n]))


def confusion(ours: np.ndarray, official: np.ndarray, domain: np.ndarray, cell_ha: float) -> dict:
    """domain 안의 겹침 면적(ha)과 일치 지표. jaccard = 둘 다 / (둘 중 하나라도)."""
    o, f = ours & domain, official & domain
    out = {"both": area_ha(o & f, cell_ha), "ours_only": area_ha(o & ~f, cell_ha),
           "official_only": area_ha(~o & f & domain, cell_ha), "neither": area_ha(~o & ~f & domain, cell_ha)}
    union = out["both"] + out["ours_only"] + out["official_only"]
    out["jaccard"] = out["both"] / union if union else float("nan")
    return out


def sector(azimuth_deg: np.ndarray) -> np.ndarray:
    """방위(북=0°, 시계방향) → 8방위 번호 (SECTORS 순서)."""
    return (((np.asarray(azimuth_deg) + 22.5) % 360) // 45).astype(int)


def shapley(f, factors: tuple) -> dict:
    """f(적용한 요인 집합) → 값. 요인을 하나씩 적용할 때 값이 줄어드는 양을 모든 적용 순서에서 평균한다.
    반환: {요인: 평균 감소량}. 감소량의 합 = f(없음) − f(전부)."""
    out = {k: 0.0 for k in factors}
    orders = list(permutations(factors))
    for order in orders:
        applied = frozenset()
        for k in order:
            out[k] += f(applied) - f(applied | {k})
            applied = applied | {k}
    return {k: v / len(orders) for k, v in out.items()}
