"""치유 공법 시간 시뮬레이션: 기준 초과 칸에 공법을 적용했을 때 해마다 오염이 어떻게 줄어드는지 계산한다.

두 가지를 따로 본다.
- 총농도 배수: 흙 속 중금속 총량. 식물정화(서서히)와 토양세척(한 번에)만 줄인다
- 노출 배수: 사람·생물이 실제로 접하는 정도 = 총농도 × (1 − 생물이용 저감) × (1 − 노출 저감)
  안정화·피복·위해성 관리는 총량은 그대로 두고 이것을 줄인다

모형 계수는 data/model_params.csv에 있고, 화면에 출처 또는 '가정' 표시를 붙인다.
"""
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"

METHODS = {
    "A": "위해성 관리 유지",
    "B": "안정화 + 바이오차",
    "C": "식물정화 + 바이오매스 자원화",
    "D": "토양세척 + 세척수 막처리",
    "E": "피복 + 태양광",
}
HOW = {
    "A": "흙은 그대로 두고 출입 관리·식생 피복으로 사람이 흙에 닿는 기회를 줄입니다.",
    "B": "바이오차·안정화제를 섞어 중금속이 물이나 식물로 옮겨가지 않게 붙잡습니다. 총량은 그대로입니다.",
    "C": "중금속을 빨아들이는 식물(예: 고사리류)을 해마다 심고 베어 내 조금씩 빼냅니다. 느리지만 생태적입니다.",
    "D": "흙을 파내 물로 씻어 중금속을 분리하고, 나온 세척수는 막(멤브레인)으로 걸러 재사용합니다.",
    "E": "깨끗한 흙과 차단층으로 덮고 그 위에 태양광을 올립니다. 총량은 그대로지만 노출이 거의 없어집니다.",
}


UNIT_TO_MODEL = {"%": 0.01, "kg/m2·년": 10.0}   # 출처 단위 → 모형 단위 (비율, t/ha·년)


def load_params() -> pd.DataFrame:
    """value는 출처에 적힌 값·단위 그대로, v는 모형이 쓰는 단위. 파생값은 여기서 계산한다."""
    p = pd.read_csv(DATA / "model_params.csv").set_index("param_id")
    p["v"] = p["value"] * p["unit"].map(UNIT_TO_MODEL).fillna(1.0)
    if p.loc["PHYTO_K", "status"] == "derived":
        soil_mass_mg_m2 = p.loc["PTERIS_SITE_AS", "v"] * p.loc["SOIL_BD", "v"] * 1000 * p.loc["ROOT_DEPTH", "v"]
        k = p.loc["PTERIS_REMOVAL", "v"] / soil_mass_mg_m2
        p.loc["PHYTO_K", ["value", "v"]] = round(k, 5), k
    return p


def factors(method: str, t: float, p: pd.DataFrame) -> tuple[float, float]:
    """t년 뒤 (총농도 배율, 노출 배율)."""
    v = p["v"]
    if method == "A":
        return 1.0, 1 - v["MGMT_R"]
    if method == "B":
        return 1.0, (1 - v["STAB_R"]) if t >= 1 else 1.0
    if method == "C":
        return float(np.exp(-v["PHYTO_K"] * t)), float(np.exp(-v["PHYTO_K"] * t))
    if method == "D":
        f = (1 - v["WASH_EFF"]) if t >= v["WASH_START"] else 1.0
        return f, f
    if method == "E":
        return 1.0, (1 - v["COVER_R"]) if t >= 1 else 1.0
    raise ValueError(method)


def apply(ratio: np.ndarray, method: str, t: float, p: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """기준 초과 칸에만 공법을 적용한 (총농도 배수, 노출 배수) 격자."""
    total_f, expo_f = factors(method, t, p)
    target = ratio > 1
    total = np.where(target, ratio * total_f, ratio)
    expo = np.where(target, ratio * expo_f, ratio)
    return total, expo


def timeline(ratio: np.ndarray, cell_ha: float, p: pd.DataFrame, years: int = 20) -> pd.DataFrame:
    rows = []
    for m in METHODS:
        for t in range(years + 1):
            total, expo = apply(ratio, m, t, p)
            rows.append({"공법": f"{m}. {METHODS[m]}", "id": m, "연도": t,
                         "총농도 기준 초과 면적(ha)": float(np.nansum(total > 1) * cell_ha),
                         "노출 기준 초과 면적(ha)": float(np.nansum(expo > 1) * cell_ha)})
    return pd.DataFrame(rows)


def years_to_target(tl: pd.DataFrame, col: str, frac: float = 0.05) -> dict:
    """초과 면적이 처음의 frac 이하가 되는 해 (없으면 None)."""
    out = {}
    for m, g in tl.groupby("id"):
        start = g[col].iloc[0]
        hit = g[g[col] <= start * frac]
        out[m] = int(hit["연도"].iloc[0]) if len(hit) and start > 0 else None
    return out
