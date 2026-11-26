"""3D 현장 뷰용 데이터 생성 (한 번 돌려 결과 CSV를 커밋한다).

- data/mock_zones.csv: 목업 구역을 실제 전망산·송림산림욕장 주변 육지로 옮기고 지면 표고(ground_m)를 붙인다
- data/mock_boreholes.csv: 구역마다 목업 시료 코어 2~3개, 깊이 3구간 농도 (표층이 높은 대기 침적형 패턴)
- data/reference_features.geojson: 실제 위치 참고 지물 (OSM)

표고는 AWS Terrain Tiles(실데이터), 구역 위치·농도는 목업이다.
python scripts/make_site_data.py
"""
import csv
import io
import json
import math
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _terrain import elev  # noqa: E402

UA = {"User-Agent": "jangang-dss-student/0.1"}

# 목업 구역 중심 (모두 표고 > 0인 육지로 확인한 위치)
ZONE_POS = {"Z1": (36.0165, 126.6650, 160), "Z2": (36.0150, 126.6695, 150), "Z3": (36.0125, 126.6735, 170),
            "Z4": (36.0090, 126.6760, 160), "Z5": (36.0105, 126.6680, 150), "Z6": (36.0060, 126.6700, 160)}
DEPTHS = [(0.0, 0.5, 1.0), (0.5, 1.0, 0.45), (1.0, 2.0, 0.15)]   # 깊이 구간과 표층 대비 비율 (목업)
CORE_FACTORS = [1.0, 0.7, 0.5]
SUBS = ["As", "Cd", "Pb", "Cu"]


def update_zones():
    path = ROOT / "data/mock_zones.csv"
    rows = list(csv.DictReader(io.open(path, encoding="utf-8")))
    for r in rows:
        lat, lon, half = ZONE_POS[r["zone_id"]]
        r["lat"], r["lon"], r["half_m"] = lat, lon, half
        r["ground_m"] = round(elev(lat, lon), 1)
    cols = list(rows[0].keys())
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)
    return rows


def boreholes(zones):
    out = []
    for z in zones:
        lat, lon, half = float(z["lat"]), float(z["lon"]), float(z["half_m"])
        n = 3 if int(z["n_samples"]) >= 4 else 2
        offsets = [(-0.45, -0.35), (0.4, 0.3), (0.05, 0.45)][:n]
        for i, ((ox, oy), cf) in enumerate(zip(offsets, CORE_FACTORS)):
            clat = lat + oy * half / 111320
            clon = lon + ox * half / (111320 * math.cos(math.radians(lat)))
            ground = round(elev(clat, clon), 1)
            for top, bottom, df in DEPTHS:
                row = {"core_id": f"{z['zone_id']}-B{i + 1}", "zone_id": z["zone_id"], "lat": round(clat, 6),
                       "lon": round(clon, 6), "ground_m": ground, "depth_top_m": top, "depth_bottom_m": bottom}
                for s in SUBS:
                    row[f"{s}_mgkg"] = round(float(z[f"{s}_max"]) * cf * df, 1)
                out.append(row)
    with io.open(ROOT / "data/mock_boreholes.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    return out


def reference_features():
    url = "https://nominatim.openstreetmap.org/lookup?osm_ids=W469919458&format=json&polygon_geojson=1"
    park = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30))[0]["geojson"]
    fc = {"type": "FeatureCollection", "features": [
        # 굴뚝 위치: OSM man_made=chimney 폐곡선(126.66618~126.66632E, 36.00776~36.00788N)의 중심.
        # 처음에는 OSM '전망산' 봉우리 점(36.00755, 126.66426)을 썼으나, 그 점은 굴뚝에서 서쪽으로 약 180 m 떨어져 있고
        # 지면 표고도 약 32 m로 산 정상(약 70 m)보다 낮아 굴뚝 위치로 바꿨다 (2026-11-20).
        {"type": "Feature", "properties": {"name": "전망산 (구 장항제련소 굴뚝)", "kind": "landmark",
                                           "source": "OSM way man_made=chimney (Overpass), © OpenStreetMap contributors (ODbL)",
                                           "ground_m": round(elev(36.00782, 126.66625), 1)},
         "geometry": {"type": "Point", "coordinates": [126.66625, 36.00782]}},
        {"type": "Feature", "properties": {"name": "장항송림산림욕장", "kind": "forest",
                                           "source": "OSM way 469919458, © OpenStreetMap contributors (ODbL)"},
         "geometry": park},
    ]}
    (ROOT / "data/reference_features.geojson").write_text(json.dumps(fc, ensure_ascii=False, indent=1),
                                                          encoding="utf-8")


if __name__ == "__main__":
    zs = update_zones()
    bh = boreholes(zs)
    reference_features()
    print(f"구역 {len(zs)}개, 코어 구간 {len(bh)}행, 참고 지물 2개 작성")
