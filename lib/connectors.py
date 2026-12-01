"""공공데이터 연결. 키가 필요한 API는 st.secrets에서만 읽고, 키는 저장소에 커밋하지 않는다.

등록된 엔드포인트만 사용한다. 폐지 도메인(nsdi.go.kr, sgis.kostat.go.kr)은 쓰지 않는다.
"""
import os
from pathlib import Path

import requests
import streamlit as st

UA = {"User-Agent": "jangang-dss-student/0.1"}

# 대시보드 기준점: OSM 송림산림욕장 지점 (way 469919458 중심)
SITE_LAT, SITE_LON = 36.0157, 126.6670

# Open-Meteo 무료 API는 비상업 이용 + CC BY 4.0 출처 표기 조건이다 (https://open-meteo.com/en/terms, 2026-10-16 확인)
OPEN_METEO_CREDIT = ('<span style="font-size:12px">Weather data by '
                     '<a href="https://open-meteo.com/" target="_blank">Open-Meteo.com</a> '
                     '(<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank">CC BY 4.0</a>)</span>')


def _secrets_file_exists() -> bool:
    paths = [Path.home() / ".streamlit" / "secrets.toml", Path.cwd() / ".streamlit" / "secrets.toml"]
    return any(p.exists() for p in paths)


PROJECT_SECRETS = Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml"


def secret(name: str) -> str | None:
    """환경변수 → 프로젝트 .streamlit/secrets.toml → Streamlit secrets 순서로 키를 찾는다. 없으면 None.
    서버를 다른 폴더에서 켜도(작업 폴더가 프로젝트가 아니어도) 프로젝트의 secrets.toml을 읽는다."""
    if os.environ.get(name):
        return os.environ[name]
    if PROJECT_SECRETS.exists():
        import tomllib
        try:
            v = tomllib.loads(PROJECT_SECRETS.read_text(encoding="utf-8")).get(name)
            if v:
                return str(v)
        except Exception:
            pass
    if not _secrets_file_exists():
        return None
    try:
        return st.secrets.get(name) or None
    except Exception:
        return None


@st.cache_data(ttl=86400, show_spinner=False)
def open_meteo_annual_radiation(year: int = 2025, lat: float = SITE_LAT, lon: float = SITE_LON) -> dict:
    """Open-Meteo 과거기상(ERA5) 일사량 연합계. 키 불필요."""
    r = requests.get(
        "https://archive-api.open-meteo.com/v1/archive",
        params={
            "latitude": lat, "longitude": lon,
            "start_date": f"{year}-01-01", "end_date": f"{year}-12-31",
            "daily": "shortwave_radiation_sum", "timezone": "Asia/Seoul",
        },
        headers=UA, timeout=30,
    )
    r.raise_for_status()
    d = r.json()["daily"]
    monthly = [0.0] * 12
    for day, v in zip(d["time"], d["shortwave_radiation_sum"]):
        if v is not None:
            monthly[int(day[5:7]) - 1] += v / 3.6
    vals = [v for v in d["shortwave_radiation_sum"] if v is not None]
    mj = sum(vals)
    return {"year": year, "days": len(vals), "mj_m2": round(mj, 1), "kwh_m2": round(mj / 3.6, 1),
            "monthly_kwh_m2": [round(m, 1) for m in monthly]}


@st.cache_data(ttl=86400, show_spinner=False)
def openalex_search(query: str, n: int = 8) -> list[dict]:
    """OpenAlex 문헌 검색. 키 불필요(공용 무료 한도 사용)."""
    r = requests.get(
        "https://api.openalex.org/works",
        params={"search": query, "per-page": n,
                "select": "id,display_name,publication_year,doi,cited_by_count"},
        headers=UA, timeout=30,
    )
    r.raise_for_status()
    return r.json()["results"]


def connector_status() -> list[dict]:
    """데이터 출처 탭에 보여줄 연결 상태."""
    return [
        {"출처": "Supabase (데이터 백엔드)", "용도": "구역·기준·대안·검증 판정 공유", "키": "SUPABASE_URL, SUPABASE_ANON_KEY",
         "상태": "키 입력됨" if secret("SUPABASE_URL") and secret("SUPABASE_ANON_KEY") else "키 필요 (없으면 CSV 사용)"},
        {"출처": "Open-Meteo 과거기상 (비상업, CC BY 4.0)", "용도": "대안 E 태양광 발전량", "키": "불필요", "상태": "연결됨"},
        {"출처": "Streamlit 기본 배경지도 (OSM·CARTO)", "용도": "2D 지도", "키": "Streamlit 제공", "상태": "연결됨"},
        {"출처": "EOxCloudless 위성영상 (비상업, CC BY-NC-SA 4.0)", "용도": "3D 현장 뷰 배경", "키": "불필요", "상태": "연결됨"},
        {"출처": "Terrain Tiles (AWS Open Data)", "용도": "3D 지형", "키": "불필요", "상태": "연결됨"},
        {"출처": "CARTO 배경지도 (3D 일반 지도)", "용도": "3D 현장 뷰 배경", "키": "CARTO_KEY",
         "상태": "키 입력됨" if secret("CARTO_KEY") else "키 없으면 숨김 (CARTO는 키 필수)"},
        {"출처": "OpenAlex", "용도": "공법·LCA 문헌 검색", "키": "불필요", "상태": "연결됨"},
        {"출처": "VWorld 데이터 API", "용도": "지적·행정 경계", "키": "VWORLD_KEY",
         "상태": "키 입력됨" if secret("VWORLD_KEY") else "키 필요 (8주차)"},
        {"출처": "환경공간정보서비스", "용도": "토지피복·생태자연도", "키": "EGIS_KEY",
         "상태": "키 입력됨" if secret("EGIS_KEY") else "키 필요 (8주차)"},
        {"출처": "공공데이터포털", "용도": "토양 측정망 등", "키": "DATA_GO_KR_KEY",
         "상태": "키 입력됨" if secret("DATA_GO_KR_KEY") else "키 필요 (8주차)"},
        {"출처": "장항 지점별 농도 원자료", "용도": "모니터링·위해도", "키": "-",
         "상태": "정보공개청구 필요"},
    ]
