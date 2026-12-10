"""3D 현장 뷰: 실제 지형(AWS Terrain Tiles) + 위성영상(Sentinel-2) 위에 목업 구역과 시료 코어를 올린다.

기본은 키가 필요 없는 타일만 쓴다. VWORLD_KEY가 있으면 VWorld 위성영상, CARTO_KEY가 있으면 CARTO 지도를 추가한다.
CARTO는 API 키가 필수이므로(https://github.com/CartoDB/basemap-styles) 키 없이 부르지 않는다.

이용 조건 (2026-10-16 확인):
- EOxCloudless: 대학 과제 등 비상업 이용은 CC BY-NC-SA 4.0, 고객 납품·상업 대시보드는 EOX 상업 라이선스 필요.
  지정 문구를 지도 화면 안에 표시해야 한다 (https://cloudless.eox.at/documentation/license)
- Esri World Imagery: 키 없이 쓰는 고해상도 영상. 지도 안에 출처(Esri, Maxar, Earthstar Geographics) 표시 필요
- Terrain Tiles: 원자료 기관 표기 필요 (https://github.com/tilezen/joerd/blob/master/docs/attribution.md)
"""
import json
import math
from pathlib import Path

import pandas as pd
import pydeck as pdk

from lib.connectors import secret

DATA = Path(__file__).resolve().parent.parent / "data"
TERRAIN = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
SENTINEL = "https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2020_3857/default/g/{z}/{y}/{x}.jpg"
ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
CARTO = "https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key="
DEPTH_SCALE = 40       # 깊이 1 m를 높이 40 m로 그린다
CORE_HALF_M = 16       # 코어 기둥 반폭(m). 클릭하기 쉽게 실제보다 굵게 그린다
MAX_DEPTH = 2.0

ESRI_CREDIT = ("항공·위성영상: Esri, Maxar, Earthstar Geographics, and the GIS User Community (<a href=\"https://www.esri.com/en-us/legal/terms/full-master-agreement\" target=\"_blank\">Esri 이용약관</a>)")
EOX_CREDIT = ('<a href="https://cloudless.eox.at" target="_blank">EOxCloudless</a> by EOX IT Services GmbH '
              '(Contains modified Copernicus Sentinel data 2020)')
TERRAIN_CREDIT = ('지형: <a href="https://registry.opendata.aws/terrain-tiles/" target="_blank">Terrain Tiles</a> '
                  "(Mapzen·AWS) — SRTM·GMTED2010 courtesy of USGS, ETOPO1 NOAA")
OSM_CREDIT = '© <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a> contributors'


def basemaps() -> dict:
    """배경 이름 → (타일 URL, 지도 안에 표시할 출처 HTML)."""
    out = {"항공영상 (Esri World Imagery, 고해상도)": (ESRI, ESRI_CREDIT),
           "위성영상 (Sentinel-2 10 m, 비상업 이용)": (SENTINEL, EOX_CREDIT)}
    vkey, ckey = secret("VWORLD_KEY"), secret("CARTO_KEY")
    if vkey:
        out = {"위성영상 (VWorld, 고해상도)": (f"https://api.vworld.kr/req/wmts/1.0.0/{vkey}/Satellite/{{z}}/{{y}}/{{x}}.jpeg",
                                          "© 국토교통부 VWorld"), **out}
    if ckey:
        out["일반 지도 (CARTO)"] = (CARTO + ckey, f'{OSM_CREDIT}, © <a href="https://carto.com/attributions">CARTO</a>')
    return out


def credit_text(basemap_credit: str) -> str:
    """지도 출처 전체 (글자만). ⑥ 근거 화면과 ⓘ 툴팁에 쓴다."""
    import re
    return re.sub(r"<[^>]+>", "", f"{basemap_credit} · {TERRAIN_CREDIT} · 참고 지물 {OSM_CREDIT}")


def credit_chip(basemap_credit: str) -> str:
    """지도 구석의 작은 '© 지도 출처 ⓘ' 표시. 전체 출처는 마우스를 올리면 뜬다 (OSM·Esri 표기 의무는 지도 위에서 지킨다)."""
    import html as _h
    return (f'<span title="{_h.escape(credit_text(basemap_credit), quote=True)}" style="cursor:help">'
            '© 지도 출처 ⓘ</span>')


def credit_html(basemap_credit: str) -> str:
    """지도 오른쪽 아래 안쪽에 겹쳐 띄우는 작은 출처 표시."""
    return ('<div style="position:relative;margin-top:-34px;margin-bottom:12px;z-index:5;text-align:right;'
            'padding-right:8px;pointer-events:auto"><span style="background:rgba(0,0,0,.45);color:#f3f4f6;font-size:10px;'
            f'padding:2px 7px;border-radius:10px;line-height:1.4;display:inline-block">{credit_chip(basemap_credit)}'
            '</span></div>')


def load_site():
    cores = pd.read_csv(DATA / "mock_boreholes.csv")
    refs = json.loads((DATA / "reference_features.geojson").read_text(encoding="utf-8"))
    return cores, refs


def _square(lat, lon, half_m, z):
    dlat = half_m / 111320
    dlon = half_m / (111320 * math.cos(math.radians(lat)))
    return [[lon - dlon, lat - dlat, z], [lon + dlon, lat - dlat, z], [lon + dlon, lat + dlat, z],
            [lon - dlon, lat + dlat, z]]


def core_blocks(cores: pd.DataFrame, sub: str, std: float, exag: float, color) -> pd.DataFrame:
    """코어 한 구간 = 상자 하나. 지면 위에 쌓되 표층이 맨 위에 오도록 뒤집어 그린다."""
    df = cores.copy()
    df["ratio"] = (df[f"{sub}_mgkg"] / std).round(1)
    df["z"] = df["ground_m"] * exag + (MAX_DEPTH - df["depth_bottom_m"]) * DEPTH_SCALE
    df["height"] = (df["depth_bottom_m"] - df["depth_top_m"]) * DEPTH_SCALE
    df["polygon"] = [_square(r.lat, r.lon, CORE_HALF_M, r.z) for r in df.itertuples()]
    df["fill"] = [color(r) for r in df["ratio"]]
    df["label"] = [f"{c} · 깊이 {t:g}–{b:g} m · {sub} {v:g} mg/kg (기준 {r}배, 목업)" for c, t, b, v, r in
                   zip(df["core_id"], df["depth_top_m"], df["depth_bottom_m"], df[f"{sub}_mgkg"], df["ratio"])]
    return df[["core_id", "zone_id", "polygon", "height", "fill", "label"]]


def zone_slabs(zones: pd.DataFrame, values: dict, exag: float, fills: dict, labels: dict) -> pd.DataFrame:
    df = zones[["zone_id", "name", "lat", "lon", "half_m", "ground_m"]].copy()
    df["polygon"] = [_square(r.lat, r.lon, r.half_m, r.ground_m * exag + 1) for r in df.itertuples()]
    df["height"] = df["zone_id"].map(values)
    df["fill"] = df["zone_id"].map(fills)
    df["label"] = df["zone_id"].map(labels)
    return df[["zone_id", "name", "polygon", "height", "fill", "label"]]


def deck(basemap_url: str, exag: float, zones_df, cores_df, refs: dict, show_zones=True, show_cores=True, view=None) -> pdk.Deck:
    decoder = {"rScaler": 256 * exag, "gScaler": 1 * exag, "bScaler": exag / 256, "offset": -32768 * exag}
    layers = [pdk.Layer("TerrainLayer", id="terrain", elevation_data=pdk.types.String(TERRAIN),
                        texture=pdk.types.String(basemap_url),
                        elevation_decoder=decoder, max_zoom=15, wireframe=False, pickable=False)]
    if show_zones:
        layers.append(pdk.Layer("PolygonLayer", id="zones", data=zones_df, get_polygon="polygon",
                                get_elevation="height", get_fill_color="fill", extruded=True, wireframe=True,
                                get_line_color=[255, 255, 255], pickable=not show_cores, opacity=0.55,
                                auto_highlight=not show_cores))  # 코어가 보일 때는 코어가 클릭되도록 구역은 선택 불가
    if show_cores:
        layers.append(pdk.Layer("PolygonLayer", id="cores", data=cores_df, get_polygon="polygon",
                                get_elevation="height", get_fill_color="fill", extruded=True, wireframe=True,
                                get_line_color=[30, 30, 30], pickable=True, auto_highlight=True))
    # 실제 참고 지물
    for f in refs["features"]:
        p = f["properties"]
        if f["geometry"]["type"] == "Point":
            lon, lat = f["geometry"]["coordinates"]
            z = p.get("ground_m", 0) * exag
            layers.append(pdk.Layer("ColumnLayer", id="landmark", data=[{"pos": [lon, lat, 0], "label": p["name"]}],
                                    get_position="pos", get_elevation=z + 90, radius=12, get_fill_color=[90, 90, 90],
                                    pickable=True))
            layers.append(pdk.Layer("TextLayer", id="landmark-label",
                                    data=[{"pos": [lon, lat, z + 110], "text": p["name"]}], get_position="pos",
                                    get_text="text", get_size=15, get_color=[255, 255, 255],
                                    get_background_color=[0, 0, 0, 160], background=True,
                                    character_set=pdk.types.String("auto"), billboard=True))
        else:
            ring = f["geometry"]["coordinates"][0]
            layers.append(pdk.Layer("PathLayer", id="forest-outline",
                                    data=[{"path": [[x, y, 25 * exag] for x, y in ring], "label": p["name"]}],
                                    get_path="path", get_color=[255, 255, 255], width_min_pixels=2, pickable=True))
    labels = zones_df.assign(pos=[[sum(c[0] for c in p) / 4, sum(c[1] for c in p) / 4, p[0][2] + h + 15]
                                  for p, h in zip(zones_df["polygon"], zones_df["height"].fillna(0))])
    layers.append(pdk.Layer("TextLayer", id="zone-label", data=labels[["pos", "zone_id"]], get_position="pos",
                            get_text="zone_id", get_size=14, get_color=[255, 255, 255],
                            get_background_color=[20, 20, 20, 180], background=True, billboard=True))
    v = view or pdk.ViewState(latitude=36.0105, longitude=126.6700, zoom=14.6, pitch=58, bearing=-25)
    return pdk.Deck(layers=layers, initial_view_state=v, map_provider=None, map_style=None,
                    tooltip={"text": "{label}"})
