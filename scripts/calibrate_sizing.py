"""추천 장비 수(lib/sizing.py)의 보정 계수 SIZING_MARGIN을 ⑦ 공정 시뮬레이션에서 구한다.

기본 사례 = 화면 기본값: 추정 지도(숲 반영), 깊이·기한·착수 기간은 general_params.csv, 모든 구역 세척(D, ⑦ 화면의 기본 조합),
시가지·수면 포함, 공정 계수는 process_params.csv 기본값.
1. 보정 없이(margin = 1) 추천 장비 수를 구한다
2. 그 장비로 ⑦ 공정 시뮬레이션을 돌려 준공 P80(10번 중 8번은 그 안에 끝나는 날)을 구한다.
   P80은 ⑦ 화면 '장비 계획 최적화'의 기본 목표(기한 안 준공 확률 80%)와 같은 기준이다
3. 보정 계수 = 착공일부터 동적 P80까지의 평균 작업 가능일 ÷ 가장 느린 공정이 혼자 필요한 작업일
   (= 줄지어 기다리는 시간까지 넣으면 작업일이 몇 배 드는가)
4. 그 계수로 다시 추천한 장비를 시뮬레이션해 기한 안 준공 확률을 확인하고, 다른 기한에서도 같은 계산을 보여 준다
결과 계수는 process_params.csv의 SIZING_MARGIN에 손으로 옮긴다 (이 스크립트는 파일을 고치지 않는다).
실행: .venv/Scripts/python.exe -I -X utf8 scripts/calibrate_sizing.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from lib import estimate as est, field, hydro, plume, sizing  # noqa: E402
from lib import process_sim as ps, site_conditions as sc  # noqa: E402
from lib.db import load_tables  # noqa: E402

N_RUNS = 150


def default_case(deadline=None):
    _, _, standards, _ = load_tables()
    std = float(standards.set_index("substance").loc["As", "region1_mgkg"])
    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    mp, costs, general = est.load()
    o = {**est.defaults(general), "standard": std}
    if deadline is not None:
        o["DEADLINE_MONTHS"] = deadline
    conc = sc.kriged_as_plume(lats, lons, land, "forest")
    zones = sc.zones_from_kriging(conc, std, field.cell_area_ha(lats), o["DEPTH_M"])
    combo = {z.zone_id: "D" for z in zones if z.volume_m3 > 0}
    units = ps.build_units(zones, combo, lats, lons, std, o["DEPTH_M"], o["SOIL_BD"], plume.stack_janghang())
    return zones, combo, units, mp, costs, general, o, ps.load_params(), ps.load_weather()


def dyn(rec, units, mp, costs, general, o, p, w):
    oo, pp = sizing.apply(rec, o, p)
    res = ps.simulate(units, oo, mp, costs, general, pp, w, n_runs=N_RUNS, basis=oo["COST_BASIS"])
    fin = np.where(np.isfinite(res["finish_day"]), res["finish_day"], np.inf)
    return res, float(np.quantile(fin, 0.8)), float(np.quantile(fin, 0.5)), float((res["late_days"] <= 0).mean())


def margin_from(rec, d80, o, p):
    days = sizing.workable_days(o, p)
    need = {}
    for k, n in rec["counts"].items():
        if not rec["used"][k]:
            continue
        per_day = rec["rates"][k] * n
        if k == "haul":
            per_day = min(per_day, p.get("HAUL_DAY_CAP_T", np.inf))     # 기본 계산은 상한 없음
        need[k] = rec["q"][k] / per_day
    k = rec["binding"]                                       # 정적 계산에서 가장 늦게 끝나는 공정
    cum = days["wash" if k in sizing.WASH_DAY else "dry"]
    return float(cum[min(int(d80), len(cum) - 1)] / need[k]), k


def main():
    zones, combo, units, mp, costs, general, o, p, w = default_case()
    print(f"기본 사례: 기한 {o['DEADLINE_MONTHS']:g}개월, 조합 {combo}, 블록 {units.n}")
    r1 = sizing.recommend(zones, combo, mp, o, p, margin=1.0)
    print("보정 없이 추천:", sizing.text(r1), f"| 정적 {r1['months']:.1f}개월 | 막는 공정 {r1['binding']}")
    _, d80, d50, on = dyn(r1, units, mp, costs, general, o, p, w)
    m, k = margin_from(r1, d80, o, p)
    print(f"  동적 P50 {d50 / ps.DAYS_PER_MONTH_CAL:.1f} · P80 {d80 / ps.DAYS_PER_MONTH_CAL:.1f}개월 · 기한 안 {on:.0%}"
          f" → 보정 계수 {m:.3f} (기준 공정 {k})")
    # 그 계수로 고른 장비에서 다시 계수를 구해, 값이 더 바뀌지 않을 때까지 되풀이한다 (장비 수가 정수라 몇 번이면 멈춘다)
    seen = [round(m, 2)]
    for _ in range(4):
        rk = sizing.recommend(zones, combo, mp, o, p, margin=seen[-1])
        _, k80, _, on_k = dyn(rk, units, mp, costs, general, o, p, w)
        mk, kk = margin_from(rk, k80, o, p)
        print(f"  계수 {seen[-1]} → {sizing.text(rk)} | 동적 P80 {k80 / ps.DAYS_PER_MONTH_CAL:.1f}개월 · 기한 안 "
              f"{on_k:.0%} → 다시 구한 계수 {mk:.3f} ({kk})")
        if round(mk, 2) in seen:
            break
        seen.append(round(max(mk, seen[-1]), 2))
    m_use = seen[-1]
    print(f"쓰는 계수: {m_use}")
    for dl in (24, 36, 48, 60):
        zs, cb, un, mp_, c_, g_, oo, pp, ww = default_case(dl)
        rm = sizing.recommend(zs, cb, mp_, oo, pp, margin=m_use)
        r0 = sizing.recommend(zs, cb, mp_, oo, pp, margin=1.0)
        _, e80, e50, on_m = dyn(rm, un, mp_, c_, g_, oo, pp, ww)
        _, f80, _, on_0 = dyn(r0, un, mp_, c_, g_, oo, pp, ww)
        mm, _ = margin_from(r0, f80, oo, pp)
        print(f"기한 {dl}: 보정 {m_use} → {sizing.text(rm)} | 정적(보정) {rm['months']:.1f}개월 | 동적 P50 "
              f"{e50 / ps.DAYS_PER_MONTH_CAL:.1f} P80 {e80 / ps.DAYS_PER_MONTH_CAL:.1f} | 기한 안 {on_m:.0%}"
              f"  || 보정 없이 {sizing.text(r0)} 기한 안 {on_0:.0%}, 그 기한의 계수 {mm:.3f}")


if __name__ == "__main__":
    main()
