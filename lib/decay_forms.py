"""거리 감소식 모양 비교 (지도 기본값은 바꾸지 않는다).

lib/plume.py의 지도는 거리에 따른 감소를 log(r + r0)의 기울기(오프셋 거듭제곱)로 둔다. 이 모양을 고른 근거를
숫자로 보이기 위해 다른 모양 몇 가지를 같은 방식으로 맞춰 비교한다.
    power_offset (현재):  b·log(r + r0)          r0는 후보 중 우도 최대 (scripts/fit_plume.py와 같은 후보)
    power        (순수):  b·log(r + 1 m)         r0를 1 m로 고정 (굴뚝 칸에서 log 0을 피하는 정도)
    exp          (지수):  c·r (km)  = −r / L     c는 회귀로 바로 맞춘다 (L = −1000/c m)
    power_exp    (곱):    b·log(r + r0) + c·r    r0는 후보 중 우도 최대 (1 m 포함)
바람 항 β·log(w)는 모두 같다 (wind=False면 뺀다).

비교 기준 (scripts/compare_decay_forms.py → data/v2/decay_form_compare.csv)
  1) 타코마: 중도절단 회귀(Tobit) 음의 로그우도, 계수 수, AIC·BIC, 500 m 블록 5겹 교차검증
  2) 장항: 모양(b·r0·c·β)을 그대로 옮기고 수준(+숲 계수)만 실측 110점에 맞춘 묶음 교차검증 (plume.grouped_cv와 같은 묶음)
  3) 2012 정화계획 오염분포도: 장항 격자 지도의 AUC (빨강 > 노랑, lib/plan2012.py)
  4) 굴뚝 500 m 안 외삽: 장항 실측이 없는 거리의 예측 중앙값
계수 수에는 후보 중에서 고른 r0도 하나로 센다 (후보가 하나뿐이면 세지 않는다). σ(잔차 표준편차)도 센다.
"""
import math

import numpy as np

from lib import plume

R0_GRID = (100.0, 200.0, 300.0, 500.0, 700.0, 1000.0, 1500.0)   # scripts/fit_plume.py의 R0_GRID와 같다
R0_PURE_M = 1.0                                                   # 순수 거듭제곱의 r0 (굴뚝 칸 log 0 방지)
KM = 1000.0                                                       # 지수 항은 km 단위로 맞춘다 (수치 안정)

# 모양마다: (화면 이름, 거듭제곱 항 여부, 지수 항 여부, r0 후보)
FORMS = {
    "power_offset": ("오프셋 거듭제곱 b·log(r+r0) (현재 지도)", True, False, R0_GRID),
    "power": ("순수 거듭제곱 b·log(r+1 m)", True, False, (R0_PURE_M,)),
    "exp": ("지수 −r/L", False, True, (None,)),
    "power_exp": ("거듭제곱 × 지수 b·log(r+r0) − r/L", True, True, (R0_PURE_M,) + R0_GRID),
}


# ---------------- 감소식 계산 ----------------
def power_decay(r, b: float, r0: float) -> np.ndarray:
    """거듭제곱 감소 b·log(r + r0) (log mg/kg, 절편 제외). b < 0이면 r이 커질수록 줄어든다."""
    return b * np.log(np.asarray(r, float) + r0)


def exp_decay(r, L_m: float) -> np.ndarray:
    """지수 감소 −r/L (log mg/kg, 절편 제외). L(m)만큼 멀어질 때마다 농도 × e⁻¹."""
    return -np.asarray(r, float) / L_m


def shape_value(r, s: dict) -> np.ndarray:
    """모양 s의 거리 항 (바람·절편 제외). s: form, b, r0, c(1/km). 없는 항은 0으로 본다."""
    _, has_pow, has_exp, _ = FORMS[s["form"]]
    v = np.zeros(np.shape(r))
    if has_pow:
        v = v + power_decay(r, s["b"], s["r0"])
    if has_exp:
        v = v + s["c"] * np.asarray(r, float) / KM
    return v


def trend(r, w, s: dict) -> np.ndarray:
    """절편을 뺀 추세 = 거리 항 + β·log(바람 상대 빈도). plume.trend의 모양 일반화판."""
    return shape_value(r, s) + s.get("beta", 0.0) * np.log(w)


def n_params(form: str, wind: bool = True) -> int:
    """Tobit 회귀 계수 수: 절편 + 거리 항 계수 + (고른 r0) + (β) + σ."""
    _, has_pow, has_exp, grid = FORMS[form]
    return 1 + int(has_pow) + int(has_exp) + int(len(grid) > 1) + int(wind) + 1


def info_criteria(nll: float, k: int, n: int) -> tuple[float, float]:
    """(AIC, BIC) = (2k + 2·음의 로그우도, k·ln n + 2·음의 로그우도)."""
    return 2 * k + 2 * nll, k * math.log(n) + 2 * nll


# ---------------- 타코마 적합 ----------------
def _design(r, logw, form: str, r0, wind: bool) -> np.ndarray:
    _, has_pow, has_exp, _ = FORMS[form]
    cols = [np.ones(len(r))]
    if has_pow:
        cols.append(np.log(r + r0))
    if has_exp:
        cols.append(r / KM)
    if wind:
        cols.append(logw)
    return np.column_stack(cols)


def _unpack(coef, form: str, r0, wind: bool) -> dict:
    _, has_pow, has_exp, _ = FORMS[form]
    i, s = 1, {"form": form, "intercept": float(coef[0]), "b": np.nan, "r0": np.nan, "c": np.nan, "beta": 0.0}
    if has_pow:
        s["b"], s["r0"], i = float(coef[i]), float(r0), i + 1
    if has_exp:
        s["c"], i = float(coef[i]), i + 1
    if wind:
        s["beta"] = float(coef[i])
    s["L_m"] = -KM / s["c"] if has_exp and s["c"] != 0 else np.nan
    return s


def fit_form(r, logw, z, cens, form: str, wind: bool = True) -> dict:
    """모양 하나를 Tobit으로 맞춘다 (r0 후보마다 맞춰 우도 최대를 고른다).
    반환: 모양 계수(form, intercept, b, r0, c, L_m, beta), sigma, nll, k, n, aic, bic, nll_by_r0"""
    r, logw = np.asarray(r, float), np.asarray(logw, float)
    fits = {r0: plume.fit_tobit(_design(r, logw, form, r0, wind), z, cens) for r0 in FORMS[form][3]}
    r0 = min(fits, key=lambda k: fits[k][2])
    coef, sigma, nll = fits[r0]
    k, n = n_params(form, wind), len(z)
    aic, bic = info_criteria(nll, k, n)
    return {**_unpack(coef, form, r0, wind), "wind": wind, "sigma": sigma, "nll": nll, "k": k, "n": n,
            "aic": aic, "bic": bic, "nll_by_r0": {q: f[2] for q, f in fits.items()}}


def predict_tacoma(s: dict, r, logw) -> np.ndarray:
    """타코마 절편까지 넣은 log 농도 예측."""
    return s["intercept"] + shape_value(r, s) + s["beta"] * np.asarray(logw, float)


def block_cv_tacoma(x, y, r, logw, z, cens, form: str, wind: bool = True,
                    block_m: float = 500.0, k: int = 5, seed: int = 0) -> dict:
    """공간 블록 교차검증: block_m 정사각형 블록을 k겹으로 나눠, 한 겹을 빼고(굴착 하한 포함) 맞춘 뒤
    뺀 겹을 예측한다. r0도 학습 겹 안에서 다시 고른다. 같은 seed면 모양 사이에 같은 겹을 쓴다.
    반환: rmse_log(측정 구획), bias_log, nll_per_obs(뺀 겹의 Tobit 음의 로그우도 / 구획 수, 굴착 포함)"""
    from scipy.stats import norm
    blk = np.floor(np.asarray(x) / block_m).astype(np.int64) * 100000 + np.floor(np.asarray(y) / block_m).astype(np.int64)
    ub = np.unique(blk)
    fold_of = dict(zip(ub, np.random.default_rng(seed).permutation(len(ub)) % k))
    fold = np.array([fold_of[b] for b in blk])
    err, nll = np.full(len(z), np.nan), 0.0
    for f in range(k):
        te = fold == f
        s = fit_form(r[~te], logw[~te], z[~te], cens[~te], form, wind)
        mu = predict_tacoma(s, r[te], logw[te])
        zt, ct = z[te], cens[te]
        nll -= norm.logpdf(zt[~ct], mu[~ct], s["sigma"]).sum() + norm.logsf(zt[ct], mu[ct], s["sigma"]).sum()
        e = mu - zt
        e[ct] = np.nan
        err[te] = e
    e = err[~np.isnan(err)]
    return {"rmse_log": float(np.sqrt(np.mean(e ** 2))), "bias_log": float(np.mean(e)), "nll_per_obs": float(nll / len(z)),
            "k": k, "block_m": block_m}


# ---------------- 장항 적용 ----------------
def cv_groups(m) -> np.ndarray:
    """plume.grouped_cv와 같은 묶음: 양경 2014 구역이면 구역, 아니면 논문 지점 하나."""
    return np.where(m["ou"].apply(lambda v: isinstance(v, str)), m["ou"], m["point_id"])


def fit_level(T: np.ndarray, z: np.ndarray, f_pt: np.ndarray, forest: bool) -> dict:
    """최소제곱: log C − 추세 = 수준 (+ γ·숲비율). plume.fit_janghang와 같은 식에 추세 T만 바꿔 넣는다."""
    X = np.column_stack([np.ones(len(z))] + ([f_pt] if forest else []))
    c, *_ = np.linalg.lstsq(X, z - T, rcond=None)
    res = z - T - X @ c
    return {"level": float(c[0]), "gamma": float(c[1]) if forest else 0.0,
            "resid_sd": float(np.sqrt(np.sum(res ** 2) / (len(z) - X.shape[1]))), "n": len(z)}


def grouped_cv_trend(T: np.ndarray, z: np.ndarray, f_pt: np.ndarray, grp: np.ndarray, is_ou: np.ndarray,
                     forest: bool) -> dict:
    """묶음을 하나씩 빼고 수준(+숲 계수)을 맞춰 뺀 묶음을 예측한다. 추세 T(모양)는 고정.
    plume.grouped_cv의 trend(숲 미반영)·forest(+숲)와 같은 계산 (잔차 크리깅은 하지 않는다).
    반환: rmse_log, bias_log(양수 = 모형이 높음), rmse_points, rmse_ou"""
    X = np.column_stack([np.ones(len(z))] + ([f_pt] if forest else []))
    err = np.empty(len(z))
    for g in np.unique(grp):
        te, tr = grp == g, grp != g
        c, *_ = np.linalg.lstsq(X[tr], z[tr] - T[tr], rcond=None)
        err[te] = (T + X @ c)[te] - z[te]
    return {"rmse_log": float(np.sqrt(np.mean(err ** 2))), "bias_log": float(np.mean(err)),
            "rmse_points": float(np.sqrt(np.mean(err[~is_ou] ** 2))), "rmse_ou": float(np.sqrt(np.mean(err[is_ou] ** 2)))}


def median_at(s: dict, level: float, dists_m) -> np.ndarray:
    """바람 평균 방향(w = 1), 숲 0%에서 거리별 예측 중앙값 (mg/kg) = exp(수준 + 거리 항)."""
    return np.exp(level + shape_value(np.asarray(dists_m, float), s))


def current_shape(p: dict) -> dict:
    """plume_params.csv의 현재 모양을 이 모듈의 모양 dict로 (plume.trend와 같은 값을 낸다)."""
    return {"form": "power_offset", "b": p["DECAY_B"], "r0": p["R0_M"], "c": np.nan, "beta": p["WIND_BETA"]}
