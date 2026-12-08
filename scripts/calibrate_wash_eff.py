"""세척 실효 제거율을 장항 실적(정화기준 미달 폐기물 발생비율 '공구별 20%대')에 맞춘다.

모형의 세척 불합격 비율 = 세립분·슬러지 + (1 − 세립분) × 세척 뒤 기준 초과 조립분 (lib/efficiency.wash_reject_fraction).
기본 지도(숲 반영 추정 지도)·기본 깊이(0.63 m)의 정화 대상 전체를 씻는다고 보고, 세립분을 WASH_FINES 범위의 중앙값으로 둘 때
불합격 비율이 29%(20%대 상한)·20%(하한)가 되는 제거율을 이분법으로 구한다 → method_params.csv의 WASH_EFF low·high.

치우침: 매입구역이 우리 정화 대상보다 진하다면 이 보정은 세척 효율을 낮게(보수적으로) 잡는다. 다만 세립분을 모두 불합격으로 보는 가정과
조립분 농도 = 칸 농도 가정은 반대 방향으로 작용할 수 있어 방향은 [미확인]. 상한은 세립분 비율에 민감하다(세립분 20%면 해 없음).

python scripts/calibrate_wash_eff.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lib import efficiency as eff, estimate as est, field, hydro, site_conditions as sc  # noqa: E402

STD = 25.0            # 비소 1지역 우려기준 (mg/kg)
DEPTH = 0.63          # 기본 정화 깊이 (m, 장항 정화사업 합계 토량 ÷ 면적)


def reject_share(zones, e_pct: float, fines: float) -> float:
    tot = sum(z.volume_m3 for z in zones)
    return sum(z.volume_m3 * float(eff.wash_reject_fraction(z.conc_mgkg, STD, np.array([e_pct]), fines)[0])
               for z in zones) / tot


def solve(zones, target: float, fines: float) -> float:
    lo, hi = 0.0, 99.9
    for _ in range(60):
        mid = (lo + hi) / 2
        if reject_share(zones, mid, fines) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def main():
    lats, lons, elev = field.load_grid()
    conc = sc.kriged_as_plume(lats, lons, elev > hydro.SEA_M, "forest")
    zones = [z for z in sc.zones_from_kriging(conc, STD, field.cell_area_ha(lats), DEPTH) if z.volume_m3 > 0]
    mp, _, _ = est.load()
    act = pd.read_csv(est.DATA / "janghang_actuals.csv").set_index("actual_id")
    fail_lo = float(act.loc["JH_B_FAIL_PCT", "value"]) / 100     # '20%대'의 하한 20%
    fail_hi = fail_lo + 0.09                                      # '20%대'의 상한 29%
    fines = float(mp.loc["WASH_FINES", ["low", "high"]].mean()) / 100
    e_low, e_high = solve(zones, fail_hi, fines), solve(zones, fail_lo, fines)
    print(f"세립분 {fines:.0%} · 불합격 {fail_hi:.0%} → 제거율 {e_low:.1f}% | 불합격 {fail_lo:.0%} → 제거율 {e_high:.1f}%")
    print(f"WASH_EFF low,high = {e_low:.1f},{e_high:.1f}")


if __name__ == "__main__":
    main()
