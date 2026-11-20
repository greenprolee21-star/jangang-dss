"""비교 부지(타코마 ASARCO 구리제련소) 실측 토양 자료와 두 부지의 과거 바람 자료를 내려받는다.

받은 원자료는 data/external/(git 제외)에만 둔다. 타코마 자료는 재배포 조건이 [미확인]이라
저장소에는 이 자료로 맞춘 모형 계수(data/v2/plume_params.csv)만 올린다.

1) 타코마: 워싱턴주 생태부 Dirt Alert 지도 서비스, 'Subunits Arsenic' 레이어(5번)
   https://gis.ecology.wa.gov/serverext/rest/services/TCP/DirtAlert/MapServer/5
   마당 구획(폴리곤)별 표층 0~6인치(0~15 cm) 비소·납 평균(ppm = mg/kg).
   excavated=1(이미 굴착·복토, 비소 값이 20으로 일괄 기록)은 정화 전 농도가 아니라서 위치만 따로 받는다.
   이 구획들은 '조치기준(비소 100 ppm, 워싱턴주 생태부) 이상이라 굴착됐다'는 하한 정보로만 쓴다.
2) 바람: Open-Meteo 과거 기상 API (ERA5 재분석, CC BY 4.0), 10 m 풍향·풍속 매시간.
   기간은 두 제련소가 모두 가동하던 1976~1985년.

python scripts/fetch_analog_data.py
"""
import csv
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "external"
# 이 서버는 기본 urllib 사용자 에이전트를 403으로 막는다
UA = {"User-Agent": "Mozilla/5.0 (compatible; jangang-dss-student/0.2)"}
TACOMA = "https://gis.ecology.wa.gov/serverext/rest/services/TCP/DirtAlert/MapServer/5/query"
WIND = "https://archive-api.open-meteo.com/v1/archive"
# 바람을 뽑을 지점: 각 제련소 굴뚝 근처
SITES = {"tacoma": (47.2990, -122.5100), "janghang": (36.0076, 126.6665)}
YEARS = ("1976-01-01", "1985-12-31")


def get(url: str, params: dict) -> dict:
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params), headers=UA)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except Exception:  # 일시 오류는 잠시 뒤 다시
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def centroid(rings) -> tuple[float, float]:
    """폴리곤 바깥 고리의 면적 가중 중심 (경도, 위도). 구획이 수십 m라 평면 근사로 충분."""
    pts = rings[0]
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if abs(a) < 1e-18:
        return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return cx / (3 * a), cy / (3 * a)


def fetch_tacoma(where: str, name: str):
    """조건에 맞는 구획을 2,000개씩 나눠 받아 중심점 표로 저장한다."""
    rows, offset = [], 0
    while True:
        d = get(TACOMA, {"where": where, "outFields": "OBJECTID,ProgramID,currentArsenic_0to6avg,currentLead_0to6avg,Shape_Area",
                         "outSR": 4326, "returnGeometry": "true", "geometryPrecision": 6,
                         "orderByFields": "OBJECTID", "resultOffset": offset, "resultRecordCount": 2000, "f": "json"})
        feats = d.get("features", [])
        for f in feats:
            a = f["attributes"]
            lon, lat = centroid(f["geometry"]["rings"])
            rows.append({"objectid": a["OBJECTID"], "program": a["ProgramID"], "lat": round(lat, 6), "lon": round(lon, 6),
                         "as_mgkg": a["currentArsenic_0to6avg"], "pb_mgkg": a["currentLead_0to6avg"],
                         "area_m2": round(a["Shape_Area"], 1)})
        offset += len(feats)
        print(f"  {name} {offset}개")
        if not feats or not d.get("exceededTransferLimit"):
            break
    with open(OUT / f"{name}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def fetch_wind(name: str, lat: float, lon: float):
    d = get(WIND, {"latitude": lat, "longitude": lon, "start_date": YEARS[0], "end_date": YEARS[1],
                   "hourly": "wind_direction_10m,wind_speed_10m", "timezone": "UTC"})
    h = d["hourly"]
    with open(OUT / f"wind_{name}.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["time", "dir_from_deg", "speed_kmh"])
        for t, di, sp in zip(h["time"], h["wind_direction_10m"], h["wind_speed_10m"]):
            if di is not None and sp is not None:
                w.writerow([t, di, sp])
    return len(h["time"]), d.get("latitude"), d.get("longitude")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    # 정화 전 농도가 남아 있는 구획 (측정값 그대로)
    print("타코마 측정 구획:", fetch_tacoma("currentArsenic_0to6avg > 0 AND (excavated IS NULL OR excavated = 0)",
                                       "tacoma_subunits"))
    # 이미 굴착한 구획: 값은 복토값(20)이라 쓰지 않고, '조치기준 이상이었다'는 사실(하한)만 쓴다
    print("타코마 굴착 구획:", fetch_tacoma("excavated = 1", "tacoma_excavated"))
    for k, (la, lo) in SITES.items():
        print(f"바람 {k}:", fetch_wind(k, la, lo))
