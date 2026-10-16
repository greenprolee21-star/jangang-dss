"""대시보드 데이터 읽기. Supabase(anon 키, 읽기 전용)가 설정돼 있으면 거기서, 아니면 저장소 CSV에서 읽는다.

두 경로 모두 같은 모양의 표를 돌려준다: zones, alternatives(넓은 형식), standards(+검증 판정).
"""
from pathlib import Path

import pandas as pd
import requests

from lib.connectors import secret
from verify import registry as reg

DATA = Path(__file__).resolve().parent.parent / "data"
CRITERIA_COLS = ["cost_100m_krw_per_ha", "duration_yr", "carbon_tco2e_per_ha",
                 "ecology_1to5", "resource_1to5", "acceptance_1to5"]


def _get(url, key, table, params=None):
    r = requests.get(f"{url.rstrip('/')}/rest/v1/{table}", params={"select": "*", **(params or {})},
                     headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=30)
    r.raise_for_status()
    return pd.DataFrame(r.json())


def _from_supabase(url, key):
    zones = _get(url, key, "zones").drop(columns=["geom"], errors="ignore")
    alts = _get(url, key, "alternatives")
    scores = _get(url, key, "alternative_scores").pivot(index="alt_id", columns="criterion", values="value")
    alts = alts.merge(scores.reset_index(), on="alt_id")
    std = _get(url, key, "standards", {"region": "eq.1지역"})
    status = _get(url, key, "claim_status")
    verdict = dict(zip(status["used_in"], status["verdict"].fillna("미검증"))) if len(status) else {}
    std["source"] = std["source_id"].fillna("출처 미등록")
    std["verdict"] = [verdict.get(f"data/standards.csv?substance={s}#region1_mgkg", "미검증") for s in std["substance"]]
    return zones, alts, std.rename(columns={"value_mgkg": "region1_mgkg"})


def _from_csv():
    zones = pd.read_csv(DATA / "mock_zones.csv")
    alts = pd.read_csv(DATA / "mock_alternatives.csv")
    std = pd.read_csv(DATA / "standards.csv").drop(columns=["verified"], errors="ignore")
    adv = reg.latest("adversarial")
    by_loc = {c["used_in"]: c for c in reg.claims()}
    verdicts = []
    for s in std["substance"]:
        c = by_loc.get(f"data/standards.csv?substance={s}#region1_mgkg")
        a = c and adv.get(c["claim_id"])
        verdicts.append(a["verdict"] if a and a.get("value") == c["value"] else "미검증")
    std["verdict"] = verdicts
    return zones, alts, std


def load_plans():
    """토지이용 시나리오와 용도별 계수. 아직 Supabase 표가 없어 저장소 CSV에서만 읽는다."""
    return pd.read_csv(DATA / "mock_scenarios.csv"), pd.read_csv(DATA / "mock_landuse.csv")


def claim_board() -> pd.DataFrame:
    """수치 레지스트리와 최신 판정. 화면의 '검증' 탭이 쓴다."""
    adv, det = reg.latest("adversarial"), reg.latest("deterministic")
    rows = []
    for c in reg.claims():
        a, d = adv.get(c["claim_id"]), det.get(c["claim_id"])
        rows.append({"claim": c["claim_id"], "내용": c["subject"],
                     "값": "" if c["value"] is None else f"{c['value']:g} {c['unit']}",
                     "출처": c["source_id"] or "-", "결정적": "MOCK" if c["is_mock"] else (d or {}).get("verdict", "미실행"),
                     "적대적": "MOCK" if c["is_mock"] else (a["verdict"] if a and a.get("value") == c["value"] else "미검증"),
                     "이유": (a or {}).get("reason", "") if not c["is_mock"] else "화면에 '목업' 표시"})
    return pd.DataFrame(rows)


def load_tables():
    url, key = secret("SUPABASE_URL"), secret("SUPABASE_ANON_KEY")
    if url and key:
        try:
            return (*_from_supabase(url, key), "Supabase")
        except Exception as e:  # 접속 실패 시 화면이 죽지 않게 CSV로 내려간다
            return (*_from_csv(), f"CSV (Supabase 접속 실패: {type(e).__name__})")
    return (*_from_csv(), "CSV")
