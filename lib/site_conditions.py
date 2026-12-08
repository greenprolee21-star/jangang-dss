"""v2 발주 조건: 정화 구역별 물량(m³)·농도·목표 기준.

v2는 "물량은 발주처가 정확히 알고 고시한다"고 가정한다. 장항에는 실제 발주 문서가 없으므로,
시연용 발주 조건을 비소 농도 지도에서 만든다. 지도는 두 가지다.
- 추정 지도(기본, kriged_as_plume): 타코마 실측에서 배운 확산 모양 + 장항 실측 110점·숲 비율로 맞춘 회귀
- 가상 시료 지도(kriged_as): v1 가상 시료 80점의 정규 크리깅
- 구역 = 예측 농도가 우려기준을 넘는 칸을 농도 단계(기준 1~2배, 2배~대책기준(3배), 대책기준 초과)로 나눈 것
- 물량 = 구역 면적 × 정화 깊이(가정값, data/v2/assumptions.csv)
- 구역 안 농도 분포 = 그 구역 칸들의 예측 농도 (기준 달성 확률 계산에 쓴다)
실제 발주에서는 이 표를 발주 문서의 구역별 물량·농도로 바꿔 넣는다.
"""
from dataclasses import dataclass

import numpy as np

from lib import field, plume

# 구역 경계는 토양환경보전법 기준에 맞춘다 (2026-12-07): 우려기준(비소 1지역 25 mg/kg)의 2배와, 대책기준(75 mg/kg = 우려기준의
# 3배, 시행규칙 별표 7). 위해성 기반 정화목표는 대책기준을 넘을 수 없어(위해성평가 지침) 대책기준 초과 구역은 총농도를 낮춰야 한다.
COUNTER_RATIO = 3.0        # 비소 1지역 대책기준 ÷ 우려기준 = 75 ÷ 25 (general_params AS_COUNTER_STD와 맞는지 테스트로 확인)
BANDS = [  # (구역 id, 이름, 기준 대비 하한 배수, 상한 배수)
    ("Z1", "구역 1 · 기준 1~2배", 1.0, 2.0),
    ("Z2", "구역 2 · 기준 2~3배 (대책기준 이하)", 2.0, COUNTER_RATIO),
    ("Z3", "구역 3 · 대책기준 초과", COUNTER_RATIO, np.inf),
]


@dataclass
class Zone:
    zone_id: str
    name: str
    area_ha: float
    volume_m3: float
    conc_mgkg: np.ndarray      # 구역 칸들의 예측 농도 (mg/kg)
    mask: np.ndarray           # 지도용 격자 마스크

    @property
    def mean_conc(self) -> float:
        return float(np.mean(self.conc_mgkg)) if len(self.conc_mgkg) else 0.0

    @property
    def p90_conc(self) -> float:
        return float(np.quantile(self.conc_mgkg, 0.9)) if len(self.conc_mgkg) else 0.0


def zones_from_kriging(conc: np.ndarray, standard: float, cell_ha: float, depth_m: float) -> list[Zone]:
    """예측 농도 격자 → 농도 단계별 구역. 바다(NaN)는 빠진다."""
    ratio = conc / standard
    out = []
    for zid, name, lo, hi in BANDS:
        m = (ratio > lo) & (ratio <= hi)
        m = np.where(np.isnan(ratio), False, m)
        area = float(m.sum() * cell_ha)
        out.append(Zone(zid, name, area, area * 10000 * depth_m, conc[m], m))
    return out


# ESA WorldCover 2021 분류 코드 중 흙을 퍼서 정화하는 대상이 아닌 땅 (lib/plume.py load_landcover와 같은 격자)
COVER_EXCLUDE = {50: "시가지", 80: "수면"}


def cover_excluded(conc: np.ndarray, standard: float, classes: np.ndarray, cell_ha: float,
                   codes: dict = COVER_EXCLUDE) -> tuple[np.ndarray, dict]:
    """토지피복이 codes인 칸을 뺀 농도 격자(NaN)와, 기준 초과 칸 중 뺀 면적(ha, 분류별).
    시가지(도로·건물·제련소 부지)는 포장·건물이 덮개 역할을 해 철거 때 따로 다루고, 수면은 흙이 아니라고 보는 가정."""
    assert classes.shape == conc.shape, "토지피복 격자가 농도 격자와 다르다"
    drop = np.isin(classes, list(codes))
    over = np.where(np.isnan(conc), False, conc > standard)
    area = {name: float((over & (classes == k)).sum() * cell_ha) for k, name in codes.items()}
    return np.where(drop, np.nan, conc), area


def kriged_as(samples, lats, lons, land) -> np.ndarray:
    """v1 크리깅(로그 농도 정규 크리깅)의 비소 예측 중앙값 격자."""
    k = field.krige(samples, "As", lats, lons, land)
    return np.exp(k["mu"])


def kriged_as_plume(lats, lons, land, basis: str = "forest") -> np.ndarray:
    """비교 부지(타코마)에서 배운 확산 모양 + 장항 실측 110점·숲 비율로 맞춘 비소 예측 중앙값 격자 (lib/plume.py)."""
    if basis == "sources":                       # 시설별 배출원 (lib/sources.py, 교수님 피드백 3 비교용)
        from lib import sources
        return sources.sources_map(lats, lons, land)["conc"]
    return plume.janghang_map(lats, lons, land, basis)["conc"]
