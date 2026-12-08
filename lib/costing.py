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


def wash_covers_fines(basis: str) -> bool:
    """세척 단가에 세립분·슬러지(세척하면 늘 나오는 고운 흙) 처분비가 들어 있는가.

    세척 불합격토 = 세립분·슬러지 + 씻어도 기준을 넘는 조립분. 둘을 나눠 본다 (2026-12-07 사용자 결정 "세립분만 단가 포함").
    - 장항(JANGHANG): 세립분 처분비는 들어 있다고 본다. 한국환경공단 2017은 굴착·세척 '정화단가' 235,660원/m³ × 12만 8,263 m³
      = 사업비 302억 2,600만 원으로 셈해 반출비를 따로 더하지 않았고(SRC-KECO2017), 세척 공정에서는 세립분이 늘 나오므로
      그 처분은 사업비 안에 있었다고 본다(해석, 계약 세부 내역 [미확인]).
    - 기준 초과 조립분의 반출비는 들어 있지 않다고 본다: 장항 사업은 기준까지 정화한 사업이라 '씻어도 기준을 넘는 흙을
      대량으로 실어 내는' 조건이 사업비에 없다. 예전 해석(불합격토 전부 포함)을 쓰면 구역 2처럼 흙의 97%가 불합격인
      조건에서도 세척 단가 23.6만 원/m³만 세어, 같은 모델의 반출 단가(약 88만 원/m³)보다 훨씬 싸게 97%를 반출하는
      모순이 생겼다 (2026-12-07 점검. 해석의 적용 한계는 2026-12-04 감사 5C에 이미 적혀 있었음).
    - FRTR: RACER 세척 비용표(SRC-FRTR-WASHPDF)에 잔류물 처분 항목이 없어 세립분도 반출 단가로 따로 센다 [미확인]."""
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
