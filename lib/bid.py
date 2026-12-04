"""v2 입찰가 검토: 원가 분포 + 지체상금 → 입찰가별 손실 확률.

손실 = 입찰가 < 원가 + 지체상금. 지체상금 = 입찰가 × 하루 요율 × 늦은 날수 (상한 있음).
도구는 입찰가를 정하지 않는다. 입찰가를 바꿨을 때의 손실 확률과 기대 이익만 보여준다.
"""
import numpy as np

DAYS_PER_MONTH = 365 / 12


def penalty(bid: float, late_months: np.ndarray, rate_per_day: float, cap_ratio: float) -> np.ndarray:
    late_days = np.clip(late_months, 0, None) * DAYS_PER_MONTH
    return np.minimum(bid * rate_per_day * late_days, bid * cap_ratio)


def loss_range(bid: float, cost: np.ndarray, late_months: np.ndarray, rate_per_day: float, cap_ratio: float) -> dict:
    """입찰가 하나의 손실 확률 범위 (검증 E04). 분모는 전체 N회.
    원가가 정해지지 않은 회차(NaN, 예: 안정화 실패 미해결)는 손실인지 알 수 없어 하한에서는 손실 아님, 상한에서는 손실로 센다.
    기대 이익은 미정 회차가 있으면 NaN, 정해진 회차만의 평균은 profit_mean_known(조건부)으로 따로 준다."""
    cost = np.asarray(cost, float)
    if cost.size == 0:
        raise ValueError("빈 원가 표본")
    profit = bid - cost - penalty(bid, late_months, rate_per_day, cap_ratio)
    und = np.isnan(profit)
    loss = ~und & (profit < 0)
    return {"lo": float(loss.mean()), "hi": float((loss | und).mean()), "undetermined": float(und.mean()),
            "profit_mean": float(profit.mean()) if not und.any() else float("nan"),
            "profit_mean_known": float(profit[~und].mean()) if (~und).any() else float("nan")}


def loss_probability(bid: float, cost: np.ndarray, late_months: np.ndarray, rate_per_day: float,
                     cap_ratio: float) -> tuple[float, float]:
    """(손실 확률 상한, 기대 이익). 미정 회차는 손실로 보는 보수적 상한 (범위가 필요하면 loss_range)."""
    r = loss_range(bid, cost, late_months, rate_per_day, cap_ratio)
    return r["hi"], r["profit_mean"]


def curve(bids: np.ndarray, cost, late_months, rate_per_day, cap_ratio) -> list[tuple[float, float, float]]:
    return [(float(b), *loss_probability(float(b), cost, late_months, rate_per_day, cap_ratio)) for b in bids]


def bid_for_loss(target: float, cost, late_months, rate_per_day, cap_ratio) -> float:
    """손실 확률(상한)이 target 이하가 되는 가장 낮은 입찰가 (이분 탐색). 원가가 모두 미정이거나 탐색 상한에서도 목표를
    못 맞추면(미정 회차 비율이 target보다 크면) NaN = '정할 수 없음'. 항상 숫자를 돌려주지 않는다."""
    cost = np.asarray(cost, float)
    if not np.isfinite(cost).any():
        return float("nan")
    lo, hi = float(np.nanmin(cost)) * 0.5, float(np.nanmax(cost)) * 3 + 1
    if loss_probability(hi, cost, late_months, rate_per_day, cap_ratio)[0] > target:
        return float("nan")
    for _ in range(60):
        mid = (lo + hi) / 2
        p, _ = loss_probability(mid, cost, late_months, rate_per_day, cap_ratio)
        lo, hi = (mid, hi) if p > target else (lo, mid)
    return hi
