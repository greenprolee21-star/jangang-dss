"""v2 원가: 단가(범위) × 물량 → 원가 분포.

단가는 data/v2/unit_costs.csv의 범위에서 균등분포로 뽑는다. 업체는 이 표를 자기 단가로 바꿔 쓴다.
v2의 기본 단가는 국내 공법별 단가표가 없어 미국 FRTR(2006년 달러) 값을 참고값으로 쓴다.
환산: 2006년 달러 × (최근 CPI ÷ 2006년 CPI) × 원/달러 환율. 국가·연도가 달라 '참고용'이다.
"""
import numpy as np
import pandas as pd


def usd_to_krw_factor(general: pd.DataFrame, price_year: int | None) -> float:
    """price_year 달러 → 최근 연도 원화. 연도가 없으면 물가 보정 없이 환율만 곱한다."""
    g = general.set_index("param_id")["value"]
    fx = float(g["FX_KRW_PER_USD"])
    if price_year and int(price_year) == 2006:
        return fx * float(g["CPI_LATEST"]) / float(g["CPI_2006"])
    return fx


KEY = {"D": "WASH", "B": "STAB", "C": "PHYTO", "F": "DISP"}


def wash_covers_reject(basis: str) -> bool:
    """세척 단가에 '씻어도 기준을 못 맞춘 흙(세립분·슬러지 + 기준 초과 조립분)'의 처리비가 들어 있는가.

    장항(JANGHANG): 들어 있다. 한국환경공단 2017은 굴착·세척 '정화단가' 235,660원/m³ × 위해성평가 구역 12만 8,263 m³
    = 사업비 302억 2,600만 원으로 셈해, 정화단가 × 물량을 그 물량을 기준까지 정화하는 전체 사업비로 썼다(반출비를 따로
    더하지 않음, SRC-KECO2017). 그래서 불합격토 반출비를 또 더하면 이중 계상이라고 본다.
    단, 이것은 사업비 셈에서 나온 해석이다. 계약 세부 내역(불합격토·세립분 처분비가 어디까지 들었는지)은 확인하지 못했다
    [미확인]. 조건(불합격 비율·처분 방법)이 장항 사업과 크게 다르면 이 해석을 그대로 넓혀 쓰지 않는다.
    FRTR: 들어 있다는 근거가 없다. RACER 세척 비용표(SRC-FRTR-WASHPDF)는 플랜트·첨가제·운전·설계비만 있고 잔류물 처분
    항목이 없다 [미확인]. 그래서 불합격토는 반출 단가로 따로 센다."""
    return basis == "JANGHANG"


def select(costs: pd.DataFrame, basis: str) -> pd.DataFrame:
    """공법마다 한 줄: 고른 기준(FRTR 또는 JANGHANG)을 쓰고, 그 기준에 값이 없는 공법은 다른 기준 값으로 채운다."""
    rows = []
    for m, key in KEY.items():
        pick = costs[(costs["method"] == m) & (costs["basis"] == basis)]
        if pick.empty or pick[["low", "high"]].isna().all(axis=None):     # 그 기준에 값이 없으면 다른 기준 값을 쓴다
            pick = costs[(costs["method"] == m) & (costs["basis"] != basis)]
        rows.append(pick.iloc[0].to_dict() | {"cost_id": key})
    return pd.DataFrame(rows)


def draw_unit_costs(costs: pd.DataFrame, general: pd.DataFrame, n: int, rng: np.random.Generator,
                    basis: str = "FRTR") -> dict:
    """공법별 단가 뽑기 (원/단위). 반환: {WASH|STAB|PHYTO|DISP: (n,) 원}"""
    out = {}
    for r in select(costs, basis).itertuples():
        f = usd_to_krw_factor(general, None if pd.isna(r.price_year) else int(r.price_year)) \
            if r.currency == "USD" else 1.0
        lo, hi = float(r.low) * f, float(r.high) * f
        out[r.cost_id] = rng.uniform(lo, hi, n) if hi > lo else np.full(n, lo)
    return out
