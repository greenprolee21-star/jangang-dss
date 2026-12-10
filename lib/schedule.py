"""v2 공정·기간: 물량 ÷ 처리 속도 → 공법별 소요 개월.

가정 (data/v2/general_params.csv, 화면에서 바꿀 수 있음)
- 공법마다 장비·인력이 따로 있어 서로 다른 공법은 동시에 진행한다
- 같은 공법끼리는 구역을 순서대로 처리한다
- 세척 불합격토(세립분·슬러지 + 세척 뒤 기준 초과 조립분)의 반출은 반출 공정에 더해진다
- 착수·준비 기간을 전체 공정 앞에 더한다
"""
import numpy as np


def months_by_rate(quantity, rate_per_hour: float, hours_per_day: float, days_per_month: float,
                   units: int = 1) -> np.ndarray:
    """물량(톤 또는 m³) ÷ (시간당 처리량 × 하루 가동 시간 × 월 가동일 × 장비 수)."""
    per_month = rate_per_hour * hours_per_day * days_per_month * max(int(units), 1)
    return np.asarray(quantity, dtype=float) / per_month


def total_months(group_months: list[np.ndarray], mobilization_months: float, n: int) -> np.ndarray:
    """공법 묶음별 개월(뽑기마다) → 전체 공기. 서로 다른 공법은 동시에 진행한다."""
    if not group_months:
        return np.full(n, float(mobilization_months))
    stacked = np.vstack([np.broadcast_to(np.asarray(g, dtype=float), (n,)) for g in group_months])
    return mobilization_months + stacked.max(axis=0)
