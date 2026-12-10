"""v2 공법 효율의 불확실성 → 구역별 기준 달성 확률 (몬테카를로).

효율은 문헌에 보고된 값의 최소~최대 범위(data/v2/method_params.csv)에서 균등분포로 뽑는다.
균등분포는 '범위 안 어디든 같은 가능성'이라는 가정이다(분포 모양을 정할 근거가 아직 없음).

공법 (v2는 비소만 다룬다. 다른 금속은 효율 범위 자료가 없어 범위 밖)
- D 토양세척: 입도 분리 물질수지. 세립분·슬러지(투입의 WASH_FINES %)는 반출처리로 넘기고, 나머지 조립분은 산 세척으로
  C × (1 − 제거율)로 낮춘 뒤 기준을 넘는 칸의 조립분만 반출처리로 넘긴다 (조립분 농도 = 칸 농도, 가정)
- F 반출처리: 오염토를 굴착해 부지 밖 시설로 보낸다. 부지 안 기준은 바로 충족한다
- C 식물정화(고사리): 해마다 일정 양(kg/ha·년)을 빼낸다. 기한 안에 기준에 닿는 칸의 비율을 본다
- B 안정화: 생물학적접근성만 낮추고 총농도는 그대로다. 총농도 기준으로는 달성 0이며,
  위해성평가 기반 정화목표가 승인된다고 가정할 때만 '달성'으로 본다(화면의 스위치)
"""
import numpy as np

METHODS = {
    "D": "토양세척",
    "F": "반출처리 (굴착·운반·외부 처리)",
    "C": "식물정화 (고사리)",
    "B": "안정화 (철 기반)",
}


def draws(low: float, high: float, n: int, rng: np.random.Generator) -> np.ndarray:
    return rng.uniform(low, high, n) if high > low else np.full(n, float(low))


def wash_fail_fraction(conc: np.ndarray, standard: float, removal_pct: np.ndarray) -> np.ndarray:
    """조립분 산 세척 1회 후에도 기준을 넘는 칸의 비율 (뽑은 제거율마다). 조립분 농도 = 칸 농도로 본다."""
    c = np.sort(conc)
    if len(c) == 0:
        return np.zeros_like(removal_pct)
    thresh = standard / (1 - removal_pct / 100)          # 이 농도보다 높으면 세척 후에도 초과
    return 1 - np.searchsorted(c, thresh, side="right") / len(c)


def wash_reject_fraction(conc: np.ndarray, standard: float, removal_pct: np.ndarray, fines_frac) -> np.ndarray:
    """세척 투입 무게 중 반출로 가는 비율 = 세립분·슬러지 + (1 − 세립분) × 세척 뒤 기준 초과 조립분 (공정 감사 W02 제안 모형).
    fines_frac = 세립분 질량비 (0~1, 뽑기마다 또는 한 값)."""
    w = np.asarray(fines_frac, float)
    return w + (1 - w) * wash_fail_fraction(conc, standard, removal_pct)


def phyto_years(conc: np.ndarray, standard: float, removal_kg_ha_yr: np.ndarray, bulk_density: float,
                depth_m: float) -> np.ndarray:
    """칸마다 기준까지 걸리는 햇수 (뽑은 제거량마다) → (n_draw, n_cell).

    1 kg/ha = 100 mg/m². 흙 무게(kg/m²) = 용적밀도(t/m³) × 1000 × 깊이(m).
    해마다 같은 양을 빼낸다고 본다(가정: 실제로는 농도가 낮아질수록 흡수량도 줄 수 있음).
    """
    soil_kg_m2 = bulk_density * 1000 * depth_m
    drop = removal_kg_ha_yr * 100 / soil_kg_m2            # mg/kg·년
    excess = np.clip(conc - standard, 0, None)
    return excess[None, :] / drop[:, None]


def phyto_met_fraction(conc, standard, removal, bulk_density, depth_m, years_allowed) -> np.ndarray:
    if len(conc) == 0:
        return np.ones_like(removal)
    yrs = phyto_years(conc, standard, removal, bulk_density, depth_m)
    return (yrs <= years_allowed).mean(axis=1)
