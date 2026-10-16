"""TOPSIS 순위 계산. 수치는 입력 표에서만 나오며 LLM이 만들지 않는다."""
import numpy as np
import pandas as pd

# 평가축: (표 컬럼, 화면 이름, 방향) — cost는 낮을수록, benefit은 높을수록 좋음
CRITERIA = [
    ("residual_risk", "잔류 위해도", "cost"),
    ("cost_100m_krw_per_ha", "사업비(억원/ha)", "cost"),
    ("duration_yr", "관리 기간(년)", "cost"),
    ("carbon_tco2e_per_ha", "탄소수지(tCO2e/ha)", "benefit"),
    ("ecology_1to5", "생태 복원성", "benefit"),
    ("resource_1to5", "자원화 가치", "benefit"),
    ("acceptance_1to5", "주민 수용성", "benefit"),
]


# 이해관계자 관점 가중치 예시 (팀이 정한 가정값, 실제 설문 결과 아님)
PRESETS = {
    "전문가 기본값": {"residual_risk": 25, "cost_100m_krw_per_ha": 15, "duration_yr": 10, "carbon_tco2e_per_ha": 15,
                "ecology_1to5": 15, "resource_1to5": 10, "acceptance_1to5": 10},
    "주민 관점(예시)": {"residual_risk": 40, "cost_100m_krw_per_ha": 5, "duration_yr": 15, "carbon_tco2e_per_ha": 5,
                  "ecology_1to5": 15, "resource_1to5": 0, "acceptance_1to5": 20},
    "재정 관점(예시)": {"residual_risk": 20, "cost_100m_krw_per_ha": 35, "duration_yr": 15, "carbon_tco2e_per_ha": 10,
                  "ecology_1to5": 5, "resource_1to5": 10, "acceptance_1to5": 5},
    "탄소중립 관점(예시)": {"residual_risk": 20, "cost_100m_krw_per_ha": 10, "duration_yr": 5, "carbon_tco2e_per_ha": 35,
                    "ecology_1to5": 20, "resource_1to5": 10, "acceptance_1to5": 0},
}


def rank_stability(df: pd.DataFrame, weights: dict, n: int = 500, spread: float = 0.2, seed: int = 0) -> pd.Series:
    """가중치를 각각 ±spread 범위에서 무작위로 흔들어 n번 순위를 다시 매기고, 대안별 1순위 비율을 낸다."""
    rng = np.random.default_rng(seed)
    wins = {a: 0 for a in df["alt_id"]}
    for _ in range(n):
        w = {k: v * rng.uniform(1 - spread, 1 + spread) for k, v in weights.items()}
        wins[topsis(df, w).iloc[0]["alt_id"]] += 1
    return pd.Series(wins, name="1순위 비율").div(n).sort_values(ascending=False)


def alternatives_for_zone(alts: pd.DataFrame, zone: pd.Series) -> pd.DataFrame:
    """구역 조건을 반영한 대안 표: 잔류 위해도 계산, 토지피복상 불가한 대안 제외."""
    df = alts.copy()
    df["residual_risk"] = zone["residual_risk"] * (1 - df["risk_reduction"])
    if zone["land_cover"] == "forest":
        df = df[df["allowed_land_cover"] != "non_forest"]
    return df.reset_index(drop=True)


def topsis(df: pd.DataFrame, weights: dict) -> pd.DataFrame:
    cols = [c for c, _, _ in CRITERIA]
    m = df[cols].to_numpy(dtype=float)
    norm = np.sqrt((m ** 2).sum(axis=0))
    norm[norm == 0] = 1
    w = np.array([weights[c] for c in cols], dtype=float)
    w = w / w.sum() if w.sum() > 0 else np.full(len(cols), 1 / len(cols))
    v = m / norm * w
    benefit = np.array([d == "benefit" for _, _, d in CRITERIA])
    best = np.where(benefit, v.max(axis=0), v.min(axis=0))
    worst = np.where(benefit, v.min(axis=0), v.max(axis=0))
    d_best = np.sqrt(((v - best) ** 2).sum(axis=1))
    d_worst = np.sqrt(((v - worst) ** 2).sum(axis=1))
    denom = d_best + d_worst
    score = np.divide(d_worst, denom, out=np.zeros_like(denom), where=denom > 0)
    out = df.copy()
    out["score"] = score.round(3)
    out["rank"] = out["score"].rank(ascending=False, method="min").astype(int)
    return out.sort_values("rank")
