"""three.js 3D 장면을 Streamlit에 넣는다. 수치(지형·농도 변화·계수)는 Python 모형에서 만들어 JSON으로 넘긴다.

three.js r160 (MIT, https://github.com/mrdoob/three.js)를 jsDelivr CDN에서 불러온다.
"""
import json
import math
from pathlib import Path

import numpy as np
import streamlit.components.v1 as components

from lib import buildings as bld
from lib import raster, remediation as rem

JS = Path(__file__).resolve().parent / "three"
THREE_VER = "0.160.0"

HEAD = f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css">
<script type="importmap">{{"imports": {{
  "three": "https://cdn.jsdelivr.net/npm/three@{THREE_VER}/build/three.module.js",
  "three/addons/": "https://cdn.jsdelivr.net/npm/three@{THREE_VER}/examples/jsm/"}}}}</script>
<style>
html,body{{margin:0;height:100%;background:#070d1a;font-family:Pretendard,sans-serif;overflow:hidden}}
#root{{position:relative;width:100%;height:100%;border-radius:16px;overflow:hidden}}
.labels{{position:absolute;top:0;left:0}}
.lbl{{font-size:12px;font-weight:700;color:#0f172a;background:rgba(255,255,255,.88);padding:3px 8px;border-radius:999px;
  box-shadow:0 2px 8px rgba(0,0,0,.25);white-space:nowrap;pointer-events:none}}
.lbl.mark{{background:#0f172a;color:#fde68a}} .lbl.axis{{background:rgba(15,23,42,.8);color:#e2e8f0;font-weight:600}}
.lbl.tag{{background:#fef3c7;color:#78350f}}
#ui{{position:absolute;left:14px;top:14px;width:290px;background:rgba(7,13,26,.82);backdrop-filter:blur(8px);
  border:1px solid rgba(148,163,184,.25);border-radius:14px;padding:12px 14px;color:#e2e8f0;font-size:13px}}
#ui h3{{margin:0 0 4px;font-size:15px;color:#f8fafc}} #ui .muted{{color:#94a3b8;font-size:11.5px}}
#ui .row{{display:flex;align-items:center;gap:8px;margin:8px 0}}
#year{{flex:1;accent-color:#2dd4bf}} #play{{background:linear-gradient(135deg,#14b8a6,#6366f1);color:#fff;border:0;
  border-radius:8px;padding:5px 10px;font-weight:700;cursor:pointer}}
#yr{{font-weight:800;font-size:18px;color:#5eead4;min-width:58px;text-align:right}}
#stage{{background:rgba(45,212,191,.12);border-left:3px solid #2dd4bf;padding:6px 8px;border-radius:0 8px 8px 0;margin:6px 0 8px;min-height:34px}}
.bar{{margin:6px 0}} .bar .t{{display:flex;justify-content:space-between;font-size:12px}}
.bar .track{{height:8px;background:#1e293b;border-radius:999px;overflow:hidden;margin-top:3px}}
.bar .fill{{height:100%;border-radius:999px;transition:width .2s}}
#counters div{{display:flex;justify-content:space-between;font-size:12px;margin-top:4px}} #counters b{{color:#f8fafc}}
#info{{position:absolute;right:14px;bottom:12px;font-size:11px;color:#cbd5e1;background:rgba(7,13,26,.7);padding:4px 8px;border-radius:8px}}
.lbl.part{{background:#0f172a;color:#5eead4;border:1px solid #2dd4bf}}
#panel{{display:none;position:absolute;right:14px;top:14px;bottom:44px;width:330px;overflow-y:auto;background:rgba(7,13,26,.88);
  backdrop-filter:blur(10px);border:1px solid rgba(148,163,184,.25);border-radius:16px;padding:14px 16px;color:#e2e8f0;font-size:13px}}
#panel .ph{{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}}
#panel h3{{margin:0;font-size:16px;color:#f8fafc;line-height:1.3}} #panel .idea{{color:#cbd5e1;font-size:12.5px;margin:6px 0 10px}}
#panel button{{border:0;border-radius:9px;padding:7px 11px;font-weight:700;cursor:pointer;font-family:inherit;
  background:linear-gradient(135deg,#14b8a6,#6366f1);color:#fff}}
#panel button.ghost,#panel #close{{background:#1e293b;color:#cbd5e1}} #panel .btns{{display:flex;gap:6px;margin-bottom:6px}}
#panel .sec{{margin:14px 0 6px;font-weight:800;color:#5eead4;font-size:13px}}
#panel .grid{{display:grid;grid-template-columns:1fr 1fr;gap:6px}}
#panel .grid div{{background:rgba(30,41,59,.7);border-radius:10px;padding:7px 9px}}
#panel .grid span{{display:block;font-size:11px;color:#94a3b8}} #panel .grid b{{font-size:14.5px;color:#f8fafc}}
#panel b.pos{{color:#4ade80}} #panel b.neg{{color:#fb923c}}
#panel .sub{{font-size:11px;color:#94a3b8;margin:10px 0 4px}}
#panel .months{{position:relative;display:flex;align-items:flex-end;gap:3px;height:90px;padding-bottom:14px}}
#panel .mb{{flex:1;height:100%;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;position:relative}}
#panel .mb .gen{{width:100%;background:linear-gradient(180deg,#fbbf24,#f97316);border-radius:4px 4px 0 0}}
#panel .mb span{{position:absolute;bottom:-14px;font-size:9.5px;color:#94a3b8}}
#panel .dline{{position:absolute;left:0;right:0;border-top:2px dashed #60a5fa}}
#panel .dline em{{position:absolute;right:0;top:-15px;font-size:10px;color:#93c5fd;font-style:normal}}
#panel .comps div{{border-left:3px solid #2dd4bf;padding:4px 8px;margin:6px 0;background:rgba(30,41,59,.5);border-radius:0 8px 8px 0}}
#panel .comps span{{float:right;color:#94a3b8;font-size:11.5px}} #panel .comps p{{margin:2px 0 0;color:#cbd5e1;font-size:11.5px}}
#panel .foot{{margin-top:10px;font-size:10.5px;color:#64748b}}
</style></head><body><div id="root">"""


def _html(payload: dict, body: str, script: str) -> str:
    common = (JS / "common.js").read_text(encoding="utf-8")
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return (HEAD + body + "</div>"
            f'<script id="payload" type="application/json">{data}</script>'
            f'<script type="module">{common}\n{script}</script></body></html>')


# ---------------- 시설 장면 ----------------
def buildings_scene(keys, focus, lats, lons, elev, info: dict, height=640):
    lat_c = float(np.mean([bld.FACILITIES[k]["center"][0] for k in bld.FACILITIES]))
    lon_c = float(np.mean([bld.FACILITIES[k]["center"][1] for k in bld.FACILITIES]))
    i_c, j_c = int(np.argmin(abs(lats - lat_c))), int(np.argmin(abs(lons - lon_c)))
    half = 85                                                    # 격자 칸 (10 m) → 약 1.7 km 창 (전망산 포함)
    i0, i1 = max(0, i_c - half), min(len(lats) - 1, i_c + half)
    j0, j1 = max(0, j_c - half), min(len(lons) - 1, j_c + half)
    win = elev[i0:i1 + 1, j0:j1 + 1]
    lat0, lon0 = float((lats[i0] + lats[i1]) / 2), float((lons[j0] + lons[j1]) / 2)
    m_lon = 111320 * math.cos(math.radians(lat0))
    to_xz = lambda la, lo: [round((lo - lon0) * m_lon, 2), round(-(la - lat0) * 111320, 2)]
    facs = [{"key": k, "x": to_xz(*bld.FACILITIES[k]["center"])[0], "z": to_xz(*bld.FACILITIES[k]["center"])[1],
             "rot": bld.FACILITIES[k]["rot"]} for k in keys]
    dl = bld.WETLAND_DECK
    r = dl["radius_m"]
    deck = [[round(to_xz(*dl["center"])[0] + r * 1.3 * math.cos(a), 2), round(to_xz(*dl["center"])[1] - r * math.sin(a), 2)]
            for a in np.linspace(0, 2 * math.pi, 40)]
    xs = [f["x"] for f in facs] or [0]
    zs = [f["z"] for f in facs] or [0]
    payload = {"dem": {"w": int(win.shape[1]), "h": int(win.shape[0]), "step": 10.0,
                       "elev": [round(float(v), 1) for v in win.ravel()]},
               "facilities": facs, "deck": deck, "focus": focus, "info": info,
               "center": [float(np.mean(xs)), float(np.mean(zs))],
               "landmarks": [{"name": "전망산 (구 제련소 굴뚝 위치)", "x": to_xz(36.00755, 126.66426)[0],
                              "z": to_xz(36.00755, 126.66426)[1]}]}
    body = ('<div id="panel"></div>'
            '<div id="info">건물을 클릭하면 확대·구성 보기 · 드래그 회전 · 휠 확대 · 실제 지형(AWS Terrain Tiles)</div>')
    components.html(_html(payload, body, (JS / "buildings.js").read_text(encoding="utf-8")), height=height)


# ---------------- 치유 과정 장면 ----------------
STAGES = {
    "A": [(0, "울타리·안내판 설치, 출입 관리 시작"), (0.3, "표면에 풀을 심어 흙이 날리거나 묻지 않게 덮음"),
          (1, "관리 유지: 흙 속 중금속은 그대로, 사람이 닿는 기회만 줄어듦")],
    "B": [(0, "트랙터 살포기로 철산화물·바이오차를 뿌림"), (0.5, "로터리로 표토 0~15 cm와 고르게 섞음"),
          (1, "중금속이 흙에 붙잡혀 생물이 흡수할 수 있는 양이 줄어듦 (총량은 그대로)"), (2, "풀이 자라 표면 안정")],
    "C": [(0, "봄: 고사리(Pteris vittata) 모종을 줄지어 심음"), (0.3, "여름: 잎이 자라며 뿌리로 비소를 빨아올림"),
          (0.75, "가을: 지상부를 베어 수확 → 바이오리파이너리로 운반"), (1, "이듬해 다시 자라며 해마다 반복")],
    "D": [(0, "굴착기로 오염 표토를 파냄"), (0.4, "세척 드럼에서 인산염 용액으로 씻어 비소를 분리"),
          (0.8, "나온 세척수는 막(멤브레인)으로 걸러 재사용"), (2, "씻은 흙을 되메움 (일부 비소는 남음)")],
    "E": [(0, "차단 섬유층을 깔고 깨끗한 흙을 덮음"), (1, "덮개 위에 태양광 패널 설치 · 노출 경로 차단")],
}


def remediation_scene(method, ratio_mean, params, height=620):
    years = list(range(0, 21))
    tot, exp = [], []
    for t in years:
        f_tot, f_exp = rem.factors(method, t, params)
        tot.append(round(ratio_mean * f_tot, 3))
        exp.append(round(ratio_mean * f_exp, 3))
    v = params["v"]
    counters = []
    if method == "C":
        counters = [("빼낸 비소 (누적)", [round(v["PTERIS_REMOVAL"] * t * 0.01, 2) for t in years], "kg/ha"),
                    ("수확 바이오매스 (누적)", [round(v["BIOMASS_Y"] * t, 1) for t in years], "t/ha"),
                    ("바이오매스 열에너지 (누적)", [round(v["BIOMASS_Y"] * t * 1000 * v["BIOMASS_LHV"] / 3600, 1) for t in years], "MWh/ha")]
    if method == "D":
        vol = 10000 * v["ROOT_DEPTH"]
        counters = [("세척한 흙 (1 ha당)", [round(min(t / v["WASH_START"], 1) * vol) for t in years], "m³"),
                    ("비소 제거율", [round(v["WASH_EFF"] * 100 * (t >= v["WASH_START"]), 1) for t in years], "%", True)]
    if method == "B":
        counters = [("생물접근성 비소 저감", [round(v["STAB_R"] * 100 * (t >= 1), 1) for t in years], "%", True)]
    payload = {"method": method, "years": years, "total": tot, "expo": exp, "subRatio": 0.5,
               "stages": STAGES[method], "counters": counters, "washStart": float(v["WASH_START"]),
               "stops": [[s, list(c)] for s, c in raster.RATIO_STOPS]}
    body = f"""<div id="ui"><h3>{method}. {rem.METHODS[method]}</h3>
<div class="muted">흙 단면 블록 30 m × 30 m · 깊이는 그림용으로 과장</div>
<div class="row"><button id="play">▶ 재생</button><input id="year" type="range" min="0" step="0.05" value="0"><span id="yr">0년</span></div>
<div id="stage"></div>
<div class="bar" id="b-total"><div class="t"><span>흙 속 총량 (기준 대비)</span><span class="val"></span></div><div class="track"><div class="fill"></div></div></div>
<div class="bar" id="b-expo"><div class="t"><span>노출 (사람·생물이 닿는 정도)</span><span class="val"></span></div><div class="track"><div class="fill"></div></div></div>
<div id="counters"></div>
<div class="muted" style="margin-top:8px">숫자는 모형 계수(⑤ 단계)로 계산 · 장비·식물 모습은 개념 그림</div></div>
<div id="info">드래그 회전 · 휠 확대 · 앞 단면에서 흙 층과 뿌리를 볼 수 있어요</div>"""
    components.html(_html(payload, body, (JS / "remediation.js").read_text(encoding="utf-8")), height=height)
