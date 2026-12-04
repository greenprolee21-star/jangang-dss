"""공정 계획 화면(⑩)용 분석: ⑦ 공정 시뮬레이션 결과를 공정 단계별로 다시 읽는다 (산업공학식 공정 관리 지표).

새 가정을 만들지 않고, lib/process_sim.simulate의 일별 누적 곡선·블록 날짜만 다시 센다.
- 단계별 시작·끝 (공정표): 누적 곡선이 처음 늘어난 날 ~ 최종값에 닿은 날. 회차마다 계산해 분위수로
- 가동률 = 실제 처리량 ÷ (하루 능력 × 그 공정이 일할 수 있던 날) — 그 공정이 시작해서 끝날 때까지
- 앞 대기 물량(WIP) = 그 공정 앞에 쌓인 흙 (야적장·반출 대기장·처리토 적치장·되메움 대기)
- 임계 공정 지수(criticality index) = 반복 중 그 공정이 '가장 늦게 끝난 상류 공정'이었던 비율
  (확률적 CPM에서 쓰는 몬테카를로 임계도. 상류 공정이 다 끝난 뒤 되메움 꼬리 일수도 함께 센다)
- 관리 기준선 = 착공 후 개월째마다 누적 처리량의 P10·P50·P90 (공사 중 실적과 비교하는 선)
- 굴착 순서 비교 지표: 비소 잔류 가중 기간, 고농도 구역 정화 시점, 장비 이동 거리·떨어진 곳으로 옮긴 횟수,
  물길·바람 재오염 노출(상대 지표). 재오염이 실제로 얼마나 일어나는지는 근거가 없어 비용으로 바꾸지 않는다
"""
import warnings

import numpy as np
import pandas as pd

from lib import hydro, plume

warnings.filterwarnings("ignore", message="All-NaN slice encountered", category=RuntimeWarning)
warnings.filterwarnings("ignore", message="invalid value encountered in scalar subtract", category=RuntimeWarning)
from lib import process_sim as ps

DPM = ps.DAYS_PER_MONTH_CAL
EPS = 1e-6
STAGES = {"prep": "착수·준비", "exc": "굴착", "wash": "세척", "verify": "세척토 검증", "haul": "반출",
          "stab": "안정화", "phyto": "식물정화", "backfill": "되메움·정지", "plant": "식재", "estab": "관리기간 경과"}
UPSTREAM = ("exc", "wash", "verify", "haul", "stab", "phyto")      # 되메움·정지 앞에서 끝나야 하는 공정
WIND_NEIGHBOR_M = 100.0     # 바람 재오염 지표에서 '이웃 블록'으로 보는 거리 (가정, 블록 2칸)


# ---------------- 바람 ----------------
def wind_axis(site: str = "janghang") -> tuple[float, float]:
    """바람장미(불어 가는 방향별 상대 빈도)의 합성 단위 벡터 (동, 북). 굴착 순서 'upwind'에 쓴다."""
    rose = plume.load_rose(site)
    ang = np.radians(np.arange(len(rose)) * 360 / len(rose))
    ex, ny = float((rose * np.sin(ang)).sum()), float((rose * np.cos(ang)).sum())
    n = np.hypot(ex, ny)
    return ex / n, ny / n


def wind_to_deg(site: str = "janghang") -> float:
    ex, ny = wind_axis(site)
    return float(np.degrees(np.arctan2(ex, ny)) % 360)


# ---------------- 곡선 도우미 ----------------
def _first_rise(c: np.ndarray) -> np.ndarray:
    """회차마다 누적 곡선이 처음 0보다 커진 날 (없으면 NaN)."""
    pos = c > EPS
    return np.where(pos.any(axis=1), np.argmax(pos, axis=1), np.nan).astype(float)


def _reach_final(c: np.ndarray) -> np.ndarray:
    """회차마다 누적 곡선이 최종값에 닿은 날 (최종값이 0이면 NaN)."""
    fin = c[:, -1:]
    hit = c >= fin - EPS * np.maximum(fin, 1.0)
    out = np.argmax(hit, axis=1).astype(float)
    out[fin[:, 0] <= EPS] = np.nan
    return out


def _nanmax_strict(a: np.ndarray) -> np.ndarray:
    """행마다 최댓값. 하나라도 NaN(상한 안 미완료)이면 NaN."""
    out = np.max(np.nan_to_num(a, nan=-1.0), axis=1).astype(float)
    out[np.isnan(a).any(axis=1)] = np.nan
    return out


def _need(res: dict) -> np.ndarray:
    """준공 계산에 들어가는 블록 = 발주 범위의 모든 블록 (실패해도 빼지 않는다, process_sim의 준공 정의와 같음)."""
    return np.ones_like(res["failed"], dtype=bool)


# ---------------- 공정 단계별 시점 ----------------
def stage_times(res: dict) -> dict:
    """단계 → (시작일, 끝난 날) 회차별 배열 (착공 후 달력일). 그 공정이 없으면 빠진다."""
    u, cur = res["units"], res["curves"]
    R = res["runs"]
    m = u.method
    isX, isB, isC = np.isin(m, ["D", "F"]), m == "B", m == "C"
    need = _need(res)
    out = {"prep": (np.zeros(R), np.full(R, float(res["mob_days"])))}
    if isX.any():
        out["exc"] = (np.nanmin(res["exc_start"][:, isX], axis=1), _nanmax_strict(res["exc_end"][:, isX]))
        # 굴착 계통이 상한 안에 다 비워졌는지 (아니면 곡선의 마지막 값은 '끝'이 아니다)
        tol = 1e-6 * max(float(res["totals"]["ton"]), 1.0)
        done = ((cur["E"][:, -1] >= res["totals"]["ton"] - tol) & (cur["stock"][:, -1] <= tol)
                & (cur["queue"][:, -1] <= tol) & (cur["vpile"][:, -1] <= tol))
        fin = lambda e: np.where(done, e, np.nan)
    if (m == "D").any():
        ws, we = _first_rise(cur["W"]), fin(_reach_final(cur["W"]))
        out["wash"] = (ws, we)
        if (cur["back"][:, -1] > EPS).any():            # 합격토가 하나도 없으면 검증할 흙이 없다 (해당 없음)
            ve = _reach_final(cur["back"])
            out["verify"] = (ws + res["caps"]["verify_days"], fin(np.where(np.isnan(ve), we, ve)))
    if isX.any() and (cur["H"][:, -1] > EPS).any():
        out["haul"] = (_first_rise(cur["H"]), fin(_reach_final(cur["H"])))
    if isB.any():
        cl = np.where(need[:, isB], res["clean"][:, isB], -1.0)
        out["stab"] = (np.nanmin(res["exc_start"][:, isB], axis=1), _nanmax_strict(cl))
    if isC.any():
        out["phyto"] = (np.nanmin(res["phyto_start"][:, isC], axis=1), _nanmax_strict(res["clean"][:, isC]))
    nc = ~isC
    if nc.any():
        bf = np.where(need[:, nc], res["backfill"][:, nc], -1.0)
        out["backfill"] = (_first_rise(cur["Bfill"]), _nanmax_strict(bf))      # 시작 = 실제로 처음 되메운 날
        pl = np.where(need[:, nc], res["plant"][:, nc], -1.0)
        out["plant"] = (np.nanmin(res["plant"][:, nc], axis=1), _nanmax_strict(pl))
        es = np.where(need[:, nc], res["established"][:, nc], -1.0)
        out["estab"] = (out["plant"][0], _nanmax_strict(es))
    return out


def _q(x: np.ndarray, q: float) -> float:
    """공통 분위수(process_sim.pq, nearest-rank, 미완료는 뒤)를 일 → 개월로. 상한 초과면 NaN."""
    v = ps.pq(x, q)
    return v / DPM if np.isfinite(v) else float("nan")


def gantt(res: dict) -> pd.DataFrame:
    """공정표: 단계별 시작 P50, 끝 P10·P50·P90 (개월), 상한 안 미완료 비율."""
    rows = []
    for k, (s, e) in stage_times(res).items():
        rows.append({"key": k, "공정": STAGES[k],
                     "start_p50": float(np.nanmedian(s)) / DPM if np.isfinite(s).any() else np.nan,
                     "end_p10": _q(e, .1), "end_p50": _q(e, .5), "end_p90": _q(e, .9),
                     "unfinished": float(np.isnan(e).mean())})
    return pd.DataFrame(rows)


def criticality(res: dict) -> dict:
    """'마지막에 끝난 상류 공정' 비율: 회차마다 되메움 앞 공정 중 가장 늦게 끝난 공정 (검증 M01).
    CPM의 여유시간 0 경로나 준공 민감도 임계확률이 아니다. 동률(같은 날 끝남)과 미완료(상한 안에 못 끝남) 회차는
    한 공정에 몰지 않고 tie·unfinished로 따로 센다. tail_days = 마지막 상류 공정 뒤 준공까지 일수(P50, 끝난 회차)."""
    t = stage_times(res)
    keys = [k for k in UPSTREAM if k in t]
    if not keys:
        return {"share": {}, "tie": 0.0, "unfinished": 0.0, "tail_days": np.nan}
    ends = np.stack([np.where(np.isnan(t[k][1]), np.inf, t[k][1]) for k in keys], axis=1)
    up = ends.max(axis=1)
    unf = ~np.isfinite(up)
    tie = ~unf & ((ends == up[:, None]).sum(axis=1) > 1)
    last = np.argmax(ends, axis=1)
    share = {k: float(((last == i) & ~unf & ~tie).mean()) for i, k in enumerate(keys)}
    fin = res["finish_day"]
    tail = np.where(np.isfinite(up) & np.isfinite(fin), fin - up, np.nan)
    return {"share": share, "tie": float(tie.mean()), "unfinished": float(unf.mean()),
            "tail_days": float(np.nanmedian(tail)) if np.isfinite(tail).any() else np.nan}


# ---------------- 가동률·멈춘 날·앞 대기 ----------------
def _window_util(done: np.ndarray, capday: np.ndarray, s: np.ndarray, e: np.ndarray):
    """회차마다 [s, e] 구간의 (처리량 ÷ 능력, 일한 날, 일할 수 있었는데 놀았던 날)."""
    R, T = done.shape
    idx = np.arange(T)[None, :]
    s_, e_ = np.nan_to_num(s, nan=0)[:, None], np.nan_to_num(e, nan=T - 1)[:, None]
    win = (idx >= s_) & (idx <= e_)
    cap = np.where(win, capday, 0.0)
    worked = win & (done > EPS)
    idle = win & (capday > EPS) & (done <= EPS)
    util = np.where(win, done, 0.0).sum(axis=1) / np.maximum(cap.sum(axis=1), EPS)
    return util, worked.sum(axis=1), idle.sum(axis=1)


def _ready_backlog(res: dict, bd: float) -> np.ndarray:
    """되메움 대기 물량 (m³, 회차 × 날): 정화가 끝난 블록 체적 누계 − 되메움한 누계."""
    u = res["units"]
    T = res["curves"]["Bfill"].shape[1]
    vol = u.ton / bd
    A = np.zeros((res["runs"], T + 1))
    cl = res["clean"]
    ok = (u.method != "C")[None, :] & np.isfinite(cl) & (cl < T - 1) & _need(res)
    rr, uu = np.nonzero(ok)
    np.add.at(A, (rr, cl[rr, uu].astype(int) + 1), vol[uu])
    return np.maximum(np.cumsum(A, axis=1)[:, :T] - res["curves"]["Bfill"], 0.0)


def stage_kpis(res: dict, bd: float) -> pd.DataFrame:
    """단계별 하루 능력·가동률·일한 날·논 날·앞 대기 최대(회차 중앙값)."""
    cur, caps, cnt = res["curves"], res["caps"], res["counts"]
    t = stage_times(res)
    T = cur["E"].shape[1]
    dry, wok = res["dry"][:, :T].astype(float), res["wash_ok"][:, :T].astype(float)
    med = lambda a: float(np.nanmedian(a))
    rows = []

    def add(key, done, capday, cap_txt, wip=None, wip_name="", notes=None):
        s, e = t[key]
        util, worked, idle = _window_util(done, capday, s, e)
        rows.append({"key": key, "공정": STAGES[key], "하루 능력": cap_txt, "가동률": med(util),
                     "일한 날": med(worked), "논 날": med(idle),
                     "앞 대기 최대 (m³)": med(wip.max(axis=1)) if wip is not None else np.nan, "앞 대기": wip_name,
                     **(notes or {})})

    if "exc" in t:
        add("exc", np.diff(cur["E"], axis=1, prepend=0.0), caps["exc_day"] * dry, f"{caps['exc_day']:,.0f} t",
            notes={"막힘": med(cnt["exc_full"])})
    if "wash" in t:
        wd = np.asarray(caps["wash_day"], float).reshape(-1, 1)
        add("wash", np.diff(cur["W"], axis=1, prepend=0.0), wd * wok, f"{float(np.median(caps['wash_day'])):,.0f} t",
            cur["stock"] / bd, "야적장 (세척 대기)",
            notes={"굶음": med(cnt["plant_starved"]), "막힘": med(cnt["plant_blocked"] + cnt["pile_full"])})
    if "verify" in t:
        rows.append({"key": "verify", "공정": STAGES["verify"], "하루 능력": f"결과까지 {caps['verify_days']}일",
                     "가동률": np.nan, "일한 날": np.nan, "논 날": np.nan,
                     "앞 대기 최대 (m³)": med((cur["vpile"] / bd).max(axis=1)), "앞 대기": "처리토 적치장 (검증 대기)"})
    if "haul" in t:
        add("haul", np.diff(cur["H"], axis=1, prepend=0.0), caps["haul_day"] * dry, f"{caps['haul_day']:,.0f} t",
            cur["queue"] / bd, "반출 대기장")
    if "stab" in t and "Bmix" in cur:
        sd = np.asarray(caps["stab_day"], float).reshape(-1, 1)
        add("stab", np.diff(cur["Bmix"], axis=1, prepend=0.0), sd * dry, f"{float(np.median(caps['stab_day'])):,.0f} t")
    if "phyto" in t:
        rows.append({"key": "phyto", "공정": STAGES["phyto"], "하루 능력": f"식재 {caps['plant_ha_day']:.2f} ha",
                     "가동률": np.nan, "일한 날": np.nan, "논 날": np.nan, "앞 대기 최대 (m³)": np.nan, "앞 대기": ""})
    if "backfill" in t:
        add("backfill", np.diff(cur["Bfill"], axis=1, prepend=0.0), caps["backfill_m3_day"] * dry,
            f"{caps['backfill_m3_day']:,.0f} m³", _ready_backlog(res, bd), "되메움 대기 (정화 완료)")
    return pd.DataFrame(rows)


def bottleneck(kpi: pd.DataFrame) -> str | None:
    """가동률이 가장 높은 공정 (흙을 옮기는 공정 중, 검증 M01: 개선 효과가 가장 큰 자원이라는 보장은 없다 → 화면은
    '장비를 하나 더 두면' 비교를 함께 보여 준다). 가동률이 없으면 None."""
    k = kpi.dropna(subset=["가동률"])
    k = k[k["key"].isin(["exc", "wash", "haul", "stab", "backfill"])]
    return None if k.empty else str(k.loc[k["가동률"].idxmax(), "key"])


# ---------------- 관리 기준선 ----------------
CONTROL = {"exc": ("E", "t"), "wash": ("W", "t"), "haul": ("H", "t"), "stab": ("Bmix", "t"), "backfill": ("Bfill", "m3")}


def control_lines(res: dict, key: str, bd: float) -> pd.DataFrame | None:
    """착공 후 개월째마다 누적 처리량 (m³) P10·P50·P90과 전체 대비 비율(P50 기준)."""
    if key not in CONTROL or CONTROL[key][0] not in res["curves"]:
        return None
    ck, unit = CONTROL[key]
    q = ps.daily_quantiles(res, ck)
    div = bd if unit == "t" else 1.0
    u = res["units"]
    target = {"E": res["totals"]["ton"], "W": res["totals"]["ton_wash"],
              "Bfill": float((u.ton[u.method != "C"]).sum()) / bd * div}       # 되메움 목표 = 식물정화 밖 블록 체적
    if ck in target:
        tot = float(target[ck]) / div
    else:                     # 반출·안정화 혼합 총량은 불합격·재처리에 따라 회차마다 다르다 → 다 끝난 회차의 최종값 중앙값
        fin = res["curves"][ck][res["complete"], -1]
        tot = float(np.median(fin)) / div if len(fin) else float("nan")
    df = pd.DataFrame({"month": q["month"], "p10": q["p10"] / div, "p50": q["p50"] / div, "p90": q["p90"] / div})
    df["pct_p50"] = df["p50"] / max(tot, EPS)
    df.attrs["total"] = tot
    return df


# ---------------- 물질 흐름 ----------------
def mass_flow(res: dict) -> dict:
    """흙의 흐름 (t): 세척·반출·안정화·식물정화로 들어간 흙과 세척 뒤 갈래. 갈래 합이 맞도록 반출량이 중앙값인 회차 하나의 값을 쓴다."""
    u, tot = res["units"], res["totals"]
    r = int(np.argsort(tot["hauled"])[len(tot["hauled"]) // 2])
    wash_in = float(tot["ton_wash"])
    disp_direct = float(tot["ton"]) - wash_in
    fines = float(res["w_fine"][r] * wash_in)
    coarse_fail = max(float(res["curves"]["Qin"][r, -1]) - disp_direct - fines, 0.0)
    return {"run": r, "wash_in": wash_in, "fines": fines, "coarse_fail": coarse_fail,
            "coarse_ok": max(wash_in - fines - coarse_fail, 0.0), "disp_direct": disp_direct,
            "stab": float(tot["ton_stab"]), "switched": float(tot["switched_ton"][r]),
            "phyto_ha": float(u.area_ha[u.method == "C"].sum()), "hauled": float(tot["hauled"][r]),
            "backfilled": float(tot["backfilled"][r])}


# ---------------- 굴착 순서 비교 ----------------
def block_xy(units, origin: tuple) -> np.ndarray:
    lat0, lon0 = origin
    x = (units.lon - lon0) * 111320 * np.cos(np.radians(lat0))
    y = (units.lat - lat0) * 110574
    return np.stack([x, y], axis=1)


def block_key(units) -> list:
    """블록을 순서와 상관없이 가리키는 열쇠 (첫 칸 좌표)."""
    return [tuple(int(v) for v in c[0]) for c in units.cells]


def downstream_pairs(units, elev: np.ndarray, cell_m: float) -> dict:
    """블록 a → a의 가장 낮은 칸에서 D8로 따라 내려가며 지나는 다른 블록들 (열쇠는 block_key)."""
    filled = hydro.fill(elev)
    d8 = hydro.flow_dir(filled, cell_m)
    bid = np.full(elev.shape, -1, int)
    for k, c in enumerate(units.cells):
        bid[c[:, 0], c[:, 1]] = k
    keys = block_key(units)
    out = {}
    for k, c in enumerate(units.cells):
        z = elev[c[:, 0], c[:, 1]]
        i, j = c[int(np.argmin(z))]
        seen = []
        for (pi, pj) in hydro.trace(int(i), int(j), d8, elev):
            b = bid[pi, pj]
            if b >= 0 and b != k and keys[b] not in seen:
                seen.append(keys[b])
        out[keys[k]] = seen
    return out


def wind_pairs(units, origin: tuple, rose: np.ndarray, radius_m: float = WIND_NEIGHBOR_M) -> dict:
    """블록 a → [(b, 가중치)]: a에서 radius 안의 블록 b, 가중치 = a→b 방향으로 바람이 불어 가는 상대 빈도(평균 1)."""
    xy = block_xy(units, origin)
    keys = block_key(units)
    out = {}
    for a in range(units.n):
        dx, dy = xy[:, 0] - xy[a, 0], xy[:, 1] - xy[a, 1]
        dist = np.hypot(dx, dy)
        nb = np.flatnonzero((dist <= radius_m) & (dist > 0))
        brg = np.degrees(np.arctan2(dx[nb], dy[nb])) % 360
        out[keys[a]] = [(keys[b], float(w)) for b, w in zip(nb, plume.dir_weight(rose, brg))]
    return out


def _exposure_overlap(res: dict, pairs: dict, weighted: bool) -> np.ndarray:
    """회차마다 Σ (블록 a를 파거나 섞는 동안 이미 정화가 끝난 b가 노출된 날수 × 가중치). 식물정화 블록은 흙을 파지 않아 a에서 뺀다."""
    u = res["units"]
    keys = block_key(u)
    pos = {k: i for i, k in enumerate(keys)}
    A, B, W = [], [], []
    for a in np.flatnonzero(u.method != "C"):
        for item in pairs.get(keys[a], []):
            b, w = item if weighted else (item, 1.0)
            if b in pos:
                A.append(a)
                B.append(pos[b])
                W.append(w)
    if not A:
        return np.zeros(res["runs"])
    A, B, W = np.array(A), np.array(B), np.array(W)
    s, e, c = res["exc_start"][:, A], res["exc_end"][:, A], res["clean"][:, B]
    ov = np.maximum(np.nan_to_num(e, nan=0.0) - np.maximum(np.nan_to_num(s, nan=0.0), np.nan_to_num(c, nan=np.inf)), 0.0)
    return ov @ W


def order_metrics(res: dict, origin: tuple, down: dict, wind: dict, standard: float) -> dict:
    """한 굴착 순서의 비교 지표 (회차 중앙값)."""
    u = res["units"]
    mo = res["months"]
    done = np.isfinite(mo)
    nc = u.method != "C"
    w = (np.maximum(u.conc_mean - standard, 0.0) * u.ton)[nc]                 # 기준 초과분 × 흙 무게
    cl = res["clean"][:, nc]
    resid = (cl @ w) / max(w.sum(), EPS) / DPM if w.sum() > 0 else np.full(res["runs"], np.nan)   # 미완료 블록이 있으면 NaN
    hi = (u.zone == max(u.zone)) & nc if len(u.zone) else np.zeros(0, bool)
    hi_c = _nanmax_strict(res["clean"][:, hi]) / DPM if hi.any() else np.full(res["runs"], np.nan)
    xy = block_xy(u, origin)
    move, jumps = 0.0, 0
    for sel in (np.isin(u.method, ["D", "F"]), u.method == "B"):          # 굴착 장비와 안정화 장비는 따로 움직인다
        p = xy[sel]
        if len(p) > 1:
            d = np.hypot(*np.diff(p, axis=0).T)
            move += float(d.sum())
            jumps += int((d > 75.0).sum())        # 50 m 블록 대각선(약 71 m)보다 멀면 붙어 있지 않은 블록으로 옮긴 것
    return {"months_p50": _q(np.where(done, mo * DPM, np.nan), .5),
            "months_p80": _q(np.where(done, mo * DPM, np.nan), .8),
            "on_time": ps.on_time_share(res), "cost_p50": ps.pq(res["cost"], .5),
            "resid_months": float(np.nanmedian(resid)), "hi_clean_months": float(np.nanmedian(hi_c)),
            "move_km": move / 1000, "jumps": jumps,
            "water": float(np.median(_exposure_overlap(res, down, False))),
            "wind": float(np.median(_exposure_overlap(res, wind, True)))}


def path_lonlat(units) -> list:
    """굴착 장비(굴착 블록이 없으면 안정화 장비)가 지나는 순서대로 이은 점 ([[lon, lat], ...])."""
    sel = np.isin(units.method, ["D", "F"])
    if not sel.any():
        sel = units.method == "B"
    return [[float(lo), float(la)] for la, lo in zip(units.lat[sel], units.lon[sel])]
