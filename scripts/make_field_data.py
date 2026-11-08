"""전역 오염 지도·유출수 시뮬레이션용 기초 데이터 생성 (한 번 돌려 결과를 커밋한다).

- data/dem_grid.npz: 실제 지형 표고 격자 (AWS Terrain Tiles terrarium z15, 약 10 m 간격으로 재표본)
- data/mock_samples.csv: 목업 표층 시료 80점. 제련소 굴뚝(전망산)에서 멀어질수록 줄고 겨울 북서풍
  풍하측(남동)으로 길게 퍼지는 대기 침적형 패턴을 가정해 만든 가상값이다. 실측값이 아니다.

python scripts/make_field_data.py
"""
import io
import math
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "jangang-dss-student/0.1"}

# 분석 범위 (WGS84)
LAT0, LAT1 = 35.9990, 36.0230
LON0, LON1 = 126.6530, 126.6850
STEP_M = 10
STACK = (36.00755, 126.66426)          # 전망산 (구 제련소 굴뚝), OSM

# 목업 침적 모형 가정값 (실측 아님)
DECAY_M = 650                          # 굴뚝에서 농도가 1/e로 줄어드는 거리
DOWNWIND_BEARING = 135                 # 겨울 북서풍의 풍하 방향(남동)
ANISO = 0.6                            # 풍하 방향 강화 정도
PEAK = {"As": 260, "Cd": 12, "Pb": 900, "Cu": 1300}   # 굴뚝 인근 표층 최고 수준 (가정)
BACKGROUND = {"As": 8, "Cd": 0.3, "Pb": 25, "Cu": 20}  # 배경 농도 (가정)
N_SAMPLES = 80
SEED = 7
# 실제 조사 보정 목표: 장항제련소 매입구역(반경 1.5 km) 표토 0~15 cm 96점 비소 평균 42.7, 최대 169.8 mg/kg
# 출처: 양경 외 2014, JSGE 19(4) Table 2 (verify/sources/param_JANGHANG_FIELD.txt, claims PARAM-CAL_AS_*)
# 주의: 같은 논문의 '126점 평균 37.8'은 심토 30점이 섞인 값이라 표토 보정에 쓰지 않는다 (적대적 검증에서 반박됨)
CAL_RADIUS_M, CAL_AS_MAX, CAL_AS_MEAN = 1500, 169.8, 42.7


def tile_xy(lat, lon, z):
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def fetch_dem(z=15):
    x0, y1 = tile_xy(LAT0, LON0, z)
    x1, y0 = tile_xy(LAT1, LON1, z)
    tiles = {}
    for tx in range(int(x0), int(x1) + 1):
        for ty in range(int(y0), int(y1) + 1):
            url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{tx}/{ty}.png"
            img = Image.open(io.BytesIO(urllib.request.urlopen(urllib.request.Request(url, headers=UA),
                                                               timeout=30).read())).convert("RGB")
            a = np.asarray(img, dtype=np.float64)
            tiles[(tx, ty)] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
    m_lat = 111320
    m_lon = 111320 * math.cos(math.radians((LAT0 + LAT1) / 2))
    lats = np.arange(LAT0, LAT1, STEP_M / m_lat)
    lons = np.arange(LON0, LON1, STEP_M / m_lon)
    elev = np.zeros((len(lats), len(lons)))
    for i, la in enumerate(lats):
        for j, lo in enumerate(lons):
            x, y = tile_xy(la, lo, z)
            t = tiles[(int(x), int(y))]
            elev[i, j] = t[int((y % 1) * 256), int((x % 1) * 256)]
    return lats, lons, elev


def truth(lat, lon, sub, peak=None, decay=None):
    dy = (lat - STACK[0]) * 111320
    dx = (lon - STACK[1]) * 111320 * math.cos(math.radians(STACK[0]))
    d = math.hypot(dx, dy)
    bearing = math.degrees(math.atan2(dx, dy)) % 360
    wind = 1 + ANISO * math.cos(math.radians(bearing - DOWNWIND_BEARING))
    pk = PEAK[sub] if peak is None else peak * PEAK[sub] / PEAK["As"]
    return BACKGROUND[sub] + pk * math.exp(-d / ((decay or DECAY_M) * wind))


def stack_dist(lat, lon):
    return math.hypot((lat - STACK[0]) * 111320, (lon - STACK[1]) * 111320 * math.cos(math.radians(STACK[0])))


def calibrate(points, noises):
    """반경 1.5 km 시료의 비소 최댓값·평균이 실제 조사와 가장 가깝도록 굴뚝 최고 수준·감쇠 거리를 고른다."""
    near = [(la, lo, nz) for (la, lo), nz in zip(points, noises) if stack_dist(la, lo) <= CAL_RADIUS_M]
    best = None
    for peak in range(60, 301, 5):
        for decay in range(250, 1001, 25):
            v = [truth(la, lo, "As", peak, decay) * nz for la, lo, nz in near]
            err = abs(max(v) / CAL_AS_MAX - 1) + abs(sum(v) / len(v) / CAL_AS_MEAN - 1)
            if best is None or err < best[0]:
                best = (err, peak, decay)
    return best


if __name__ == "__main__":
    dem = ROOT / "data/dem_grid.npz"
    if dem.exists():
        d = np.load(dem)
        lats, lons, elev = d["lats"], d["lons"], d["elev"]
    else:
        lats, lons, elev = fetch_dem()
        np.savez_compressed(dem, lats=lats, lons=lons, elev=elev)
    land = elev > 0.5
    rng = np.random.default_rng(SEED)
    pts, noises = [], []
    while len(pts) < N_SAMPLES:
        i, j = rng.integers(len(lats)), rng.integers(len(lons))
        if land[i, j]:
            pts.append((float(lats[i]), float(lons[j])))
            noises.append(rng.lognormal(0, 0.25))
    err, peak, decay = calibrate(pts, noises)
    print(f"보정: 굴뚝 최고 수준 As {peak} mg/kg, 감쇠 거리 {decay} m (오차 {err:.3f})")
    rows = [{"point_id": f"S{n + 1:02d}", "lat": round(la, 6), "lon": round(lo, 6),
             **{s: round(truth(la, lo, s, peak, decay) * nz, 1) for s in PEAK}}
            for n, ((la, lo), nz) in enumerate(zip(pts, noises))]
    with open(ROOT / "data/mock_samples.csv", "w", encoding="utf-8", newline="") as f:
        f.write("point_id,lat,lon,As_mgkg,Cd_mgkg,Pb_mgkg,Cu_mgkg\n")
        for r in rows:
            f.write(f"{r['point_id']},{r['lat']},{r['lon']},{r['As']},{r['Cd']},{r['Pb']},{r['Cu']}\n")
    print(f"DEM {elev.shape} (육지 {land.mean():.0%}), 목업 시료 {len(rows)}점")
