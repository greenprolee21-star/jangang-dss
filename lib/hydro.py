"""유출수 경로 시뮬레이션: 실제 지형(DEM)에서 물이 가장 가파른 아래쪽으로 흐른다고 보고(D8) 경로를 추적한다.

- 웅덩이·평지에서 경로가 끊기지 않도록 우선순위 채움(priority-flood + ε)으로 지형을 먼저 보정한다
- 경로가 지나는 칸의 예측 오염도(크리깅)를 모아, 유출수가 어떤 오염 토양을 거쳐 어디에 닿는지 보여준다
- DEM 원자료는 SRTM 기반(약 30 m)이라 도랑·배수관 같은 작은 시설은 반영되지 않는다
"""
import heapq
import math

import numpy as np

D8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
SEA_M = 0.5


def fill(elev: np.ndarray, eps: float = 1e-3) -> np.ndarray:
    """가장자리와 바다에서 물을 채워 들어가며 웅덩이를 메운다 (Barnes et al. 2014 방식의 단순 구현)."""
    h, w = elev.shape
    out = elev.copy()
    done = np.zeros_like(elev, bool)
    pq = []
    for i in range(h):
        for j in range(w):
            if i in (0, h - 1) or j in (0, w - 1) or elev[i, j] <= SEA_M:
                heapq.heappush(pq, (out[i, j], i, j))
                done[i, j] = True
    while pq:
        z, i, j = heapq.heappop(pq)
        for di, dj in D8:
            a, b = i + di, j + dj
            if 0 <= a < h and 0 <= b < w and not done[a, b]:
                done[a, b] = True
                out[a, b] = max(out[a, b], z + eps)
                heapq.heappush(pq, (out[a, b], a, b))
    return out


def flow_dir(filled: np.ndarray, cell_m: float) -> np.ndarray:
    """각 칸의 흐름 방향(D8 번호, 없으면 -1)."""
    h, w = filled.shape
    d = -np.ones((h, w), int)
    for i in range(h):
        for j in range(w):
            best, k = 0.0, -1
            for n, (di, dj) in enumerate(D8):
                a, b = i + di, j + dj
                if 0 <= a < h and 0 <= b < w:
                    s = (filled[i, j] - filled[a, b]) / (cell_m * math.hypot(di, dj))
                    if s > best:
                        best, k = s, n
            d[i, j] = k
    return d


def accumulation(filled: np.ndarray, d: np.ndarray) -> np.ndarray:
    """상류 칸 수(물이 모이는 정도). 높은 곳부터 내려가며 더한다."""
    h, w = filled.shape
    acc = np.ones((h, w))
    for flat in np.argsort(-filled, axis=None):
        i, j = divmod(int(flat), w)
        k = d[i, j]
        if k >= 0:
            a, b = i + D8[k][0], j + D8[k][1]
            acc[a, b] += acc[i, j]
    return acc


def trace(i: int, j: int, d: np.ndarray, elev: np.ndarray, max_steps: int = 2000) -> list[tuple[int, int]]:
    """출발 칸에서 바다·범위 밖·더 갈 곳 없을 때까지 따라간다."""
    path = [(i, j)]
    for _ in range(max_steps):
        if elev[i, j] <= SEA_M:
            break
        k = d[i, j]
        if k < 0:
            break
        i, j = i + D8[k][0], j + D8[k][1]
        path.append((i, j))
    return path


def path_report(path, lats, lons, elev, ratio, cell_m: float) -> dict:
    """경로 길이, 낙차, 지나는 오염 토양, 도착 지점."""
    seg = [math.hypot(a[0] - b[0], a[1] - b[1]) * cell_m for a, b in zip(path, path[1:])]
    r = np.array([ratio[i, j] for i, j in path], dtype=float)
    on_land = ~np.isnan(r)
    end = path[-1]
    if elev[end] <= SEA_M:
        where = "바다(해안)"
    elif end[0] in (0, elev.shape[0] - 1) or end[1] in (0, elev.shape[1] - 1):
        where = "분석 범위 밖으로 계속 흐름"
    else:
        where = "저지대 웅덩이(고임)"
    exceed_m = float(sum(s for s, rr in zip(seg, r[1:]) if not np.isnan(rr) and rr > 1))
    return {
        "coords": [[float(lons[j]), float(lats[i])] for i, j in path],
        "length_m": float(sum(seg)), "drop_m": float(elev[path[0]] - elev[end]),
        "max_ratio": float(np.nanmax(r)) if on_land.any() else 0.0,
        "mean_ratio": float(np.nanmean(r)) if on_land.any() else 0.0,
        "exceed_m": exceed_m, "end": where, "end_lonlat": [float(lons[end[1]]), float(lats[end[0]])],
        "profile": [{"거리(m)": float(sum(seg[:n])), "표고(m)": float(elev[p]),
                     "기준 대비 배수": None if np.isnan(r[n]) else float(r[n])} for n, p in enumerate(path)],
    }
