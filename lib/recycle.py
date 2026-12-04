"""오염 금속 재순환: 정화 공법별로 비소·구리·납·아연·카드뮴이 어디로 가고, 얼마나 되찾아 얼마의 값어치가 되는지 (몬테카를로).

공법별 재순환 방법 (이 프로젝트가 정한 경로)
- D 토양세척: 세척수로 빠진 금속을 회수한다.
  비소: 철수산화물 흡착 → NaOH 재생(탈착) → 농축액에서 스코로다이트(FeAsO4·2H2O)로 침전.
  구리·납·아연: 세척수에서 회수 (회수율은 근거 없는 가정 EFF_REC_OTHER). 카드뮴은 세척 제거율 자료가 없어 뺀다.
  기준을 맞춘 세척토는 되메움에 다시 쓴다(재활용 흙).
- C 식물정화(고사리): 해마다 고사리에 모인 비소를 센다. 소각재 회수율 근거(Lei et al. 2019)는 철회 논문이라 회수량은 0으로 둔다.
  다른 금속은 고사리가 모으지 않아 0.
- F 반출처리: 금속이 흙째 부지 밖으로 나간다 (부지 안 회수 없음).
- B 안정화: 금속이 부지 안에 고정된다 (회수 없음).

가정 (화면에 표시)
- 구역의 다른 금속 농도 = 구역 비소 농도 × (장항 표토 평균 금속 ÷ 평균 비소). 같은 시료의 평균 비율로 비례한다고 본다.
- 세척수로 빠진 비소는 흡착제가 모두 잡는다고 본다(흡착 효율 손실은 재생·침전 회수율에 포함되지 않음 → 상한).
- 흡착제 수명 용량 = 최대 흡착량 × (1 + (재사용 횟수 − 1) × 유지율). 최대 흡착량은 실험실 값이라 실제 세척수에서는 더 작을 수 있다(→ 흡착제 비용은 하한).
- 값어치 = 회수 금속 무게 × 시장 가격(순금속). 회수 산물(스코로다이트·농축액)은 정련 전이라 실제 받는 돈은 이보다 적다 → 상한.
"""
from pathlib import Path

import numpy as np
import pandas as pd

from lib import efficiency as eff

DATA = Path(__file__).resolve().parent.parent / "data" / "v2"
METALS = {"As": "비소", "Cu": "구리", "Pb": "납", "Zn": "아연", "Cd": "카드뮴"}
LB_KG = 0.45359237             # 정의값
FT3_PER_M3 = 35.3146667        # 정의값


def load() -> pd.DataFrame:
    p = pd.read_csv(DATA / "recycle_params.csv").set_index("param_id")
    p["high"] = p["high"].fillna(p["low"])
    return p


def _draw(p, key, n, rng, scale=1.0):
    return eff.draws(float(p.loc[key, "low"]) * scale, float(p.loc[key, "high"]) * scale, n, rng)


def price_usd_per_kg(p) -> dict:
    """가격 단위를 $/kg로 바꾼다 ($/lb ÷ 0.4536, ¢/lb ÷ 100 ÷ 0.4536)."""
    return {"As": float(p.loc["PRICE_AS", "low"]) / LB_KG, "Cu": float(p.loc["PRICE_CU", "low"]) / 100 / LB_KG,
            "Zn": float(p.loc["PRICE_ZN", "low"]) / 100 / LB_KG, "Pb": float(p.loc["PRICE_PB", "low"]) / 100 / LB_KG,
            "Cd": float(p.loc["PRICE_CD", "low"])}


def simulate(zones, combo: dict, mp, opts: dict, fx_krw_per_usd: float, years: float, n: int = 2000,
             seed: int = 7) -> dict:
    """combo = {구역: 공법}. years = 식물정화를 계산할 햇수(사업 기간). 반환: 금속별 흐름(kg)과 값어치(원) 분포."""
    p = load()
    rng = np.random.default_rng(seed)
    std, bd = opts["standard"], opts["SOIL_BD"]
    e_as = eff.draws(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], n, rng) / 100
    w_fine = eff.draws(mp.loc["WASH_FINES", "low"], mp.loc["WASH_FINES", "high"], n, rng) / 100   # 세립분·슬러지 (반출)
    regen = _draw(p, "ADS_REGEN_AS", n, rng, .01)
    scor = _draw(p, "SCOR_REC", n, rng, .01)
    qmax = _draw(p, "ADS_QMAX_AS", n, rng) / 1000                      # mg/g = g/kg → kg As / kg 흡착제
    life = 1 + (float(p.loc["ADS_CYCLES", "low"]) - 1) * float(p.loc["ADS_RETAIN", "low"]) / 100
    media_usd_ft3 = _draw(p, "MEDIA_COST", n, rng)
    dens = _draw(p, "MEDIA_DENSITY", n, rng)                          # t/m³
    rec_other = _draw(p, "EFF_REC_OTHER", n, rng, .01)
    phyto_rm = eff.draws(mp.loc["PHYTO_RM", "low"], mp.loc["PHYTO_RM", "high"], n, rng)   # kg/ha·년
    ash = 0.0      # 고사리 재 회수율: 찾은 근거(Lei et al. 2019, 76%)가 철회 논문이라 쓰지 않는다 → 고사리에 모인 양만 센다
    as_mean = float(p.loc["CONC_AS_MEAN", "low"])
    ratio = {m: float(p.loc[f"CONC_{m.upper()}_MEAN", "low"]) / as_mean for m in METALS}
    wash_rem = {"Cu": float(p.loc["WASH_REM_CU", "low"]) / 100, "Pb": float(p.loc["WASH_REM_PB", "low"]) / 100,
                "Zn": float(p.loc["WASH_REM_ZN", "low"]) / 100}

    keys = ("in_ground", "D_water", "D_soil", "D_rec", "D_loss", "F_out", "B_fixed", "C_plant", "C_rec", "C_left")
    flow = {m: {k: np.zeros(n) for k in keys} for m in METALS}
    reuse_t = np.zeros(n)
    media_kg = np.zeros(n)
    by_zone = {}                       # 구역마다 따로: 어느 구역에서 얼마나 나오는지
    for z in zones:
        m_code = combo.get(z.zone_id)
        if m_code is None or z.volume_m3 <= 0:
            continue
        soil_kg = z.volume_m3 * bd * 1000
        as_kg = z.mean_conc * soil_kg * 1e-6
        for m in METALS:
            tot = as_kg * ratio[m]
            f = flow[m]
            f["in_ground"] += tot
            got = np.zeros(n)
            if m_code == "D":
                rem = e_as if m == "As" else np.full(n, wash_rem.get(m, 0.0))
                water = tot * rem
                f["D_water"] += water
                f["D_soil"] += tot - water
                got = water * regen * scor if m == "As" else water * rec_other if m in wash_rem else 0 * water
                f["D_rec"] += got
                f["D_loss"] += water - got
            elif m_code == "F":
                f["F_out"] += tot
            elif m_code == "B":
                f["B_fixed"] += tot
            elif m_code == "C":
                up = np.minimum(phyto_rm * z.area_ha * years, tot) if m == "As" else np.zeros(n)
                f["C_plant"] += up
                f["C_rec"] += up * ash
                f["C_left"] += tot - up
                got = up * ash
            zr = by_zone.setdefault(z.zone_id, {"name": z.name, "method": m_code, "area_ha": z.area_ha,
                                                "volume_m3": z.volume_m3, "metals": {}})
            zr["metals"][m] = {"in_ground": tot, "recovered": got}
        if m_code == "D":
            # 다시 쓰는 흙 = 투입 − 세립분·슬러지 − 기준 초과 조립분 (공정 시뮬레이션과 같은 식, 검증 E03)
            reuse_t += soil_kg / 1000 * (1 - eff.wash_reject_fraction(z.conc_mgkg, std, e_as * 100, w_fine))
            media_kg += as_kg * e_as / (qmax * life)      # 세척수로 빠진 비소를 잡는 흡착제 (kg)
    price = price_usd_per_kg(p)
    value = {m: (flow[m]["D_rec"] + flow[m]["C_rec"]) * price[m] * fx_krw_per_usd for m in METALS}
    media_cost = media_kg / 1000 / dens * FT3_PER_M3 * media_usd_ft3 * fx_krw_per_usd
    scorodite_t = flow["As"]["D_rec"] / (float(p.loc["SCOR_AS_PCT", "low"]) / 100) / 1000
    return {"flow": flow, "value": value, "media_cost": media_cost, "media_t": media_kg / 1000,
            "reuse_t": reuse_t, "scorodite_t": scorodite_t, "price": price, "n": n, "by_zone": by_zone}


def zone_table(res: dict, fx_krw_per_usd: float) -> pd.DataFrame:
    """구역마다 얼마나 되찾고 얼마짜리인지 (중앙값). 어느 구역을 파야 돈이 되는지 보기 위한 표.
    흙 1 m³당 값어치를 함께 내서, 면적이 작아도 금속이 진한 구역을 찾을 수 있게 한다."""
    price = res["price"]
    rows = []
    for zid, z in res["by_zone"].items():
        rec = {m: float(np.median(v["recovered"])) for m, v in z["metals"].items()}
        ing = {m: float(np.median(v["in_ground"])) for m, v in z["metals"].items()}
        val = sum(rec[m] * price[m] for m in rec) * fx_krw_per_usd
        rows.append({"zone_id": zid, "name": z["name"], "method": z["method"], "area_ha": z["area_ha"],
                     "volume_m3": z["volume_m3"], "in_ground_t": sum(ing.values()) / 1000,
                     "recovered_t": sum(rec.values()) / 1000, "value_eok": val / 1e8,
                     "value_per_m3": val / z["volume_m3"] if z["volume_m3"] else 0.0,
                     **{f"rec_{m}_t": rec[m] / 1000 for m in METALS}})
    return pd.DataFrame(rows).sort_values("value_eok", ascending=False).reset_index(drop=True)


def summary(res: dict) -> pd.DataFrame:
    """금속별 중앙값 요약과 판단. 비소는 흡착제 비용(세척수 처리에 어차피 드는 비용)을 함께 보여준다."""
    rows = []
    for m, name in METALS.items():
        f = res["flow"][m]
        rec = f["D_rec"] + f["C_rec"]
        val = res["value"][m]
        cost = res["media_cost"] if m == "As" else np.zeros(res["n"])
        net = val - cost
        rows.append({"metal": m, "name": name, "in_ground_t": float(np.median(f["in_ground"])) / 1000,
                     "recovered_t": float(np.median(rec)) / 1000, "rec_lo_t": float(np.quantile(rec, .1)) / 1000,
                     "rec_hi_t": float(np.quantile(rec, .9)) / 1000, "value_eok": float(np.median(val)) / 1e8,
                     "value_lo_eok": float(np.quantile(val, .1)) / 1e8, "value_hi_eok": float(np.quantile(val, .9)) / 1e8,
                     "cost_eok": float(np.median(cost)) / 1e8, "net_eok": float(np.median(net)) / 1e8,
                     "price_usd_kg": res["price"][m]})
    df = pd.DataFrame(rows).sort_values("value_eok", ascending=False).reset_index(drop=True)
    df["verdict"] = [verdict(r) for r in df.itertuples()]
    return df


def verdict(r) -> str:
    if r.recovered_t <= 0:
        return "이 공정에서는 회수할 길이 없어요"
    if r.metal == "As" and r.cost_eok > r.value_eok:
        return (f"팔면 약 {r.value_eok:,.1f}억이지만 흡착제에 {r.cost_eok:,.1f}억이 들어요 → "
                "돈보다 스코로다이트로 안전하게 묶어 두는 게 목적이에요")
    return f"약 {r.value_eok:,.1f}억 원어치 회수할 수 있어요 (시장가 기준 상한)"


def best_plan(df: pd.DataFrame) -> dict:
    """가장 경제적인 재순환 조합: 값어치 > 비용인 금속은 회수해서 팔고, 아닌 금속은 안정화·처분한다."""
    sell = df[(df["recovered_t"] > 0) & (df["value_eok"] > df["cost_eok"])]
    hold = df[(df["recovered_t"] > 0) & ~(df["value_eok"] > df["cost_eok"])]
    return {"sell": list(sell["name"]), "hold": list(hold["name"]), "total_eok": float(sell["net_eok"].sum()),
            "top": sell.iloc[0]["name"] if len(sell) else None}
