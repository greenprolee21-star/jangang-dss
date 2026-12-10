"""장항 일강수·일최저기온 30년(1995~2024)을 받아 공정 시뮬레이션(lib/process_sim.py)의 날씨로 쓴다.

출처: Open-Meteo 과거 기상 API (ERA5 재분석, CC BY 4.0, 비상업 이용 조건).
      https://open-meteo.com/en/terms · Copernicus Climate Change Service ERA5
지점: 장항 정화 부지 중심 부근 (북위 36.0076, 동경 126.6665). ERA5 격자는 약 25 km라 지점 관측이 아니다.
      나중에 기상청 군산 ASOS(지점 140) 일자료로 바꿀 수 있게 열 이름을 단순하게 둔다.

python scripts/fetch_weather.py   → data/v2/rain_daily_janghang.csv (date, precip_mm, tmin_c)
"""
import csv
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "v2" / "rain_daily_janghang.csv"
URL = "https://archive-api.open-meteo.com/v1/archive"
UA = {"User-Agent": "Mozilla/5.0 (compatible; jangang-dss-student/0.2)"}
SITE = (36.0076, 126.6665)
YEARS = ("1995-01-01", "2024-12-31")


def main():
    q = {"latitude": SITE[0], "longitude": SITE[1], "start_date": YEARS[0], "end_date": YEARS[1],
         "daily": "precipitation_sum,temperature_2m_min", "timezone": "Asia/Seoul"}
    req = urllib.request.Request(URL + "?" + urllib.parse.urlencode(q), headers=UA)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                d = json.load(r)["daily"]
            break
        except Exception:  # 일시 오류는 잠시 뒤 다시
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))
    rows = list(zip(d["time"], d["precipitation_sum"], d["temperature_2m_min"]))
    missing = sum(p is None or tm is None for _, p, tm in rows)
    if missing:
        raise SystemExit(f"빈 값 {missing}일: 저장하지 않음")
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["date", "precip_mm", "tmin_c"])
        w.writerows(rows)
    print(f"{len(rows)}일 저장 → {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
