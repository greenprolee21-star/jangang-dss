"""v2 입찰가 검토: 원가 분포 + 지체상금 → 입찰가별 손실 확률.

손실 = 입찰가 < 원가 + 지체상금. 지체상금 = 입찰가 × 하루 요율 × 늦은 날수 (상한 있음).
도구는 입찰가를 정하지 않는다. 입찰가를 바꿨을 때의 손실 확률과 기대 이익만 보여준다.
"""
import numpy as np

DAYS_PER_MONTH = 365 / 12


def penalty(bid: float, late_months: np.ndarray, rate_per_day: float, cap_ratio: float) -> np.ndarray:
    late_days = np.clip(late_months, 0, None) * DAYS_PER_MONTH
    return np.minimum(bid * rate_per_day * late_days, bid * cap_ratio)


def loss_probability(bid: float, cost: np.ndarray, late_months: np.ndarray, rate_per_day: float,
                     cap_ratio: float) -> tuple[float, float]:
    """(손실 확률, 기대 이익)"""
    profit = bid - cost - penalty(bid, late_months, rate_per_day, cap_ratio)
    return float((profit < 0).mean()), float(profit.mean())


def curve(bids: np.ndarray, cost, late_months, rate_per_day, cap_ratio) -> list[tuple[float, float, float]]:
    return [(float(b), *loss_probability(float(b), cost, late_months, rate_per_day, cap_ratio)) for b in bids]


def bid_for_loss(target: float, cost, late_months, rate_per_day, cap_ratio) -> float:
    """손실 확률이 target 이하가 되는 가장 낮은 입찰가 (이분 탐색)."""
    lo, hi = float(np.min(cost)) * 0.5, float(np.max(cost)) * 3 + 1
    for _ in range(60):
        mid = (lo + hi) / 2
        p, _ = loss_probability(mid, cost, late_months, rate_per_day, cap_ratio)
        lo, hi = (mid, hi) if p > target else (lo, mid)
    return hi
