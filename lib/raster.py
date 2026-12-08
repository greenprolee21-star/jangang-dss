"""격자 값을 매끈한 반투명 이미지로 그려 지도에 덮는다 (사각 칸 대신 부드러운 히트맵).

- 색은 연속 그라데이션, 바다(NaN)는 투명
- 3배 업샘플(쌍선형)으로 칸 경계를 없앤다
- 등농도선은 은은한 빛번짐(굵은 반투명 + 가는 선)으로 그린다
- 3D는 '이 배수 이상인 곳'을 계단식으로 쌓아 올린 등고선 모형(웨딩케이크)으로 보여준다
"""
import base64
import io
import math

import contourpy
import numpy as np
import pydeck as pdk
from PIL import Image
from scipy.ndimage import zoom

# (값, RGB) 정지점
RATIO_STOPS = [(0.3, (16, 185, 129)), (1.0, (45, 212, 191)), (1.0001, (250, 204, 21)), (2, (251, 146, 60)),
               (5, (239, 68, 68)), (10, (192, 38, 211)), (20, (88, 28, 135))]
PROB_STOPS = [(0, (59, 130, 246)), (0.5, (241, 245, 249)), (1, (239, 68, 68))]
UNC_STOPS = [(1, (56, 189, 248)), (1.6, (167, 139, 250)), (2.5, (244, 114, 182))]
RATIO_LEVELS = [1, 2, 5, 10]


def _interp(stops, v, log=False):
    xs = np.array([s[0] for s in stops], float)
    cs = np.array([s[1] for s in stops], float)
    if log:
        xs, v = np.log(xs), np.log(np.clip(v, 1e-6, None))
    out = np.stack([np.interp(v, xs, cs[:, k]) for k in range(3)], axis=-1)
    return out


def image_url(values: np.ndarray, kind: str, alpha: int = 190, up: int = 3) -> str:
    v = np.where(np.isnan(values), np.nan, values)
    mask = ~np.isnan(v)
    filled = np.where(mask, v, np.nanmedian(v))
    big = zoom(filled, up, order=1)
    soft = np.clip((zoom(mask.astype(float), up, order=1) - 0.25) / 0.5, 0, 1)   # 해안선 가장자리를 부드럽게
    stops, log = {"ratio": (RATIO_STOPS, True), "prob": (PROB_STOPS, False), "unc": (UNC_STOPS, False)}[kind]
    rgb = _interp(stops, big, log)
    a = (soft * alpha)[..., None]
    img = np.concatenate([rgb, a], axis=-1).astype(np.uint8)[::-1]      # 북쪽이 위
    buf = io.BytesIO()
    Image.fromarray(img, "RGBA").save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def smooth_classes(classes: np.ndarray, up: int = 4) -> np.ndarray:
    """정수 격자를 up배 잘게 나눠 경계의 계단을 사선으로 다듬는다 (화면 표시용, 계산 격자는 그대로).

    구역마다 0/1 지도를 3차 보간으로 늘린 뒤 가장 큰 값의 구역을 고른다. 칸 중심은 늘 원래 구역이라
    외딴 칸 하나도 사라지지 않고(둥근 점으로 남음), 경계만 둥근 선이 된다.
    """
    keys = np.unique(classes)
    stack = np.stack([zoom((classes == k).astype(np.float32), up, order=3, grid_mode=True, mode="nearest")
                      for k in keys])
    return keys[stack.argmax(axis=0)]


def class_image_url(classes: np.ndarray, colors: dict, alpha: int = 200, up: int = 4) -> str:
    """정수 구역 격자(0 = 칠하지 않음) → 반투명 PNG. colors = {구역 번호: (R, G, B)}. 경계는 smooth_classes로 다듬는다."""
    classes = smooth_classes(classes, up) if up > 1 else classes
    h, w = classes.shape
    img = np.zeros((h, w, 4), np.uint8)
    for k, rgb in colors.items():
        m = classes == k
        img[m, :3] = rgb
        img[m, 3] = alpha
    buf = io.BytesIO()
    Image.fromarray(img[::-1], "RGBA").save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def bitmap(url: str, lats, lons, layer_id="heat") -> pdk.Layer:
    d_lat, d_lon = (lats[1] - lats[0]) / 2, (lons[1] - lons[0]) / 2
    return pdk.Layer("BitmapLayer", id=layer_id, image=pdk.types.String(url),
                     bounds=[float(lons[0] - d_lon), float(lats[0] - d_lat), float(lons[-1] + d_lon),
                             float(lats[-1] + d_lat)], opacity=1.0)


def color_of(kind: str, v: float) -> list[int]:
    stops, log = {"ratio": (RATIO_STOPS, True), "prob": (PROB_STOPS, False), "unc": (UNC_STOPS, False)}[kind]
    return [int(x) for x in _interp(stops, np.array([v]), log)[0]]


def glow_contours(lats, lons, ratio) -> list[pdk.Layer]:
    z = np.where(np.isnan(ratio), 0, ratio)
    gen = contourpy.contour_generator(x=lons, y=lats, z=z)
    rows = []
    for lv in RATIO_LEVELS:
        c = color_of("ratio", lv * 1.05)
        for line in gen.lines(lv):
            if len(line) > 3:
                rows.append({"path": line.tolist(), "label": f"기준 {lv}배 등농도선", "c": c + [255], "g": c + [70]})
    return [pdk.Layer("PathLayer", id="contour-glow", data=rows, get_path="path", get_color="g",
                      width_min_pixels=9, pickable=False, cap_rounded=True, joint_rounded=True),
            pdk.Layer("PathLayer", id="contours", data=rows, get_path="path", get_color="c",
                      width_min_pixels=2, pickable=True, cap_rounded=True, joint_rounded=True)]


def terraces(lats, lons, ratio, step_m: float = 28) -> pdk.Layer:
    """기준 1·2·5·10배 이상 구역을 층층이 쌓은 3D 등고선 모형."""
    z = np.where(np.isnan(ratio), 0, ratio)
    gen = contourpy.contour_generator(x=lons, y=lats, z=z, fill_type="OuterOffset")
    rows = []
    levels = [0.0001] + RATIO_LEVELS
    for n, lv in enumerate(levels):
        polys, offsets = gen.filled(lv, 1e9)
        c = color_of("ratio", max(lv, 0.5) * (1.05 if lv >= 1 else 1))
        for pts, off in zip(polys, offsets):
            rings = [pts[off[k]:off[k + 1]].tolist() for k in range(len(off) - 1)]
            if len(rings[0]) > 3:
                rows.append({"polygon": rings, "h": (n + 1) * step_m, "fill": c + [235],
                             "label": "기준 이하 포함 전체" if lv < 1 else f"기준 {lv}배 이상"})
    return pdk.Layer("PolygonLayer", id="terraces", data=rows, get_polygon="polygon", get_elevation="h",
                     get_fill_color="fill", extruded=True, wireframe=False, pickable=True, auto_highlight=True,
                     material={"ambient": 0.45, "diffuse": 0.6, "shininess": 40, "specularColor": [60, 64, 70]})


def dim(lats, lons, alpha=95) -> pdk.Layer:
    """위성영상을 살짝 어둡게 덮어 데이터가 돋보이게 한다."""
    box = [[float(lons[0]) - .01, float(lats[0]) - .01], [float(lons[-1]) + .01, float(lats[0]) - .01],
           [float(lons[-1]) + .01, float(lats[-1]) + .01], [float(lons[0]) - .01, float(lats[-1]) + .01]]
    return pdk.Layer("PolygonLayer", id="dim", data=[{"polygon": box}], get_polygon="polygon",
                     get_fill_color=[2, 6, 23, alpha], pickable=False)


def gradient_css(kind: str) -> str:
    stops, log = {"ratio": (RATIO_STOPS, True), "prob": (PROB_STOPS, False), "unc": (UNC_STOPS, False)}[kind]
    xs = [s[0] for s in stops]
    lo, hi = (math.log(xs[0]), math.log(xs[-1])) if log else (xs[0], xs[-1])
    parts = []
    for x, c in stops:
        t = ((math.log(x) if log else x) - lo) / (hi - lo)
        parts.append(f"rgb{c} {t * 100:.1f}%")
    return "linear-gradient(90deg," + ",".join(parts) + ")"
