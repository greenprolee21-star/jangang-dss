"""정화 공사의 전력·경유·탄소·전기요금 (⑦ 공정 시뮬레이션의 날마다 처리량에 계수를 곱한다).

- 경유: 장비 시간당 연료(표준품셈 8-4) × 일한 시간. 일한 시간 = 그날 처리량 ÷ 시간당 처리량
    굴착: 굴착 t ÷ 굴착 속도 × 굴착기 0.7㎥ 연료
    반출: 반출 t ÷ 반출 1조 속도 × (상차 굴착기 0.7㎥ + 덤프 15 t n대) 연료   (n은 lib/fleet.py, 왕복 시간으로 계산)
    안정화: 섞은 t ÷ 혼합 속도(회차별) × 굴착기 1.0㎥ 연료
    되메움: 되메운 m³ ÷ (290 m³ ÷ 8시간) × (굴착기 0.6㎥ + 롤러 10 t + 핸드가이드 롤러 + 살수차 0.5대) 연료
    안정화 실패 블록 굴착·반출 전환분은 실은 날에 굴착 + 반출 원단위로 더한다 (달별 합 = 전체 합)
- 전력: 세척 t × 전력 원단위(kWh/t). 하루 전력을 운전 시각(1교대 08~17시, 2교대는 17~01시 추가)에 고르게 나눠
  한전 산업용(을) 고압A 선택Ⅱ 계절·시간대 단가(2026-04-16 시행)를 곱한다. 기본요금 = 계약전력 × 단가 × 세척 기간 개월
  (계약전력 = 전력 원단위 × 플랜트 전체 시간당 처리량, 평균 부하로 본 가정)
- 탄소: 경유 L × 2.616 kgCO₂/L + 전력 MWh × 0.4173 tCO₂eq/MWh
경유 비용은 단가(원/m³)의 운전경비에 이미 들어 있어 원가에 더하지 않고 참고로만 보여 준다.
세척 t는 세척 플랜트에 넣은 흙 전체(세립분 포함), 반출 t는 반출 공법 흙 + 세척 불합격토(세립분·슬러지 + 기준 초과 조립분)다.
계수: data/v2/energy_params.csv, data/v2/energy_tariff.csv
"""
import numpy as np
import pandas as pd

from lib import estimate as est
from lib import fleet

PARAMS = est.DATA / "energy_params.csv"
TARIFF = est.DATA / "energy_tariff.csv"
SEASON = {6: "summer", 7: "summer", 8: "summer", 3: "spring_fall", 4: "spring_fall", 5: "spring_fall",
          9: "spring_fall", 10: "spring_fall", 11: "winter", 12: "winter", 1: "winter", 2: "winter"}
DPM = 365.25 / 12


def load_table() -> pd.DataFrame:
    return pd.read_csv(PARAMS)


def load_params() -> dict:
    out = {}
    for r in load_table().itertuples():
        v = str(r.value)
        out[r.param_id] = [int(x) for x in v.split()] if r.param_id.endswith("_HOURS") else float(v)
    return out


def load_tariff() -> pd.DataFrame:
    return pd.read_csv(TARIFF)


def price_per_kwh(shift_hours: list, tariff: pd.DataFrame) -> dict:
    """계절마다, 운전 시각에 고르게 쓴 1 kWh의 평균 단가 (원/kWh)."""
    out = {}
    for season, g in tariff.groupby("season"):
        hour_price = {}
        for r in g.itertuples():
            for h in str(r.hours).split():
                hour_price[int(h)] = r.won_per_kwh
        out[season] = float(np.mean([hour_price[h] for h in shift_hours]))
    return out


def _daily(cur: dict, key: str, T: int):
    c = cur.get(key)
    return None if c is None else np.clip(np.diff(c[:, :T], axis=1, prepend=0.0), 0, None)


def account(res: dict, opts: dict, p: dict, e: dict | None = None, f: dict | None = None,
            tariff: pd.DataFrame | None = None) -> dict:
    """회차별 합계와 달마다 중앙값. p = 공정 계수(EXC_RATE_T_HR, BACKFILL_M3_DAY), opts = 일반 계수(WASH_SHIFTS 등)."""
    e = e or load_params()
    f = f or fleet.load_params()
    tariff = load_tariff() if tariff is None else tariff
    cur = res["curves"]
    R, T = cur["E"].shape
    hours = opts["HOURS_PER_DAY"]
    shifts = opts.get("WASH_SHIFTS", 1)
    zero = np.zeros((R, T))
    exc, wash, haul = _daily(cur, "E", T), _daily(cur, "W", T), _daily(cur, "H", T)
    mix, bfil = _daily(cur, "Bmix", T), _daily(cur, "Bfill", T)
    n_tr = fleet.trucks_per_crew(opts, f)
    l_exc = e["EXC07_FUEL_L_HR"] / p["EXC_RATE_T_HR"]                                        # L/t
    l_haul = (e["EXC07_FUEL_L_HR"] + n_tr * e["DUMP15_FUEL_L_HR"]) / opts["DISP_RATE_T_HR"]     # L/t
    l_bf = (e["EXC06_FUEL_L_HR"] + e["ROLLER10_FUEL_L_HR"] + e["ROLLER07_FUEL_L_HR"] + 0.5 * e["WATER_FUEL_L_HR"]) \
        * hours / p["BACKFILL_M3_DAY"]                                                       # L/m³
    diesel = exc * l_exc + haul * l_haul + (bfil * l_bf if bfil is not None else zero)
    if mix is not None:
        diesel = diesel + mix * (e["EXC10_FUEL_L_HR"] / res["stab_rate"][:, None])
    sw = _daily(cur, "SW", T)                                                                # 안정화 실패 → 굴착·반출 전환 (실은 날)
    if sw is not None:
        diesel = diesel + sw * (l_exc + l_haul)
    diesel_total = diesel.sum(axis=1)
    kwh = (wash if wash is not None else zero) * e["WASH_KWH_T"]
    shift_h = e["SHIFT1_HOURS"] + (e["SHIFT2_HOURS"] if shifts >= 2 else [])
    pr = price_per_kwh(shift_h, tariff)
    season = np.array([SEASON[m] for m in res["dates"][:T].month])
    day_price = np.array([pr[s] for s in season]) + e["TARIFF_ADDER_KRW_KWH"]
    energy_charge = (kwh * day_price[None, :]).sum(axis=1)
    plant_t_hr = res["caps"]["wash_day"] / (hours * shifts)          # 플랜트 전체 시간당 처리량 (t/hr, 회차별)
    contract_kw = e["WASH_KWH_T"] * plant_t_hr
    months_on = np.zeros(R)
    for r in range(R):
        d = np.flatnonzero(kwh[r] > 0)
        if len(d):
            months_on[r] = np.ceil((d[-1] - d[0] + 1) / DPM)
    demand_charge = contract_kw * e["TARIFF_BASE_KRW_KW"] * months_on
    mwh = kwh.sum(axis=1) / 1000
    co2_diesel = diesel_total * e["DIESEL_CO2_KG_L"] / 1000
    co2_elec = mwh * e["GRID_EF"]
    m_idx = (np.arange(T) / DPM).astype(int)
    nm = int(m_idx.max()) + 1

    def monthly(a):
        out = np.zeros((R, nm))
        for r in range(R):
            np.add.at(out[r], m_idx, a[r])
        return out

    mm_kwh, mm_l = monthly(kwh), monthly(diesel)
    mm_co2 = mm_l * e["DIESEL_CO2_KG_L"] / 1000 + mm_kwh / 1000 * e["GRID_EF"]
    return {"diesel_L": diesel_total, "mwh": mwh, "co2_t": co2_diesel + co2_elec, "co2_diesel_t": co2_diesel,
            "co2_elec_t": co2_elec, "elec_energy_krw": energy_charge, "elec_demand_krw": demand_charge,
            "elec_krw": energy_charge + demand_charge, "contract_kw": contract_kw, "months_on": months_on,
            "diesel_krw_ref": diesel_total * e["DIESEL_PRICE_KRW_L"], "price_per_kwh": pr,
            "monthly": pd.DataFrame({"month": np.arange(nm), "mwh_p50": np.median(mm_kwh, axis=0) / 1000,
                                     "diesel_kl_p50": np.median(mm_l, axis=0) / 1000,
                                     "co2_t_p50": np.median(mm_co2, axis=0)}),
            "per_unit": {"L_per_t_exc": l_exc, "L_per_t_haul": l_haul, "L_per_m3_backfill": l_bf,
                         "trucks_per_crew": n_tr}}
