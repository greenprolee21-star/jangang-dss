"""시설별 배출원 비소 지도 (교수님 피드백 3: 굴뚝 하나 대신 제련소 시설 위치마다 배출원을 둔다).

lib/plume.py의 지도는 오염이 굴뚝 한 곳에서 나왔다고 보고, 거리에 따라 줄어드는 모양을 타코마에서 배워 옮긴다.
타코마 굴뚝은 매우 높고 배출 규모가 커서 그 모양을 그대로 쓰면 넓게 퍼진다. 제련소 주변 흙의 비소는 굴뚝뿐 아니라
원료 야적장·배소로·슬래그 적치장처럼 낮은 곳에서 날린 먼지에서도 오며, 이런 먼지는 멀리 못 가고 시설 가까이 떨어진다.

모형 (더하기 꼴, 농도 단위에서 더한 뒤 로그로 맞춘다)
    C = exp(γ·숲비율) × [ 배경 + Σ_s Q_s · k_s(거리, 방향) ]
    k_s = 그 시설 점(면이면 면 안 점들의 평균)에서  (L/(r+L))^b × (그 방향으로 바람이 부는 상대 빈도)^β
- 굴뚝: L·b·β는 타코마에서 배운 값 (plume_params.csv의 R0_M, −DECAY_B, WIND_BETA)
- 낮은 배출원(지상 시설): L·b는 후보 값 중 묶음 교차검증으로 고른다. β는 굴뚝과 같다
- 배경, 시설 묶음별 세기 Q(0 이상), 숲 계수 γ는 장항 실측 110점에 맞춘다 (scipy least_squares, 로그 잔차)
- 세기 Q는 실측에 맞춘 값이지 실제 배출량이 아니다

데이터의 한계: 장항 실측 110점은 모두 굴뚝의 북~북동쪽(방위 339°~65°), 거리 0.5~2.7 km에 있다.
남·서쪽과 500 m 안쪽은 실측이 없어 그 방향·거리의 지도는 모형이 넘겨짚은 값이다.
배출원 위치: data/v2/janghang_sources.geojson (시설마다 출처·확실성 표시).
"""
import json
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from lib import plume

SOURCES_FILE = plume.V2 / "janghang_sources.geojson"
PARAMS_FILE = plume.V2 / "source_params.csv"            # scripts/fit_sources.py가 쓴다
COMPARE_FILE = plume.V2 / "source_model_compare.csv"
AREA_STEP_M = 25.0                                # 면 배출원 안을 이 간격의 점으로 나눠 평균한다
GROUND_L_M = (50.0, 100.0, 200.0, 400.0, 800.0)   # 낮은 배출원 거리 척도 후보 (교차검증으로 고름)
GROUND_B = (1.0, 2.0, 3.0)                        # 낮은 배출원 감소 지수 후보


def load_params() -> dict:
    import pandas as pd
    return {r.param_id: float(r.value) for r in pd.read_csv(PARAMS_FILE).itertuples()}


def load_compare():
    import pandas as pd
    return pd.read_csv(COMPARE_FILE)


# ---------------- 배출원 읽기 ----------------
def _inside(px, py, poly):
    """짝수-홀수 규칙으로 점이 다각형 안에 있는지 (평면 좌표)."""
    inside = np.zeros(len(px), bool)
    x0, y0 = poly[:, 0], poly[:, 1]
    x1, y1 = np.roll(x0, -1), np.roll(y0, -1)
    for a, b, c, d in zip(x0, y0, x1, y1):
        cross = ((b > py) != (d > py)) & (px < (c - a) * (py - b) / np.where(d == b, 1e-12, d - b) + a)
        inside ^= cross
    return inside


def _area_points(coords, ref):
    """다각형(경위도) 안을 AREA_STEP_M 간격 점으로 채운 (위도, 경도) 배열. 너무 작으면 꼭짓점 평균 한 점."""
    lat0, lon0 = ref
    c = np.asarray(coords, float)
    kx = plume.M_PER_DEG * np.cos(np.radians(lat0))
    xy = np.column_stack([(c[:, 0] - lon0) * kx, (c[:, 1] - lat0) * plume.M_PER_DEG])
    gx = np.arange(xy[:, 0].min(), xy[:, 0].max() + AREA_STEP_M, AREA_STEP_M)
    gy = np.arange(xy[:, 1].min(), xy[:, 1].max() + AREA_STEP_M, AREA_STEP_M)
    X, Y = np.meshgrid(gx, gy)
    ins = _inside(X.ravel(), Y.ravel(), xy)
    if not ins.any():
        return np.array([[c[:, 1].mean(), c[:, 0].mean()]])
    return np.column_stack([lat0 + Y.ravel()[ins] / plume.M_PER_DEG, lon0 + X.ravel()[ins] / kx])


def load_sources(path: Path = SOURCES_FILE, sensitivity: bool = False, groups: tuple | None = None) -> list[dict]:
    """배출원 목록. 각 항목: id, group(같은 세기를 공유하는 묶음), kind('stack'|'ground'), name, pts((k,2) 위도·경도),
    source(출처), confidence. sensitivity_only 표시 시설은 sensitivity=True일 때만 넣는다. groups를 주면 그 묶음만."""
    gj = json.loads(Path(path).read_text(encoding="utf-8"))
    ref = plume.stack_janghang()
    out = []
    for f in gj["features"]:
        pr, g = f["properties"], f["geometry"]
        if pr.get("sensitivity_only") and not sensitivity:
            continue
        if groups is not None and pr["group"] not in groups:
            continue
        if g["type"] == "Point":
            pts = np.array([[g["coordinates"][1], g["coordinates"][0]]])
        elif g["type"] == "Polygon":
            pts = _area_points(g["coordinates"][0], ref)
        else:
            raise ValueError(g["type"])
        out.append({"id": pr["id"], "group": pr["group"], "kind": pr["kind"], "name": pr["name"], "pts": pts,
                    "source": pr.get("source", ""), "confidence": pr.get("confidence", "")})
    return out


# ---------------- 확산 핵 ----------------
def kernel(lat, lon, pts, L: float, b: float, beta: float, rose) -> np.ndarray:
    """점들(pts)에서 나온 상대 기여의 평균: (L/(r+L))^b × w^β. lat·lon은 같은 모양의 배열."""
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    acc = np.zeros(lat.shape)
    for s_lat, s_lon in pts:
        _, _, r, th = plume.polar(lat, lon, s_lat, s_lon)
        acc += (L / (r + L)) ** b * plume.dir_weight(rose, th) ** beta
    return acc / len(pts)


def design(lat, lon, srcs: list[dict], p: dict, rose, ground_L: float, ground_b: float) -> tuple[np.ndarray, list]:
    """(점 수, 묶음 수) 핵 행렬과 묶음 이름. 같은 묶음의 시설은 핵을 더한다(세기 하나를 공유)."""
    groups = list(dict.fromkeys(s["group"] for s in srcs))
    lat, lon = np.ravel(lat), np.ravel(lon)
    K = np.zeros((lat.size, len(groups)))
    for s in srcs:
        if s["kind"] == "stack":
            L, b = p["R0_M"], -p["DECAY_B"]
        else:
            L, b = ground_L, ground_b
        K[:, groups.index(s["group"])] += kernel(lat, lon, s["pts"], L, b, p["WIND_BETA"], rose)
    return K, groups


# ---------------- 맞춤 ----------------
def fit(K: np.ndarray, z: np.ndarray, f: np.ndarray, bg_fixed: float | None = None) -> dict:
    """log C = γ·f + log(배경 + K·Q) 를 최소제곱으로. 배경·Q는 0 이상(로그로 풀어 양수 보장, 아래 한계 e^-12).
    bg_fixed를 주면 배경을 그 값(mg/kg)으로 고정하고 Q·γ만 맞춘다.
    반환: bg, Q(묶음별), gamma, resid_sd, n, k(맞춘 계수 수)"""
    G = K.shape[1]
    zc = np.exp(z)
    fixed = bg_fixed is not None

    def unpack(th):
        bg = bg_fixed if fixed else np.exp(th[0])
        return bg, np.exp(th[(0 if fixed else 1):(0 if fixed else 1) + G]), th[-1]

    def pred(th):
        bg, q, g = unpack(th)
        return g * f + np.log(bg + K @ q)

    bg0 = max(np.quantile(zc, 0.1) * 0.5, 1.0)
    q0 = [np.log(max(np.median(zc) / max(np.median(K[:, g]), 1e-9) / max(G, 1), 1e-6)) for g in range(G)]
    th0 = np.array(([] if fixed else [np.log(bg0)]) + q0 + [0.5])
    lo = np.array(([] if fixed else [-12.0]) + [-12.0] * G + [-5.0])
    hi = np.array(([] if fixed else [12.0]) + [30.0] * G + [5.0])
    r = least_squares(lambda th: pred(th) - z, np.clip(th0, lo + 1e-6, hi - 1e-6), bounds=(lo, hi))
    res = pred(r.x) - z
    bg, q, g = unpack(r.x)
    k = (1 if fixed else 2) + G
    # 식별 검사(수치 기준): 배출원 세기 Q가 최적화 하한(log −12)에 붙었거나, 실측 지점에서 배경 기여가 거의 전부면
    # 시설별 기여는 이 자료로 구분되지 않는다. 0.999는 수치 판정용 값이며 환경 기준이 아니다
    qi = r.x[(0 if fixed else 1):(0 if fixed else 1) + G]
    at_bound = qi <= lo[(0 if fixed else 1):(0 if fixed else 1) + G] + 1e-3
    bg_share = float(np.mean(bg / (bg + K @ q))) if len(z) else float("nan")
    identified = bool(r.success) and not at_bound.all() and bg_share < 0.999
    return {"bg": float(bg), "Q": q, "gamma": float(g), "bg_fixed": fixed,
            "resid_sd": float(np.sqrt(np.sum(res ** 2) / max(len(z) - k, 1))), "n": len(z), "k": k, "theta": r.x,
            "converged": bool(r.success), "Q_at_bound": at_bound, "bg_share_at_points": bg_share,
            "facility_identified": identified}


def predict(K: np.ndarray, f: np.ndarray, ft: dict) -> np.ndarray:
    return ft["gamma"] * f + np.log(ft["bg"] + K @ ft["Q"])


def contributions(K: np.ndarray, ft: dict) -> np.ndarray:
    """(점, 배경 + 묶음) 기여 비율. 숲 배수는 모두에 같이 곱해지므로 비율에 영향 없음."""
    parts = np.column_stack([np.full(len(K), ft["bg"]), K * ft["Q"]])
    return parts / parts.sum(axis=1, keepdims=True)


# ---------------- 교차검증 ----------------
def cv_groups(m) -> np.ndarray:
    """plume.grouped_cv와 같은 묶음: 논문 지점 하나, 또는 양경 2014 구역 하나."""
    return np.where(m["ou"].apply(lambda v: isinstance(v, str)), m["ou"], m["point_id"])


def grouped_cv(m, f_pt, srcs: list[dict], p: dict, rose, ground_L: float, ground_b: float) -> dict:
    """묶음 하나씩 빼고 맞춰 그 묶음을 예측. 반환: rmse_log, bias_log, errors, groups"""
    z = np.log(m["as_mgkg"].to_numpy())
    K, groups = design(m["lat"].to_numpy(), m["lon"].to_numpy(), srcs, p, rose, ground_L, ground_b)
    grp = cv_groups(m)
    err = np.empty(len(m))
    for g in np.unique(grp):
        te, tr = grp == g, grp != g
        ft = fit(K[tr], z[tr], f_pt[tr])
        err[te] = predict(K[te], f_pt[te], ft) - z[te]
    return {"rmse_log": float(np.sqrt(np.mean(err ** 2))), "bias_log": float(np.mean(err)), "errors": err,
            "groups": groups}


def select_ground_shape(m, f_pt, srcs, p, rose) -> dict:
    """낮은 배출원의 (L, b)를 후보 중 묶음 교차검증 오차가 가장 작은 것으로 고른다. 굴뚝만 있으면 고를 것이 없다."""
    if not any(s["kind"] == "ground" for s in srcs):
        cv = grouped_cv(m, f_pt, srcs, p, rose, GROUND_L_M[0], GROUND_B[0])
        return {"L": None, "b": None, "cv": cv, "table": []}
    table = []
    for L in GROUND_L_M:
        for b in GROUND_B:
            cv = grouped_cv(m, f_pt, srcs, p, rose, L, b)
            table.append({"L": L, "b": b, "rmse_log": cv["rmse_log"], "cv": cv})
    best = min(table, key=lambda t: t["rmse_log"])
    # 이 cv는 후보 15개 중 하나를 고른 바로 그 교차검증이라 '튜닝용' 점수다 (독립 성능 아님, 중첩 검증은 하지 않았다)
    return {"L": best["L"], "b": best["b"], "cv": best["cv"], "cv_kind": "tuning",
            "table": [{k: v for k, v in t.items() if k != "cv"} for t in table]}


# ---------------- 지도 ----------------
def sources_map(lats, lons, land, srcs: list[dict] | None = None, ground_L: float | None = None,
                ground_b: float | None = None) -> dict:
    """시설별 배출원 비소 추정 지도. (L, b)를 주지 않으면 교차검증으로 고른다.
    반환: mu, sd(log), conc(중앙값), fit, groups, share(격자별 배경·묶음 기여 비율), cv, shape"""
    p, m, rose = plume.load_params(), plume.load_measured(), plume.load_rose("janghang")
    srcs = srcs if srcs is not None else load_sources()
    f = plume.forest_fraction(lats, lons)
    f_pt = plume.point_forest(m, lats, lons, f)
    sel, cv = None, None
    if ground_L is None and PARAMS_FILE.exists():           # scripts/fit_sources.py가 고른 값
        sp = load_params()
        ground_L, ground_b = sp["GROUND_L_M"], sp["GROUND_B"]
    elif ground_L is None:
        sel = select_ground_shape(m, f_pt, srcs, p, rose)
        ground_L, ground_b, cv = sel["L"] or GROUND_L_M[0], sel["b"] or GROUND_B[0], sel["cv"]
    z = np.log(m["as_mgkg"].to_numpy())
    Kp, groups = design(m["lat"].to_numpy(), m["lon"].to_numpy(), srcs, p, rose, ground_L, ground_b)
    ft = fit(Kp, z, f_pt)
    LON, LAT = np.meshgrid(lons, lats)
    Kg, _ = design(LAT, LON, srcs, p, rose, ground_L, ground_b)
    mu = predict(Kg, f.ravel(), ft).reshape(LAT.shape)
    share = contributions(Kg, ft).reshape(LAT.shape + (len(groups) + 1,))
    sd = np.full(mu.shape, ft["resid_sd"])
    mu[~land], sd[~land] = np.nan, np.nan
    return {"mu": mu, "sd": sd, "conc": np.exp(mu), "fit": ft, "groups": groups, "share": share, "cv": cv,
            "shape": {"L": ground_L, "b": ground_b, "table": sel["table"] if sel else []}, "measured": m,
            "forest": f, "sources": srcs}
