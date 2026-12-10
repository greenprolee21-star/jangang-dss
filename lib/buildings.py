"""치유 후 토지이용 구상: 시설 개념 설계(3D 매스)와 에너지 수지.

건물 모양은 코드로 만든 개념 매스(층·테라스·녹색지붕·태양광 지붕)다. 실제 설계안이 아니다.
에너지는 실측 일사량(Open-Meteo) × 모형 계수(data/model_params.csv)로 계산한다.
"""
import math

import numpy as np

COLORS = {
    "glass": [143, 202, 230, 215], "wood": [196, 154, 108, 235], "concrete": [189, 189, 189, 235],
    "rust": [170, 94, 60, 235], "green_roof": [102, 187, 106, 245], "pv": [26, 45, 110, 250],
    "greenhouse": [224, 242, 241, 150], "steel": [120, 130, 140, 240],
}

# 시설 개념 (중심 좌표는 목업 구역 근처 육지, 회전은 남향 지붕을 고려한 각도)
FACILITIES = {
    "eco": {
        "name": "장항 에코센터 (방문자·생태교육센터)", "center": (36.0118, 126.6722), "rot": 20,
        "idea": "습지 쪽으로 세 단 내려가는 테라스형 건물. 지붕마다 정원을 두어 걸어 올라가며 습지를 내려다보고, "
                "맨 위 지붕은 태양광으로 덮는다. 원형 아트리움은 전시·교육 공간.",
        "use": "전시·교육", "parts": [
            ("box", (0, 0, 64, 18), 0, 12, "glass", True), ("box", (0, 0, 64 * .9, 18 * .8), 12, 0.8, "pv", False),
            ("box", (0, -20, 52, 18), 0, 8, "wood", True), ("box", (0, -20, 52, 18), 8, 0.6, "green_roof", False),
            ("box", (0, -40, 40, 18), 0, 4, "wood", True), ("box", (0, -40, 40, 18), 4, 0.6, "green_roof", False),
            ("circle", (38, -10, 11), 0, 14, "glass", True)]},
    "heritage": {
        "name": "제련소 산업유산 갤러리·전망대", "center": (36.0087, 126.6688), "rot": -10,
        "idea": "제련소 역사를 보여주는 긴 갤러리와, 전망산 굴뚝을 바라보는 30 m 전망탑. 갤러리 지붕은 태양광.",
        "use": "전시", "parts": [
            ("box", (0, 0, 84, 13), 0, 6, "rust", True), ("box", (0, 0, 84 * .92, 13 * .8), 6, 0.6, "pv", False),
            ("box", (50, 6, 9, 9), 0, 30, "steel", False), ("box", (50, 6, 14, 14), 30, 3, "glass", True)]},
    "biorefinery": {
        "name": "바이오리파이너리 파일럿·스마트 온실", "center": (36.0093, 126.6772), "rot": 0,
        "idea": "식물정화로 수확한 바이오매스를 처리하는 파일럿 공장과, 깨끗한 흙에서 작물을 키우는 시험 온실. "
                "중금속이 든 바이오매스는 식용으로 쓰지 않고 에너지·소재로만 쓴다.",
        "use": "연구·처리", "parts": [
            ("box", (-20, 0, 60, 30), 0, 7, "greenhouse", True), ("box", (30, 0, 26, 20), 0, 9, "concrete", True),
            ("box", (30, 0, 26 * .9, 20 * .85), 9, 0.6, "pv", False)]},
    "canopy": {
        "name": "태양광 캐노피 주차장", "center": (36.0128, 126.67165), "rot": 15,
        "idea": "방문객 주차장 위를 태양광 지붕으로 덮어 그늘과 전기를 함께 얻는다.",
        "use": "주차", "parts": [
            ("box", (0, 0, 84, 32), 3.6, 0.4, "pv", False)] + [
            ("box", (x, y, 0.6, 0.6), 0, 3.6, "steel", False) for x in (-36, -12, 12, 36) for y in (-12, 12)]},
}
WETLAND_DECK = {"name": "습지 관찰 데크 (산책로)", "center": (36.0103, 126.6688), "radius_m": 95}


def _poly(shape, dims, rot):
    if shape == "box":
        cx, cy, w, d = dims
        pts = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    else:
        cx, cy, r = dims
        pts = [(r * math.cos(a), r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 24, endpoint=False)]
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return [((cx + x) * c - (cy + y) * s, (cx + x) * s + (cy + y) * c) for x, y in pts]


def _area(poly):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]))) / 2


def geometry(keys, ground_fn) -> list[dict]:
    """선택 시설의 3D 블록 목록 (지도용)."""
    out = []
    for k in keys:
        f = FACILITIES[k]
        lat0, lon0 = f["center"]
        g = ground_fn(lat0, lon0)
        m_lon = 111320 * math.cos(math.radians(lat0))
        for shape, dims, base, h, mat, _ in f["parts"]:
            poly = _poly(shape, dims, f["rot"])
            out.append({"facility": f["name"], "polygon": [[lon0 + x / m_lon, lat0 + y / 111320, g + base] for x, y in poly],
                        "height": h, "fill": COLORS[mat], "label": f"{f['name']} · {mat}"})
    return out


def deck_path(ground_fn) -> dict:
    lat0, lon0 = WETLAND_DECK["center"]
    r = WETLAND_DECK["radius_m"]
    m_lon = 111320 * math.cos(math.radians(lat0))
    pts = [[lon0 + r * 1.3 * math.cos(a) / m_lon, lat0 + r * math.sin(a) / 111320, ground_fn(lat0, lon0) + 1.5]
           for a in np.linspace(0, 2 * math.pi, 40)]
    return {"path": pts, "label": WETLAND_DECK["name"], "length_m": 2 * math.pi * r * 1.15}


def summary(keys, params, irradiance_kwh_m2: float, biomass_ha: float) -> dict:
    """시설별 연면적·태양광 면적·발전량·수요·수용 인원과 합계."""
    v = params["v"]     # 모형 단위 (비율, t/ha·년)
    rows = []
    for k in keys:
        f = FACILITIES[k]
        gfa = pv = 0.0
        for shape, dims, base, h, mat, occupied in f["parts"]:
            a = _area(_poly(shape, dims, 0))
            if mat == "pv":
                pv += a
            if occupied:
                gfa += a * max(1, round(h / 4))
        gen = pv * irradiance_kwh_m2 * v["PV_EFF"] * v["PV_PR"] / 1000
        demand = gfa * v["EUI_EDU"] / 1000 if f["use"] != "주차" else 0.0
        people = int(gfa * 0.6 / v["OCC_M2"]) if f["use"] in ("전시·교육", "전시") else 0
        rows.append({"시설": f["name"], "연면적(m²)": round(gfa), "태양광 면적(m²)": round(pv),
                     "발전량(MWh/년)": round(gen, 1), "에너지 수요(MWh/년)": round(demand, 1),
                     "동시 수용(명)": people, "구상": f["idea"]})
    pv_total = sum(r["발전량(MWh/년)"] for r in rows)
    demand_total = sum(r["에너지 수요(MWh/년)"] for r in rows)
    biomass_mwh = biomass_ha * v["BIOMASS_Y"] * 1000 * v["BIOMASS_LHV"] / 3600 if "biorefinery" in keys else 0.0
    return {"rows": rows, "pv_mwh": pv_total, "demand_mwh": demand_total, "biomass_mwh_th": biomass_mwh,
            "self_suff": pv_total / demand_total if demand_total else None,
            "co2_t": pv_total * v["GRID_EF"], "people": sum(r["동시 수용(명)"] for r in rows)}


# 재료 → (구성요소 이름, 역할)
PART_INFO = {
    "glass": ("유리 외피·커튼월", "자연채광과 습지 조망. 층마다 슬래브 띠와 멀리언으로 나눈 유리벽"),
    "wood": ("목재 외장·루버", "직사광을 거르는 세로 루버와 따뜻한 외장"),
    "concrete": ("콘크리트 구조동", "설비·처리 공간을 담는 단단한 몸체"),
    "rust": ("내후성강(코르텐) 외피", "제련소의 산업 기억을 잇는 녹슨 철판 외장"),
    "green_roof": ("녹색지붕", "빗물 저류·단열·걸어 오르는 옥상 정원"),
    "pv": ("태양광 패널", "지붕·캐노피 위 발전 설비"),
    "greenhouse": ("유리 온실", "깨끗한 흙에서 작물·식물을 키우는 시험 공간"),
    "steel": ("철골 구조", "기둥·전망탑 격자·캐노피 지지"),
}
MODULE_M2 = 1.7          # 모형에 그린 모듈 1장 면적 (1.7 m × 1.0 m)


def details(key: str, params, irr_annual: float, irr_monthly: list[float]) -> dict:
    """시설 하나의 구성요소·태양광 사양·월별 발전·전력 수요."""
    v = params["v"]
    f = FACILITIES[key]
    comps, gfa, pv, floors = {}, 0.0, 0.0, 0
    for shape, dims, base, h, mat, occupied in f["parts"]:
        a = _area(_poly(shape, dims, 0))
        name, role = PART_INFO[mat]
        c = comps.setdefault(name, {"구성요소": name, "역할": role, "면적(m²)": 0.0, "개수": 0})
        c["면적(m²)"] += a
        c["개수"] += 1
        if mat == "pv":
            pv += a
        if occupied:
            n = max(1, round(h / 4))
            gfa += a * n
            floors = max(floors, n)
    kwp = pv * v["PV_EFF"]                                   # 표준조건 1 kW/m² 기준 설비용량
    gen = pv * irr_annual * v["PV_EFF"] * v["PV_PR"] / 1000
    monthly = [pv * m * v["PV_EFF"] * v["PV_PR"] / 1000 for m in irr_monthly]
    demand = gfa * v["EUI_EDU"] / 1000 if f["use"] != "주차" else 0.0
    return {"key": key, "name": f["name"], "idea": f["idea"], "use": f["use"],
            "components": [{**c, "면적(m²)": round(c["면적(m²)"])} for c in comps.values()],
            "gfa_m2": round(gfa), "floors": floors, "pv_m2": round(pv), "modules": int(pv // MODULE_M2),
            "kwp": round(kwp, 1), "gen_mwh": round(gen, 1), "yield_kwh_kwp": round(gen * 1000 / kwp) if kwp else 0,
            "monthly_mwh": [round(m, 2) for m in monthly], "demand_mwh": round(demand, 1),
            "demand_monthly_mwh": round(demand / 12, 2), "self_suff": gen / demand if demand else None,
            "net_mwh": round(gen - demand, 1), "co2_t": round(gen * v["GRID_EF"], 1),
            "people": int(gfa * 0.6 / v["OCC_M2"]) if f["use"] in ("전시·교육", "전시") else 0}
