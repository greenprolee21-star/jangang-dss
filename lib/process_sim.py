"""정화 공정 시뮬레이션: 하루 단위로 흙의 흐름을 따라가는 몬테카를로 (세척 D + 반출 F + 안정화 B + 식물정화 C
+ 날씨 + 용량 제약).

정적 견적(lib/estimate.py, 물량 ÷ 속도)과 같은 효율·속도·단가 범위를 쓰되, 시간 순서와 용량 한계를 넣는다.

흙의 계통
    굴착 ─(세척 공법 흙)→ 야적장 → 세척 플랜트 ─ 조립분 합격 → 처리토 적치장(검증 대기) → 되메움
      └─(반출 공법 흙)→ 반출 대기 ←── 세립분·슬러지 + 기준 초과 조립분 ──┘
                          └→ 트럭 → 외부 처리
- 물질수지: 판 흙 = 검증을 마친 흙 + 반출한 흙 + 야적장 + 반출 대기 + 처리토 적치장 (매일 성립, 테스트로 확인)
- 세척 = 입도 분리 물질수지 (docs/evidence_audit/process.md W01·W02): 투입 흙 중 세립분·슬러지(질량비 w, 회차마다
  WASH_FINES 범위에서 뽑음, Boskalis 상용 플랜트 '투입의 10~20% 매립')는 반출 대기로 간다. 나머지 조립분은 산 세척 뒤
  칸 농도 C × (1 − 그날 세척률)이 기준을 넘으면 반출 대기, 아니면 처리토 적치장으로 간다.
  조립분 농도 = 칸 농도로 본다(구역별 입도·분획 농도 자료가 없어 [미확인]. 장항 사질토는 세립분이 더 진해서 보수적인 쪽)
- 검증 대기: 처리토는 적치장에서 시료를 떠 검증한다(Kwon 외 2016). 세척한 날부터 WASH_VERIFY_DAYS(달력일, 가정) 뒤에 결과가
  나와 되메움할 수 있다. 결과를 기다리는 흙은 처리토 적치장(TREATED_PILE_CAP_M3, 가정)에 쌓인다
- 용량: 야적장이 차면 세척 공법 흙의 굴착이, 반출 대기장이나 처리토 적치장이 차면 세척이, 반출 대기장이 차면 반출 공법 흙의
  굴착이 멈춘다. 하루 반출량은 반출 장비 능력까지다 (하루 반출 상한 2,000 t는 출처가 없어 기본 계산에서 뺐다. p에
  HAUL_DAY_CAP_T를 넣으면 그 값으로 자른다 — 민감도 계산용)
- 날씨: 장항 일강수 30년(ERA5) 중 회차마다 시작 연도를 골라 실제 날짜 순서대로 쓴다
- 하루 순서: 반출 → 세척 → 굴착 (뒤 공정이 먼저 비워야 앞 공정이 넣을 자리가 생긴다) → 그날 나온 검증 결과 반영
- 굴착·세척·반출이 모두 먼저 들어온 흙부터 처리하므로(선입선출), 블록이 끝난 날은
  하루마다 적은 누적량 곡선에서 나중에 찾는다

정적 견적과 다른 가정: 굴착 장비 한 조(또는 여러 조)가 세척·반출 공법 흙을 순서대로 판다
(정적 견적은 공법마다 장비가 따로 있어 동시에 진행한다고 본다).

안정화(B, 2단계): 흙을 파지 않고 제자리에서 개량제를 섞는다(정적 견적의 FRTR 원위치 혼합 속도와 같은 가정).
- 안정화 장비(사이드바 조 수)는 굴착 장비와 따로 움직이며, 비·한파·휴일에는 멈춘다
- 블록을 섞고 → 양생 → 검증 시험. 블록 저감률(현장 평균 + 흔들림)이 합격선 이상이면 합격
- 불합격이면 다시 섞는다(같은 단가). 재처리 블록은 시험 결과가 나온 뒤부터 새 블록보다 먼저 섞는다
- 재처리 한도를 넘겨도 불합격이면 굴착·반출로 바꾼다(STAB_FAIL_TO_DISP=1, 3단계). 굴착·반출 장비가 세척·반출
  공법 흙을 다 처리한 뒤, 실패가 확정된 순서대로 파서 바로 싣는다. 0이면 '다른 공법 필요'로 세고 준공 계산에서 뺀다
- 안정화는 총농도를 줄이지 않는다. 총농도 기준 충족 여부는 위해성평가 승인(RISK_BASED_OK)에 달렸다

식물정화(C, 3단계): 비소 고농축 고사리를 심어 해마다 거둔다.
- 블록이 끝나는 해 = 블록에서 가장 진한 칸이 기준까지 내려가는 해 (정적 견적은 구역에서 가장 진한 칸)
- 해마다 줄어드는 양 = 고사리 제거량(kg/ha·년, 회차마다 뽑음) × 그해 자란 기간 비율 (심은 날 ~ 수확일)
- 월동: 노지 월동 생존율이 10% 미만이라 해마다 봄에 다시 심는다(PHYTO_REPLANT=1). 식재 조가 식재 기간 안에 순서대로
  심고, 늦게 심은 블록은 그해 자라는 기간이 짧다. 식재 기간 안에 못 심은 블록은 그해를 건너뛴다
- 시뮬레이션 상한 뒤의 해는 상한 안의 날씨 순서를 되풀이한다. PHYTO_MAX_YEARS 해 안에 못 끝나면 '상한 초과'(NaN)
- 원가는 처음 심을 때 면적 × 단가(정적 견적과 같음). 해마다 다시 심는 비용은 단가에 없어 넣지 않고 면적만 센다
식생 정착: 식재 후 VEG_ESTABLISH_MONTHS 개월이 지나면 '식생 정착'으로 본다(피복률을 직접 계산하지 않음).
범위 밖: 오염물질의 지하수 이동은 넣지 않았다.
원가: 처리한 날에 단가 × 물량을 쌓는다. 단가는 총사업비 단가라 일반관리비를 다시 곱하지 않는다(cost.md E9, cost = direct).
  세척 불합격토 반출비: 기준 초과 조립분은 늘 반출 단가로 센다. 세립분·슬러지는 FRTR 기준에서만 더하고, 장항 정화단가에는
  들어 있다고 본다(costing.wash_covers_fines). 반출 트럭·시간(물리적 흐름)은 두 경우 모두 그대로 센다.
계수 출처·가정: data/v2/process_params.csv, docs/DATA_PROVENANCE.md 7.4절.
"""
import bisect
import heapq
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from lib import costing, efficiency as eff, estimate as est, field, legal

DATA = est.DATA
SUPPORTED = ("D", "F", "B", "C")
FIXED_HOLIDAYS = ((1, 1), (3, 1), (5, 5), (6, 6), (8, 15), (10, 3), (10, 9), (12, 25))
EFF_STEP = 0.1                                  # 세척률 표 간격 (%)
EFF_GRID = np.arange(1000) * EFF_STEP           # 0 ~ 99.9 %
DAYS_PER_MONTH_CAL = 365.25 / 12
NOMINAL_YEAR = 2027                             # 요일·공휴일 계산용 달력 연도 (날씨는 과거 연도에서 가져온다)
EPS = 1e-6
ORDERS = {"zone_asc": "구역 1 → 2 → 3 (낮은 농도부터), 구역 안은 굴뚝에서 가까운 순",
          "zone_desc": "구역 3 → 2 → 1 (높은 농도부터), 구역 안은 굴뚝에서 가까운 순",
          "near": "구역 상관없이 굴뚝(세척 플랜트 자리 가정)에서 가까운 순",
          "conc_desc": "구역 상관없이 블록 평균 농도가 높은 순 (고농도 먼저)",
          "upwind": "주풍 위쪽부터 아래쪽으로 50 m 띠를 지그재그로 (장항 ERA5 바람장미의 합성 방향, 판 흙의 먼지가 아직 안 판 땅으로 "
                    "날리게)",
          "upslope": "높은 곳부터 낮은 곳으로 (지형 고도, 파는 곳의 빗물이 아직 안 판 땅으로 흐르게)"}
ORDER_SHORT = {"zone_asc": "낮은 농도 구역부터", "zone_desc": "높은 농도 구역부터", "near": "굴뚝 가까운 곳부터",
               "conc_desc": "고농도 블록부터", "upwind": "바람 위쪽부터", "upslope": "높은 곳부터"}


def load_table() -> pd.DataFrame:
    return pd.read_csv(DATA / "process_params.csv")


def load_params() -> dict:
    return {r.param_id: float(r.value) for r in load_table().itertuples()}


def load_weather() -> pd.DataFrame:
    return pd.read_csv(DATA / "rain_daily_janghang.csv", parse_dates=["date"])


@dataclass
class Units:
    """작업 블록 (굴착 순서대로 정렬). 한 블록 = 50 m 칸 안에서 같은 구역(공법)인 10 m 칸들."""
    zone: np.ndarray        # (U,) 구역 id
    method: np.ndarray      # (U,) 'D', 'F', 'B', 'C'
    ton: np.ndarray         # (U,) 흙 무게 (t)
    area_ha: np.ndarray     # (U,)
    lat: np.ndarray
    lon: np.ndarray
    cells: list             # 블록마다 (k, 2) 격자 (행, 열)
    fail: np.ndarray        # (U, len(EFF_GRID)) 세척률별 '조립분 중 기준 초과' 무게 비율 (세척 블록만, 세립분은 따로)
    skipped: list           # 계산하지 않은 (구역 id, 공법)
    need_kg_ha: np.ndarray | None = None   # (U,) 식물정화로 빼내야 할 비소 (kg/ha) = (블록 최고 농도 − 기준) × 흙 kg/m² ÷ 100
    conc_mean: np.ndarray | None = None    # (U,) 블록 평균 농도 (mg/kg). 굴착 순서 비교의 노출 지표용

    @property
    def n(self) -> int:
        return len(self.ton)


def build_units(zones, combo: dict, lats, lons, standard: float, depth_m: float, bulk_density: float,
                origin: tuple, order: str = "zone_asc", block_cells: int = 5, elev: np.ndarray | None = None,
                wind_to: tuple | None = None) -> Units:
    """구역(lib/site_conditions.Zone) → 굴착 순서로 정렬한 작업 블록. origin = (위도, 경도) 거리 기준점.
    elev = 격자 고도 (order='upslope'에 필요), wind_to = 바람이 불어 가는 합성 방향의 단위 벡터 (동, 북) (order='upwind')."""
    cell_ha = field.cell_area_ha(lats)
    rows, skipped = [], []
    for rank, z in enumerate(zones):
        m = combo.get(z.zone_id)
        if m is None or z.area_ha <= 0:
            continue
        if m not in SUPPORTED:
            skipped.append((z.zone_id, m))
            continue
        ij = np.argwhere(z.mask)                     # z.conc_mgkg와 같은 순서 (행 우선)
        key = (ij[:, 0] // block_cells) * 1_000_000 + ij[:, 1] // block_cells
        srt = np.argsort(key, kind="stable")
        _, start = np.unique(key[srt], return_index=True)
        for s, e in zip(start, list(start[1:]) + [len(srt)]):
            sel = srt[s:e]
            rows.append({"zone": z.zone_id, "rank": rank, "method": m, "ij": ij[sel], "conc": z.conc_mgkg[sel]})
    if not rows:
        return Units(*(np.array([]) for _ in range(6)), [], np.zeros((0, len(EFF_GRID))), skipped, np.array([]),
                     np.array([]))
    lat0, lon0 = origin
    for r in rows:
        r["lat"] = float(lats[r["ij"][:, 0]].mean())
        r["lon"] = float(lons[r["ij"][:, 1]].mean())
        r["dx"] = (r["lon"] - lon0) * 111320 * np.cos(np.radians(lat0))
        r["dy"] = (r["lat"] - lat0) * 110574
        r["dist"] = float(np.hypot(r["dx"], r["dy"]))
    if order == "zone_asc":
        rows.sort(key=lambda r: (r["rank"], r["dist"]))
    elif order == "zone_desc":
        rows.sort(key=lambda r: (-r["rank"], r["dist"]))
    elif order == "near":
        rows.sort(key=lambda r: r["dist"])
    elif order == "conc_desc":
        rows.sort(key=lambda r: (-float(r["conc"].mean()), r["dist"]))
    elif order == "upwind":
        if wind_to is None:
            raise ValueError("order='upwind'에는 wind_to가 필요합니다")
        ex, ny = wind_to
        # 바람이 불어 가는 쪽 좌표가 작은 곳(위쪽)부터, 블록 폭(50 m) 띠마다 좌우를 번갈아 훑는다(지그재그)
        strip_m = block_cells * float(np.median(np.diff(lats))) * 110574 if len(lats) > 1 else 50.0
        s0 = min(r["dx"] * ex + r["dy"] * ny for r in rows)
        for r in rows:
            k = int((r["dx"] * ex + r["dy"] * ny - s0) // strip_m)
            t = r["dx"] * ny - r["dy"] * ex
            r["sweep"] = (k, t if k % 2 == 0 else -t)
        rows.sort(key=lambda r: r["sweep"])
    elif order == "upslope":
        if elev is None:
            raise ValueError("order='upslope'에는 elev가 필요합니다")
        for r in rows:
            r["z"] = float(elev[r["ij"][:, 0], r["ij"][:, 1]].mean())
        rows.sort(key=lambda r: (-r["z"], r["dist"]))
    else:
        raise ValueError(order)
    t_cell = cell_ha * 1e4 * depth_m * bulk_density
    fail = np.ones((len(rows), len(EFF_GRID)), np.float32)
    soil_kg_m2 = bulk_density * 1000 * depth_m
    need = np.zeros(len(rows))
    for k, r in enumerate(rows):
        if r["method"] == "D":
            fail[k] = eff.wash_fail_fraction(r["conc"], standard, EFF_GRID)
        elif r["method"] == "C":
            need[k] = max(float(r["conc"].max()) - standard, 0.0) * soil_kg_m2 / 100
    return Units(zone=np.array([r["zone"] for r in rows]), method=np.array([r["method"] for r in rows]),
                 ton=np.array([len(r["ij"]) * t_cell for r in rows]),
                 area_ha=np.array([len(r["ij"]) * cell_ha for r in rows]),
                 lat=np.array([r["lat"] for r in rows]), lon=np.array([r["lon"] for r in rows]),
                 cells=[r["ij"] for r in rows], fail=fail, skipped=skipped, need_kg_ha=need,
                 conc_mean=np.array([float(r["conc"].mean()) for r in rows]))


def calendar(n_days: int, start_month: int, days_per_week: int, holidays_on: bool):
    """착공일(NOMINAL_YEAR년 start_month월 1일)부터 n_days일의 날짜와 작업일 여부."""
    dates = pd.date_range(date(NOMINAL_YEAR, int(start_month), 1), periods=n_days, freq="D")
    work = np.asarray(dates.weekday < int(days_per_week))
    if holidays_on:
        md = dates.month * 100 + dates.day
        work &= ~np.isin(md, [m * 100 + d for m, d in FIXED_HOLIDAYS])
    return dates, work


def weather_stops(weather: pd.DataFrame, n_runs: int, n_days: int, start_month: int, p: dict,
                  rng: np.random.Generator):
    """회차마다 과거 시작 연도를 뽑아 그해 착공 월 1일부터 실제 순서대로 이어 붙인다 (끝에 닿으면 처음으로)."""
    t = weather["date"].values
    years = np.unique(weather["date"].dt.year)
    y = rng.choice(years, n_runs)
    first = np.array([np.datetime64(f"{yy}-{int(start_month):02d}-01") for yy in y])
    idx0 = np.searchsorted(t, first)
    ii = (idx0[:, None] + np.arange(n_days)[None, :]) % len(t)
    rain = weather["precip_mm"].values[ii] >= p["RAIN_STOP_MM"]
    cold = (weather["tmin_c"].values[ii] <= p["COLD_STOP_C"]) if p.get("COLD_STOP_ON", 0) else np.zeros_like(rain)
    return rain, cold, y


def _snap(x, bounds, u):
    """누적량이 블록 경계에 아주 가까우면 경계로 맞춘다 (부동소수 오차로 다음 블록에 못 넘어가는 것을 막음)."""
    b = bounds[u + 1]
    return np.where(np.abs(x - b) < 1e-6, b, x)


def _first_day(curve: np.ndarray, thr: np.ndarray) -> np.ndarray:
    """곡선(회차 × 날, 줄지 않음)이 처음 thr 이상이 되는 날. thr = (회차, 블록). 끝까지 안 되면 NaN."""
    R, T = curve.shape
    out = np.empty(thr.shape, float)
    for r in range(R):
        out[r] = np.searchsorted(curve[r], thr[r] - EPS, side="left")
    out[out >= T] = np.nan
    return out


def _stabilize(ton: np.ndarray, ok: np.ndarray, rate_day: np.ndarray, red_site: np.ndarray, p: dict,
               rng: np.random.Generator) -> dict:
    """안정화 블록(굴착 순서대로)의 날짜. ok = (회차, 날) 안정화 장비가 일할 수 있는 날, rate_day = (회차,) 하루 처리 t.

    장비는 하루 능력을 누적한 곡선 K를 따라 블록 무게만큼씩 나아간다. 섞을 블록이 없으면 논다.
    재처리 블록은 시험 결과가 나온 다음 날부터 새 블록보다 먼저 섞는다."""
    R, T = ok.shape
    UB = len(ton)
    max_pass = 1 + int(p["STAB_MAX_RETRY"])
    wait = int(p["STAB_CURE_DAYS"] + p["STAB_TEST_DAYS"])
    sd = p["STAB_BATCH_SD"]
    noise = rng.normal(0, sd, (R, UB, max_pass)) if sd > 0 else np.zeros((R, UB, max_pass))
    passed = (red_site[:, None, None] + noise) >= p["STAB_TARGET_RED"]
    start, end, clean = (np.full((R, UB), np.nan) for _ in range(3))
    n_pass = np.zeros((R, UB), int)
    failed = np.zeros((R, UB), bool)
    fail_day = np.full((R, UB), np.nan)
    mixed = np.zeros((R, T))                            # 그날까지 섞은 누적 무게 (t, 재처리 포함)
    for r in range(R):
        K = np.cumsum(np.where(ok[r], rate_day[r], 0.0))  # 그날까지 섞을 수 있는 누적 무게
        Kl = K.tolist()
        used, nxt, seq, heap, segs = 0.0, 0, 0, [], []
        while nxt < UB or heap:
            now = bisect.bisect_right(Kl, used + EPS)    # 장비가 다음 흙을 섞을 날
            if heap and (heap[0][0] <= now or nxt >= UB):
                avail, _, b = heapq.heappop(heap)
            else:
                avail, b = 0, nxt
                nxt += 1
            if avail >= T:                                # 상한 안에 다시 섞을 수 없음
                continue
            lo = max(used, Kl[avail - 1] if avail > 0 else 0.0)
            hi = lo + ton[b]
            d0 = bisect.bisect_right(Kl, lo + EPS)
            d1 = bisect.bisect_left(Kl, hi - EPS)
            if d1 >= T:                                   # 상한 안에 못 섞음 (뒤 블록도 마찬가지)
                break
            used = hi
            k = n_pass[r, b]
            n_pass[r, b] += 1
            if k == 0:
                start[r, b] = d0
            end[r, b] = d1
            segs.append((lo, hi))
            result = d1 + wait                            # 양생 + 시험 결과가 나온 날
            if passed[r, b, k]:
                clean[r, b] = result if result < T else np.nan
            elif k + 1 < max_pass:
                heapq.heappush(heap, (result + 1, seq, b))
                seq += 1
            else:
                failed[r, b] = True
                fail_day[r, b] = result
        if segs:                                          # 누적 섞은 무게 = 장비 누적 곡선 K 중 [lo, hi] 구간에 든 길이의 합
            lo_, hi_ = np.array(segs).T
            done = np.concatenate([[0.0], np.cumsum(hi_ - lo_)])
            j = np.searchsorted(lo_, K, side="right")      # K[d]보다 아래에서 시작한 구간 수
            last = np.clip(K - lo_[np.maximum(j - 1, 0)], 0, (hi_ - lo_)[np.maximum(j - 1, 0)])
            mixed[r] = np.where(j > 0, done[np.maximum(j - 1, 0)] + last, 0.0)
    return {"start": start, "end": end, "clean": clean, "passes": n_pass, "failed": failed, "fail_day": fail_day,
            "mixed": mixed}


def _jan1_days(year_off: int, mmdd: float) -> int:
    """NOMINAL_YEAR + year_off 년의 월일(MMDD) → NOMINAL_YEAR년 1월 1일부터 센 날 수."""
    m, d = divmod(int(mmdd), 100)
    return (date(NOMINAL_YEAR + year_off, m, d) - date(NOMINAL_YEAR, 1, 1)).days


def _phyto(area: np.ndarray, need: np.ndarray, ok: np.ndarray, removal: np.ndarray, p: dict) -> dict:
    """식물정화 블록의 처음 심은 날과 끝난 날(그해 수확일, 착공일 = 0). PHYTO_MAX_YEARS 해 안에 못 끝나면 NaN.
    ok = (회차, 날) 식재 조가 일할 수 있는 날, removal = (회차,) 고사리 제거량 kg/ha·년.
    시뮬레이션 상한(날씨 자료 범위) 뒤의 해는 상한 안의 해마다 날씨 순서를 되풀이해 쓴다."""
    R, T = ok.shape
    UC = len(area)
    off = _jan1_days(0, int(p["START_MONTH"]) * 100 + 1)               # 착공일까지 날 수 (1월 1일 기준)
    seasons = []                                                       # (연차, 심기 가능 날 목록, 날 수)
    for y in range(int(np.ceil((T + off) / 365.25)) + 1):
        a0, b, h = (_jan1_days(y, p[k]) - off for k in ("PHYTO_PLANT_START", "PHYTO_PLANT_END", "PHYTO_HARVEST"))
        a, b = max(a0, 0), min(b, T - 1)
        if h >= T:
            break
        if b < a:
            continue
        sub = ok[:, a:b + 1]
        order = np.argsort(~sub, axis=1, kind="stable") + a - a0       # 일할 수 있는 날을 앞으로 (심기 시작일 기준)
        seasons.append((y, order, sub.sum(axis=1)))
    first, clean = np.full((R, UC), np.nan), np.full((R, UC), np.nan)
    replant = np.zeros(R)
    if not seasons:
        return {"first": first, "clean": clean, "replant_ha": replant}
    y0 = seasons[0][0]
    left = np.broadcast_to(need.astype(float), (R, UC)).copy()
    done = left <= 0
    planted = np.zeros((R, UC), bool)
    rows = np.arange(R)[:, None]
    for k in range(int(p["PHYTO_MAX_YEARS"])):
        y = y0 + k
        _, order, n = seasons[k % len(seasons)]
        a0 = _jan1_days(y, p["PHYTO_PLANT_START"]) - off
        h = _jan1_days(y, p["PHYTO_HARVEST"]) - off
        todo = ~done & (~planted | bool(p["PHYTO_REPLANT"]))
        cum_a = np.cumsum(np.where(todo, area, 0.0), axis=1)
        ha_day = p["PHYTO_CREW"] / p["PHYTO_LABOR_MD_HA"]                 # 식재 인원 ÷ ha당 인·일
        pos = np.ceil(cum_a / ha_day - EPS).astype(int) - 1               # 그 블록까지 심는 데 쓴 작업일 순번
        got = todo & (pos < n[:, None])
        day = a0 + order[rows, np.clip(pos, 0, order.shape[1] - 1)]
        gain = np.where(got, removal[:, None] * np.clip((h - day) / (h - a0), 0, 1), 0.0)
        if not p["PHYTO_REPLANT"]:                                    # 월동 가정: 지난해 심은 블록은 한 해 내내 자란다
            gain = np.where(planted & ~done & ~todo, removal[:, None], gain)
        fresh = got & ~planted
        first[fresh] = day[fresh]
        replant += np.where(got & planted, area, 0.0).sum(axis=1)
        planted |= got
        left -= gain
        newly = ~done & (left <= EPS)
        clean[newly] = h
        done |= newly
        if done.all():
            break
    return {"first": first, "clean": clean, "replant_ha": replant}


def _serve(K: list, avail: list, ton: list) -> tuple[np.ndarray, np.ndarray]:
    """누적 능력 곡선 K를 따라 일감(가능한 날, 무게)을 가능한 날 순서대로 처리한 (시작일, 끝난 날). 못 끝내면 NaN."""
    T = len(K)
    st, en = np.full(len(ton), np.nan), np.full(len(ton), np.nan)
    used = 0.0
    for k in np.argsort(avail, kind="stable"):
        a = int(avail[k])
        if a >= T:
            continue
        lo = max(used, K[a - 1] if a > 0 else 0.0)
        hi = lo + ton[k]
        d1 = bisect.bisect_left(K, hi - EPS)
        if d1 >= T:
            break
        st[k], en[k] = bisect.bisect_right(K, lo + EPS), d1
        used = hi
    return st, en


def simulate(units: Units, opts: dict, mp, costs, general, p: dict, weather: pd.DataFrame,
             n_runs: int | None = None, seed: int = 7, basis: str = "JANGHANG") -> dict:
    """opts = estimate.defaults(general)에 화면 값을 덮어쓴 dict (SOIL_BD, HOURS_PER_DAY, WASH_UNITS, DISP_RATE_T_HR,
    DISP_UNITS, STAB_UNITS, MOBILIZATION_MONTHS, DEADLINE_MONTHS, DAYS_PER_WEEK). p = load_params()에 화면 값을
    덮어쓴 dict."""
    if units.n == 0:
        raise ValueError("계산할 블록이 없습니다")
    R = int(n_runs or p["SIM_RUNS"])
    rng = np.random.default_rng(seed)
    bd, hours = opts["SOIL_BD"], opts["HOURS_PER_DAY"]
    e_site = eff.draws(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], R, rng)
    wash_rate = eff.draws(mp.loc["WASH_RATE", "low"], mp.loc["WASH_RATE", "high"], R, rng) * est.SHORT_TON_T
    uc = costing.draw_unit_costs(costs, general, R, rng, basis)
    w_fine = eff.draws(mp.loc["WASH_FINES", "low"], mp.loc["WASH_FINES", "high"], R, rng) / 100   # 세립분·슬러지 질량비
    wash_day = wash_rate * hours * opts.get("WASH_SHIFTS", 1) * opts["WASH_UNITS"]   # 세척 플랜트만 교대 가능 (굴착·운반은 낮)
    exc_day = p["EXC_RATE_T_HR"] * hours * p["EXC_UNITS"]
    haul_day = min(opts["DISP_RATE_T_HR"] * hours * opts["DISP_UNITS"], p.get("HAUL_DAY_CAP_T", np.inf))
    s_cap, q_cap = p["STOCKPILE_CAP_M3"] * bd, p["QUEUE_CAP_M3"] * bd
    v_cap, v_lag = p["TREATED_PILE_CAP_M3"] * bd, int(p["WASH_VERIFY_DAYS"])      # 처리토 적치장, 검증 대기 (달력일)

    n_days = int(p["MAX_YEARS"] * 365.25)
    dates, work = calendar(n_days, p["START_MONTH"], opts["DAYS_PER_WEEK"], bool(p["HOLIDAYS_ON"]))
    mob = int(round(opts["MOBILIZATION_MONTHS"] * DAYS_PER_MONTH_CAL
                    + legal.admin_days(set(units.method.tolist()), opts)))    # + 착공 전 법정 절차 최소 기간 (lib/legal.py)
    active = work.copy()
    active[:mob] = False
    rain, cold, wyear = weather_stops(weather, R, n_days, p["START_MONTH"], p, rng)
    dry = ~(rain | cold)                                     # 굴착·운반·안정화 혼합 가능
    wash_ok = ~cold if p["WASH_IN_RAIN"] else dry

    # ---- 안정화 (굴착 계통과 따로 계산) ----
    isB = units.method == "B"
    UB = int(isB.sum())
    stab_rate = eff.draws(mp.loc["STAB_RATE", "low"], mp.loc["STAB_RATE", "high"], R, rng)   # t/hr
    stab_day = stab_rate * hours * opts.get("STAB_UNITS", 1)
    red_site = eff.draws(mp.loc["STAB_RED", "low"], mp.loc["STAB_RED", "high"], R, rng)      # %
    stab, b_last = None, -1
    if UB:
        stab = _stabilize(units.ton[isB], active[None, :] & dry, stab_day, red_site, p, rng)
        last = np.concatenate([stab["end"].ravel(), stab["clean"].ravel()])
        b_last = int(np.nanmax(last)) if np.isfinite(last).any() else n_days - 1

    # ---- 식물정화 (식재 조, 따로 계산) ----
    isC = units.method == "C"
    UCn = int(isC.sum())
    r_phyto = eff.draws(mp.loc["PHYTO_RM", "low"], mp.loc["PHYTO_RM", "high"], R, rng)          # kg/ha·년
    phyto = _phyto(units.area_ha[isC], units.need_kg_ha[isC], active[None, :] & dry, r_phyto, p) if UCn else None

    # ---- 굴착 계통 (세척·반출) ----
    isX = ~(isB | isC)
    tonX = units.ton[isX]
    isD = units.method[isX] == "D"
    cum = np.concatenate([[0.0], np.cumsum(tonX)])
    total = cum[-1]
    cumD = np.concatenate([[0.0], np.cumsum(tonX[isD])])
    totalD, UD, U = cumD[-1], int(isD.sum()), len(tonX)
    failD = units.fail[isX][isD]
    sd = p["WASH_BATCH_SD"]

    E, W, stock, queue, Qin, H, back, vpile, cost, qF, HF, qC = (np.zeros(R) for _ in range(12))   # qF = 반출 대기 중 반출 공법 흙, HF = 그 흙의 반출 누계, qC = 반출 대기 중 기준 초과 조립분
    fines_in_price = costing.wash_covers_fines(basis)       # 장항 정화단가에는 세립분 처분비만 들어 있다고 본다 (조립분 불합격은 반출 단가)
    v_in = np.zeros((n_days + v_lag + 1, R))                  # 날마다 검증 결과가 나오는 처리토 (t)
    cnt = {k: np.zeros(R, int) for k in ("work", "rain", "exc_full", "plant_starved", "plant_blocked", "pile_full")}
    rec = {k: [] for k in ("E", "W", "Qin", "H", "back", "stock", "queue", "vpile", "cost")}
    for d in range(n_days):
        if active[d] and U:
            ok, wok = dry[:, d], wash_ok[:, d]
            # 1) 반출
            h = np.where(ok, np.minimum(queue, haul_day), 0.0)
            hF = np.where(queue > EPS, h * qF / np.maximum(queue, EPS), 0.0)      # 실은 흙 중 반출 공법 흙 (섞여 있다고 봄)
            hC = np.where(queue > EPS, h * qC / np.maximum(queue, EPS), 0.0)      # 실은 흙 중 기준 초과 조립분
            queue -= h
            qF = np.maximum(qF - hF, 0.0)
            qC = np.maximum(qC - hC, 0.0)
            HF += hF
            H += h
            cost += (hF + hC if fines_in_price else h) * uc["DISP"]
            # 2) 세척 (야적장 흙을 먼저 쌓인 것부터)
            if UD:
                cap = np.where(wok, wash_day, 0.0)
                cnt["plant_starved"] += wok & (stock <= EPS) & (W < totalD - EPS)
                e = e_site + (rng.normal(0, sd, R) if sd > 0 else 0.0)
                col = np.rint(np.clip(e, 0, EFF_GRID[-1]) / EFF_STEP).astype(int)
                blocked, pfull = np.zeros(R, bool), np.zeros(R, bool)
                for _ in range(UD + 2):              # 블록 경계를 넘을 때마다 한 단계. 진척이 없으면 끝 (구현 상한이 능력을 깎지 않게)
                    u = np.clip(np.searchsorted(cumD, W, "right") - 1, 0, UD - 1)
                    f = w_fine + (1 - w_fine) * failD[u, col].astype(float)     # 불합격 = 세립분 + 기준 초과 조립분
                    room = np.maximum(q_cap - queue, 0.0)
                    lim = np.where(f > 0, room / np.maximum(f, 1e-12), np.inf)
                    vroom = np.maximum(v_cap - vpile, 0.0)
                    vlim = np.where(f < 1, vroom / np.maximum(1 - f, 1e-12), np.inf)
                    amt = np.maximum(np.minimum.reduce([cap, cumD[u + 1] - W, stock, lim, vlim]), 0.0)
                    more = (cap - amt > EPS) & (stock - amt > EPS)
                    blocked |= (lim <= amt + EPS) & more
                    pfull |= (vlim <= amt + EPS) & more
                    if not (amt > EPS).any():
                        break
                    bad = amt * f
                    qC += amt * (1 - w_fine) * failD[u, col]          # 그중 기준 초과 조립분 (세립분 제외)
                    queue += bad
                    Qin += bad
                    vpile += amt - bad
                    v_in[d + v_lag] += amt - bad
                    stock -= amt
                    W = _snap(W + amt, cumD, u)
                    cap -= amt
                    cost += amt / bd * uc["WASH"]
                else:
                    raise RuntimeError("세척 하루 처리 단계가 블록 수를 넘음 (진척 판정 오류)")
                cnt["plant_blocked"] += blocked
                cnt["pile_full"] += pfull
            # 3) 굴착 (굴착 순서대로)
            cap = np.where(ok, exc_day, 0.0)
            full = np.zeros(R, bool)
            for _ in range(U + 2):
                u = np.clip(np.searchsorted(cum, E, "right") - 1, 0, U - 1)
                dU = isD[u]
                room = np.maximum(np.where(dU, s_cap - stock, q_cap - queue), 0.0)
                amt = np.maximum(np.minimum.reduce([cap, cum[u + 1] - E, room]), 0.0)
                full |= (room <= amt + EPS) & (cap - amt > EPS) & (E + amt < total - EPS)
                if not (amt > EPS).any():
                    break
                stock += np.where(dU, amt, 0.0)
                toq = np.where(dU, 0.0, amt)
                queue += toq
                qF += toq
                Qin += toq
                E = _snap(E + amt, cum, u)
                cap -= amt
            else:
                raise RuntimeError("굴착 하루 처리 단계가 블록 수를 넘음 (진척 판정 오류)")
            cnt["exc_full"] += full
        rel = v_in[d]                                         # 4) 그날 검증 결과가 나온 처리토 → 되메움 가능 (휴일에도)
        if (rel > 0).any():
            vpile = np.maximum(vpile - rel, 0.0)
            back += rel
        for k, v in (("E", E), ("W", W), ("Qin", Qin), ("H", H), ("back", back), ("stock", stock),
                     ("queue", queue), ("vpile", vpile), ("cost", cost)):
            rec[k].append(v.copy())
        if (E >= total - EPS).all() and (stock <= EPS).all() and (queue <= EPS).all() and (vpile <= EPS).all():
            break
    cur = {k: np.stack(v, axis=1) for k, v in rec.items()}           # (회차, 계산한 날 수)
    T = max(cur["E"].shape[1], min(b_last + 1, n_days))
    if T > cur["E"].shape[1]:                                        # 안정화가 더 늦게 끝나면 마지막 값을 이어 붙인다
        cur = {k: np.pad(v, ((0, 0), (0, T - v.shape[1])), mode="edge") for k, v in cur.items()}

    # ---- 블록별 날짜 (굴착 계통은 곡선에서 찾기) ----
    NU = units.n
    exc_start, exc_end, clean = (np.full((R, NU), np.nan) for _ in range(3))
    if U:
        xs = _first_day(cur["E"], np.broadcast_to(cum[:-1] + 2 * EPS, (R, U)))
        xe = _first_day(cur["E"], np.broadcast_to(cum[1:], (R, U)))
        proc_end = xe.copy()                                         # 블록 흙이 반출 대기·적치장으로 다 넘어간 날
        ready = xe.copy()                                            # 블록에서 되메움할 흙이 준비된 날
        if UD:                                                       # 세척 블록: 다 씻은 날, 검증 대기 뒤 되메움 가능
            pe = _first_day(cur["W"], np.broadcast_to(cumD[1:], (R, UD)))
            proc_end[:, isD] = pe
            rd = pe + v_lag
            rd[rd >= cur["E"].shape[1]] = np.nan
            ready[:, isD] = rd
        qmark = np.full((R, U), np.nan)
        for r in range(R):
            okp = ~np.isnan(proc_end[r])
            qmark[r, okp] = cur["Qin"][r, proc_end[r, okp].astype(int)]
        removed = _first_day(cur["H"], np.nan_to_num(qmark, nan=np.inf))
        cx = np.fmax(ready, removed)
        cx[np.isnan(ready) | np.isnan(removed)] = np.nan
        exc_start[:, isX], exc_end[:, isX], clean[:, isX] = xs, xe, cx
    failed = np.zeros((R, NU), bool)
    switched = np.zeros((R, NU), bool)
    passes = np.zeros((R, NU), int)
    mixed = np.zeros(R)
    sw_cost = np.zeros((R, n_days))
    sw_t = np.zeros((R, n_days))                                   # 날마다 전환 반출한 무게 (t)
    sw_ton = np.zeros(R)
    if UB and p.get("STAB_FAIL_TO_DISP", 1) and stab["failed"].any():
        # 안정화 실패 블록 → 굴착·반출 장비가 세척·반출 공법 흙을 다 처리한 뒤 파서 바로 싣는다
        if U:
            fin = (cur["E"] >= total - EPS) & (cur["stock"] <= EPS) & (cur["queue"] <= EPS) & (cur["vpile"] <= EPS)
            xdone = np.where(fin.any(axis=1), np.argmax(fin, axis=1), n_days)
        else:
            xdone = np.full(R, -1)
        sw_day = min(exc_day, haul_day)
        tonB = units.ton[isB]
        bidx = np.flatnonzero(isB)
        for r in range(R):
            fb = np.flatnonzero(stab["failed"][r])
            if not len(fb):
                continue
            free = active & dry[r] & (np.arange(n_days) > xdone[r])
            K = np.cumsum(np.where(free, sw_day, 0.0)).tolist()
            _, en_ = _serve(K, (stab["fail_day"][r, fb] + 1).tolist(), tonB[fb].tolist())
            okk = ~np.isnan(en_)
            stab["clean"][r, fb[okk]] = en_[okk]
            stab["end"][r, fb[okk]] = en_[okk]
            switched[r, bidx[fb[okk]]] = True
            # 날마다 실제로 판 무게 (검증 E02): 실패 확정 다음 날부터 들어오는 일감을 하루 능력만큼 처리하는 대기열
            # D(t) = K(t) + min(0, min_{u≤t}(A(u) − K(u))). 상한 안에 못 끝낸 블록의 부분 반출도 날짜에 들어간다
            A = np.zeros(n_days)
            ad = (stab["fail_day"][r, fb] + 1).astype(int)
            inside = ad < n_days
            np.add.at(A, ad[inside], tonB[fb][inside])
            A = np.cumsum(A)
            Kd = np.asarray(K)
            D = Kd + np.minimum(0.0, np.minimum.accumulate(A - Kd))
            sw_t[r] = np.diff(D, prepend=0.0)
            sw_cost[r] = sw_t[r] * uc["DISP"][r]
            sw_ton[r] = D[-1]
        if (sw_t > EPS).any():
            T2 = min(int(np.flatnonzero((sw_t > EPS).any(axis=0)).max()) + 1, n_days)
            if T2 > T:
                cur = {k: np.pad(v, ((0, 0), (0, T2 - T)), mode="edge") for k, v in cur.items()}
                T = T2
    if UB:
        exc_start[:, isB], exc_end[:, isB], clean[:, isB] = stab["start"], stab["end"], stab["clean"]
        failed[:, isB], passes[:, isB] = stab["failed"], stab["passes"]
        mixed = stab["mixed"][:, -1]
    phyto_start = np.full((R, NU), np.nan)
    replant_ha = np.zeros(R)
    if UCn:
        phyto_start[:, isC], clean[:, isC] = phyto["first"], phyto["clean"]
        replant_ha = phyto["replant_ha"]
    # ---- 되메움·정지 (안정화는 복토·정지): 정화 완료 순서대로 줄을 서서 되메움 조가 하루 능력만큼 처리 ----
    # 누적 처리량 D(t) = K(t) + min(0, min_{u≤t}(A(u) − K(u)))  (A = 그날까지 들어온 체적, K = 그날까지 능력)
    bf = np.full((R, NU), np.nan)
    okc = ~np.isnan(clean) & (clean < n_days - 1) & ~isC[None, :]
    vol = units.ton / bd
    bf_day = p["BACKFILL_M3_DAY"] * p["BACKFILL_UNITS"]
    K_bf = np.cumsum(np.where(active[None, :] & dry, bf_day, 0.0), axis=1)
    A_bf = np.zeros((R, n_days))
    rr, uu = np.nonzero(okc)
    np.add.at(A_bf, (rr, clean[rr, uu].astype(int) + 1), vol[uu])      # 정화 완료 다음 날부터 되메움 가능
    A_bf = np.cumsum(A_bf, axis=1)
    D_bf = K_bf + np.minimum(0.0, np.minimum.accumulate(A_bf - K_bf, axis=1))
    for r in range(R):
        idx = np.flatnonzero(okc[r])
        if not len(idx):
            continue
        order = idx[np.argsort(clean[r, idx], kind="stable")]
        b = np.searchsorted(D_bf[r], np.cumsum(vol[order]) - 1e-6, side="left").astype(float)
        b[b >= n_days] = np.nan
        bf[r, order] = b
    if UCn:                                                       # 식물정화는 흙을 옮기지 않아 되메움이 없다
        cc = clean[:, isC]
        bf[:, isC] = np.where(cc < n_days, cc, np.nan)

    # ---- 공통 시간축: 모든 기록 대상 사건(되메움, 안정화 혼합·전환 반출, 첫 식재 비용)이 끝난 날까지 곡선을 늘린다 ----
    #   (검증 E01) 블록이 하나도 안 끝나도 계산 상한 안의 부분 작업(되메움·혼합·전환 반출)이 있던 마지막 날까지 남긴다
    last = [T - 1]
    for a in (bf[:, ~isC], stab["end"] if UB else None, phyto["first"] if UCn else None):
        if a is not None and np.isfinite(a).any():
            last.append(int(np.nanmax(a)))
    for c in (D_bf, stab["mixed"] if UB else None, np.cumsum(sw_t, axis=1)):
        if c is not None:
            inc = np.flatnonzero((np.diff(c, axis=1, prepend=0.0) > EPS).any(axis=0))
            if len(inc):
                last.append(int(inc.max()))
    T = min(max(last) + 1, n_days)
    if T > cur["E"].shape[1]:
        cur = {k: np.pad(v, ((0, 0), (0, T - v.shape[1])), mode="edge") for k, v in cur.items()}
    remix_t = np.zeros(R)                                           # 다시 섞은 무게: 단가가 정해지지 않은 재처리 (원가에 넣지 않음)
    if UB:
        tonB_all = float(units.ton[isB].sum())
        m = stab["mixed"][:, :T]                                   # 누적 섞은 무게 (재처리 포함)
        first = np.minimum(m, tonB_all)                            # 처음 섞은 무게만 단가 × 물량 (STAB_JH는 안정화·복토·식생 묶음 단가)
        cur["cost"] = cur["cost"] + first / bd * uc["STAB"][:, None]
        cur["Bmix"] = m
        cost = cost + first[:, -1] / bd * uc["STAB"]
        remix_t = np.maximum(mixed - tonB_all, 0.0)
        cur["cost"] = cur["cost"] + np.cumsum(sw_cost[:, :T], axis=1)       # 전환 반출: 실은 날에 t × 반출 단가
        cur["SW"] = np.cumsum(sw_t[:, :T], axis=1)                          # 전환 반출 누적 무게 (실제로 판 날, 에너지 일별 기록용)
        cost = cost + sw_cost[:, :T].sum(axis=1)
    planted_ha = np.zeros(R)
    if UCn:
        c_once = units.area_ha[isC] * 1e4 * est.FT2_PER_M2                 # ft² (정적 견적과 같은 면적 단가)
        pc = np.zeros((R, T))
        for r in range(R):
            okf = ~np.isnan(phyto["first"][r]) & (phyto["first"][r] < T)
            np.add.at(pc[r], phyto["first"][r, okf].astype(int), c_once[okf] * uc["PHYTO"][r])
            planted_ha[r] = units.area_ha[isC][okf].sum()
        cur["cost"] = cur["cost"] + np.cumsum(pc, axis=1)
        cost = cost + pc.sum(axis=1)
    cur["Bfill"] = D_bf[:, :T]
    md = dates.month * 100 + dates.day
    window = (((md >= p["PLANT_SPRING_START"]) & (md <= p["PLANT_SPRING_END"]))
              | ((md >= p["PLANT_FALL_START"]) & (md <= p["PLANT_FALL_END"])))
    nxt = np.full(n_days + 1, np.nan)
    for d in range(n_days - 1, -1, -1):                       # 그날 이후 첫 식재 가능일
        nxt[d] = d if window[d] else nxt[d + 1]
    plant = np.full((R, NU), np.nan)
    okb = ~np.isnan(bf)
    plant[okb] = nxt[bf[okb].astype(int)]

    established = plant + p["VEG_ESTABLISH_MONTHS"] * DAYS_PER_MONTH_CAL
    # ---- 준공: 발주 범위의 모든 블록이 정화·되메움(식물정화는 기준 도달)을 마쳐야 유한한 날짜 ----
    unresolved = (failed & ~switched).any(axis=1)              # 안정화 실패 뒤 반출로 바꾸지 않은(또는 못 바꾼) 블록이 남음
    miss = np.isnan(bf).any(axis=1)
    finish = np.where(miss, np.nan, np.nanmax(np.where(np.isnan(bf), -1.0, bf), axis=1))
    status = np.where(~miss, "complete", np.where(unresolved, "unresolved_failure", "horizon_exceeded"))
    # 착수 뒤 준공(못 끝나면 계산한 마지막 날)까지의 작업일과 그중 비·한파로 굴착·운반·혼합을 멈춘 날
    upto = np.where(np.isnan(finish), T - 1, finish).astype(int)
    cnt["work"] = np.cumsum(active)[upto]
    cnt["rain"] = np.cumsum(active[None, :] & ~dry, axis=1)[np.arange(R), upto]
    months = (finish + 1) / DAYS_PER_MONTH_CAL
    late_days = finish + 1 - opts["DEADLINE_MONTHS"] * DAYS_PER_MONTH_CAL
    # ---- 원가: 집행액(상한까지) vs 완공 예상원가 ----
    spent = cost.copy()
    remain = np.zeros(R)
    Wf = cur["W"][:, -1] if U else np.zeros(R)
    remain += np.maximum(totalD - Wf, 0.0) / bd * uc["WASH"]                       # 아직 안 씻은 세척 물량 × 세척 단가
    remain += np.maximum((total - totalD) - HF, 0.0) * uc["DISP"]                  # 아직 안 실은 반출 공법 흙 × 반출 단가
    if UB:
        remain += np.maximum(float(units.ton[isB].sum()) - np.minimum(mixed, units.ton[isB].sum()), 0.0) / bd * uc["STAB"]
    if UCn:
        remain += (units.area_ha[isC].sum() - planted_ha) * 1e4 * est.FT2_PER_M2 * uc["PHYTO"]
    known = ~unresolved                                                            # 실패 블록의 처리 방법·비용은 모른다
    if UD:
        # 이미 나온 불합격토 중 아직 안 실은 것 + 아직 안 씻은 흙에서 나올 불합격토(그 회차 세척률의 기댓값, 배치 흔들림 제외)
        left = qC if fines_in_price else np.maximum(cur["queue"][:, -1] - qF, 0.0)
        tonD = np.diff(cumD)
        unwashed = np.clip(cumD[1:][:, None] - Wf[None, :], 0.0, tonD[:, None])          # (블록, 회차)
        col_site = np.rint(np.clip(e_site, 0, EFF_GRID[-1]) / EFF_STEP).astype(int)
        coarse_f = (1 - w_fine)[None, :] * failD[:, col_site].astype(float)              # 블록별 기준 초과 조립분 비율
        future = (unwashed * (coarse_f if fines_in_price else w_fine[None, :] + coarse_f)).sum(axis=0)
        remain += (left + future) * uc["DISP"]
    completion = np.where(known, spent + np.where(miss, remain, 0.0), np.nan)
    cost_status = np.where(~known, "undetermined", np.where(miss, "estimated_remaining", "complete"))
    unpriced = []
    if UCn:
        unpriced.append("식물정화 해마다 다시 심기·수확·폐기비")
    if (remix_t > 0).any():
        unpriced.append("안정화 재처리(다시 섞기)·재시험비")
    return {"runs": R, "units": units, "dates": dates, "work": work, "mob_days": mob,
            "exc_start": exc_start, "exc_end": exc_end, "clean": clean, "backfill": bf, "plant": plant,
            "failed": failed, "switched": switched, "passes": passes, "established": established,
            "phyto_start": phyto_start, "replant_ha": replant_ha, "r_phyto": r_phyto,
            "finish_day": finish, "months": months, "late_days": late_days, "status": status,
            "complete": ~miss, "unresolved": unresolved,
            "curves": cur, "counts": cnt, "direct": completion, "cost": completion, "spent_cost": spent,
            "cost_status": cost_status, "unpriced": unpriced, "remix_ton": remix_t,
            "e_site": e_site, "wash_rate": wash_rate, "stab_rate": stab_rate, "stab_red": red_site, "uc": uc,
            "w_fine": w_fine, "weather_year": wyear, "dry": dry & active[None, :], "wash_ok": wash_ok & active[None, :],
            "caps": {"stock_t": s_cap, "queue_t": q_cap, "treated_t": v_cap, "verify_days": v_lag,
                     "wash_day": wash_day, "exc_day": exc_day,
                     "haul_day": haul_day, "stab_day": stab_day, "backfill_m3_day": bf_day,
                     "plant_ha_day": p["PHYTO_CREW"] / p["PHYTO_LABOR_MD_HA"]},
            "totals": {"ton": total, "ton_wash": totalD, "hauled": H, "backfilled": back,
                       "ton_stab": float(units.ton[isB].sum()), "stab_mixed": mixed, "switched_ton": sw_ton}}


# ---------------- 화면용 요약 ----------------
def pq(x, q: float) -> float:
    """전체 N회 표본의 분위수 (경험적 누적분포의 역함수, nearest-rank: 정렬한 값의 ceil(q·N)−1번째, 보간 없음).
    NaN(계산 상한 안 미완료, 비용 미정)은 가장 뒤에 둔다. 고른 순위가 그런 회차면 inf를 돌려준다 = '상한 초과/미정'
    (영원히 안 끝난다는 뜻이 아님). 모든 화면·최적화가 이 함수로 공기·원가 분위수를 낸다."""
    x = np.asarray(x, float).ravel()
    if x.size == 0:
        raise ValueError("빈 표본")
    if not (0 < q <= 1):
        raise ValueError(f"q는 (0, 1] 범위: {q}")
    s = np.sort(np.where(np.isnan(x), np.inf, x))
    return float(s[int(np.ceil(q * x.size)) - 1])


def fmt_q(v: float, unit: str = "", f: str = "{:,.1f}", undetermined: str = "상한 초과") -> str:
    """pq 값 표시: inf면 '상한 초과'(공기) 또는 '미정'(원가)."""
    return undetermined if not np.isfinite(v) else f.format(v) + unit


def on_time_share(res: dict) -> float:
    """기한 안 준공 확률 = 전체 N회 중 기한 안에 모든 블록을 끝낸 회차 비율. 계산 상한이 기한보다 길어서 상한 안에
    못 끝난 회차는 기한도 넘긴 것으로 확정된다 (상한이 기한보다 짧으면 판정할 수 없어 ValueError)."""
    late = res["late_days"]
    return float((np.isfinite(late) & (late <= 0)).mean())


def schedule_summary(res: dict, deadline_months: float) -> dict:
    """③·④ 화면용 요약: 준공(개월)·원가 분포와 기한 준수 확률. 시뮬레이션 상한 안에 못 끝난 회차는 공기 NaN,
    늦은 개월 수 무한대(지체상금 상한까지)로 둔다. 늦은 개월 = 늦은 날수 ÷ (365/12) (lib/bid.py와 같은 한 달).
    분위수는 pq(전체 N회, 미완료·미정은 '상한 초과/미정' = NaN으로 돌려준다)."""
    mo, late = res["months"], res["late_days"]
    done = np.isfinite(mo)
    late_m = np.where(np.isfinite(late), late, np.inf) / (365 / 12)
    nan_if_inf = lambda v: v if np.isfinite(v) else float("nan")
    horizon_m = len(res["dates"]) / DAYS_PER_MONTH_CAL if "dates" in res else np.inf
    if deadline_months > horizon_m:
        raise ValueError("기한이 계산 상한보다 길어 미완료 회차의 기한 준수를 판정할 수 없음")
    return {"months": mo, "late_months": late_m, "cost": res["cost"], "runs": res["runs"],
            "unfinished": float((~done).mean()), "on_time": float((np.isfinite(late) & (late <= 0)).mean()),
            "months_p50": nan_if_inf(pq(mo, .5)), "months_p80": nan_if_inf(pq(mo, .8)), "months_p90": nan_if_inf(pq(mo, .9)),
            "cost_p10": nan_if_inf(pq(res["cost"], .1)), "cost_p50": nan_if_inf(pq(res["cost"], .5)),
            "cost_p90": nan_if_inf(pq(res["cost"], .9)), "cost_undetermined": float(np.isnan(res["cost"]).mean())}


def month_grid(res: dict) -> np.ndarray:
    """착공 후 0, 1, 2, … 개월째의 날 번호 (가장 늦은 식재일까지)."""
    last = np.nanmax(res["established"]) if np.isfinite(res["established"]).any() else len(res["dates"]) - 1
    last = min(last, len(res["dates"]) - 1)
    m = int(np.ceil((last + 1) / DAYS_PER_MONTH_CAL)) + 1
    return np.minimum(np.round(np.arange(m + 1) * DAYS_PER_MONTH_CAL), len(res["dates"]) - 1).astype(int)


def area_curves(res: dict, qs=(0.1, 0.5, 0.9)) -> pd.DataFrame:
    """개월째마다 교란(공사 중)·정화 완료·식재 완료·식생 정착·식물정화 중 면적(ha)의 분위수."""
    a = res["units"].area_ha
    rows = []
    for k, d in enumerate(month_grid(res)):
        dist = ((res["exc_start"] <= d) & ~(res["backfill"] <= d)) @ a
        clean = (res["clean"] <= d) @ a
        plant = (res["plant"] <= d) @ a
        est_ = (res["established"] <= d) @ a
        phy = ((res["phyto_start"] <= d) & ~(res["clean"] <= d)) @ a
        row = {"month": k}
        for name, v in (("disturbed", dist), ("clean", clean), ("planted", plant), ("established", est_),
                        ("phyto", phy)):
            for q in qs:
                row[f"{name}_p{int(q * 100)}"] = float(np.quantile(v, q))
        rows.append(row)
    return pd.DataFrame(rows)


def daily_quantiles(res: dict, key: str, qs=(0.1, 0.5, 0.9)) -> pd.DataFrame:
    """일별 곡선(누적 처리량·원가, 야적량 등)을 달 단위로 줄여 분위수로. 계산이 끝난 뒤는 마지막 값을 유지한다."""
    c = res["curves"][key]
    T = c.shape[1]
    days = np.minimum(month_grid(res), T - 1)
    v = c[:, days]
    return pd.DataFrame({"month": np.arange(len(days)), **{f"p{int(q * 100)}": np.quantile(v, q, axis=0) for q in qs}})


def unit_probability(res: dict, kind: str, month: int) -> np.ndarray:
    """블록마다 '착공 후 month개월째까지 그 단계가 끝났을' 확률. kind = clean | backfill | plant | established | exc_start. 재처리 한도 초과 블록은 끝나지 않은 것으로 센다."""
    d = month * DAYS_PER_MONTH_CAL
    return (res[kind] <= d).mean(axis=0)


def paint(units: Units, values: np.ndarray, shape: tuple) -> np.ndarray:
    """블록 값 → 격자 (블록 밖은 NaN)."""
    g = np.full(shape, np.nan)
    for ij, v in zip(units.cells, values):
        g[ij[:, 0], ij[:, 1]] = v
    return g
