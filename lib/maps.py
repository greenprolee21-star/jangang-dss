"""지도 공통 레이어: 위성영상 지형 배경, 오염 격자, 등농도선, 실제 참고 지물, 범례."""
import json
from pathlib import Path

import pydeck as pdk

from lib.field import CLASSES
from lib.site3d import TERRAIN

DATA = Path(__file__).resolve().parent.parent / "data"
VIEW_2D = dict(latitude=36.0110, longitude=126.6690, zoom=14.3, pitch=0, bearing=0)
VIEW_3D = dict(latitude=36.0085, longitude=126.6700, zoom=14.6, pitch=55, bearing=-20)


TERRAIN_MAX_ZOOM = 15      # 지형 타일(terrarium)이 있는 마지막 확대 단계


def imagery_max_zoom(texture: str) -> int:
    """배경 영상이 실제 해상도를 갖는 마지막 확대 단계.

    Esri: 장항 현장에서 18단계(약 0.5 m/픽셀)까지 실제 영상, 19단계는 18단계를 늘린 영상 (2026-12-06 타일 확인).
    VWorld: 같은 이유로 18단계까지만 쓴다. Sentinel-2는 원자료가 10 m라 15단계로 충분하다.
    """
    return 18 if ("arcgisonline" in texture or "vworld" in texture) else TERRAIN_MAX_ZOOM


def terrain(texture: str, exag: float = 0.0) -> pdk.Layer:
    """exag=0이면 평평한 위성영상 바닥(2D), 1 이상이면 실제 지형 기복(3D).

    평평한 바닥은 고도가 모두 0이라(계수 0) 지형 타일이 필요 없다. 그래서 영상 타일을 고도 자리에도 넣어
    지형 타일이 끝나는 15단계에 묶이지 않고 영상의 최대 해상도까지 불러온다.
    타일 한 장을 화면 256픽셀로 그려(기본 512) 한 단계 더 선명한 타일을 쓴다.
    """
    k = max(exag, 0.0)
    dec = {"rScaler": 256 * k, "gScaler": k, "bScaler": k / 256, "offset": -32768 * k}
    flat = k == 0
    return pdk.Layer("TerrainLayer", id="terrain", elevation_data=pdk.types.String(texture if flat else TERRAIN),
                     texture=pdk.types.String(texture), elevation_decoder=dec,
                     max_zoom=imagery_max_zoom(texture) if flat else TERRAIN_MAX_ZOOM, tile_size=256,
                     pickable=False)


def grid_cells(df, cell_m: int, layer_id="cells", extruded=False, height_col=None, pickable=True, opacity=0.75):
    return pdk.Layer("GridCellLayer", id=layer_id, data=df, get_position="pos", cell_size=cell_m,
                     get_fill_color="fill", extruded=extruded, get_elevation=height_col or 0,
                     elevation_scale=1, pickable=pickable, opacity=opacity, auto_highlight=pickable)


def contour_layer(df):
    return pdk.Layer("PathLayer", id="contours", data=df, get_path="path", get_color="color",
                     width_min_pixels=2, pickable=True)


def landmarks(z: float = 3) -> list[pdk.Layer]:
    refs = json.loads((DATA / "reference_features.geojson").read_text(encoding="utf-8"))
    layers = []
    for f in refs["features"]:
        name = f["properties"]["name"]
        if f["geometry"]["type"] == "Point":
            lon, lat = f["geometry"]["coordinates"]
            layers += [pdk.Layer("ScatterplotLayer", id="landmark", data=[{"pos": [lon, lat], "label": name}],
                                 get_position="pos", get_radius=14, get_fill_color=[255, 255, 255],
                                 get_line_color=[0, 0, 0], stroked=True, line_width_min_pixels=2, pickable=True),
                       pdk.Layer("TextLayer", id="landmark-text", data=[{"pos": [lon, lat], "text": "전망산(굴뚝)"}],
                                 get_position="pos", get_text="text", get_size=14, get_color=[255, 255, 255],
                                 get_pixel_offset=[0, -18], background=True, get_background_color=[0, 0, 0, 170],
                                 character_set=pdk.types.String("auto"))]
        else:
            ring = f["geometry"]["coordinates"][0]
            layers.append(pdk.Layer("PathLayer", id="forest", data=[{"path": [[x, y, z] for x, y in ring],
                                                                     "label": name}],
                                    get_path="path", get_color=[255, 255, 255], width_min_pixels=2, pickable=True))
    return layers


def deck(layers, view: dict, tooltip_key="label") -> pdk.Deck:
    return pdk.Deck(layers=layers, initial_view_state=pdk.ViewState(**view), map_provider=None, map_style=None,
                    tooltip={"text": "{" + tooltip_key + "}"})


def legend_html(items: list[tuple[str, list]]) -> str:
    chips = "".join(f'<span style="display:inline-flex;align-items:center;margin-right:14px">'
                    f'<span style="width:14px;height:14px;border-radius:3px;margin-right:5px;'
                    f'background:rgba({c[0]},{c[1]},{c[2]},0.9)"></span>{name}</span>' for name, c in items)
    return f'<div style="font-size:13px;margin:4px 0 2px">{chips}</div>'


def ratio_legend() -> str:
    return legend_html([(name, rgba) for _, name, rgba in CLASSES])
