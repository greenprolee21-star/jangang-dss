"""저장소 CSV를 Supabase로 올린다 (관리자 로컬에서만 실행, service 키 필요).

python scripts/sync_supabase.py          # 올리기
python scripts/sync_supabase.py --dry    # 무엇을 올릴지만 출력

검증 판정은 올리지 않는다. Supabase에 출처를 다시 적재(verify.ingest)한 뒤 그쪽에서 검증을 새로 돌린다.
"""
import argparse
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib.db import CRITERIA_COLS  # noqa: E402
from verify import registry as reg  # noqa: E402
from verify.store import _secret  # noqa: E402


def rows():
    zones = reg.read_csv(ROOT / "data/mock_zones.csv")
    zone_cols = ["zone_id", "name", "lat", "lon", "half_m", "land_cover", "current_mgmt",
                 "residual_risk", "uncertainty", "n_samples", "area_ha"]
    alts = reg.read_csv(ROOT / "data/mock_alternatives.csv")
    std = reg.read_csv(ROOT / "data/standards.csv")
    claims = {c["used_in"]: c for c in reg.claims()}
    yield "sources", [{"source_id": s["source_id"], "title": s["title"], "kind": s["kind"],
                       "publisher": s["publisher"] or None, "published_on": s["published_on"] or None,
                       "is_primary": s["is_primary"] == "true", "url": s["url"] or None}
                      for s in reg.sources().values()]
    yield "zones", [{**{k: z[k] for k in zone_cols}, "is_mock": True} for z in zones]
    yield "alternatives", [{"alt_id": a["alt_id"], "name": a["name"], "owner": a["owner"],
                            "risk_reduction": a["risk_reduction"], "allowed_land_cover": a["allowed_land_cover"]}
                           for a in alts]
    yield "alternative_scores", [{"alt_id": a["alt_id"], "criterion": c, "value": a[c], "is_mock": True}
                                 for a in alts for c in CRITERIA_COLS]
    yield "standards", [{"substance": s["substance"], "region": "1지역", "value_mgkg": s["region1_mgkg"],
                         "source_id": claims.get(f"data/standards.csv?substance={s['substance']}#region1_mgkg",
                                                 {}).get("source_id") or None,
                         "page": claims.get(f"data/standards.csv?substance={s['substance']}#region1_mgkg",
                                            {}).get("page") or None}
                        for s in std]
    yield "claims", [{"claim_id": c["claim_id"], "subject": c["subject"], "value": c["value"],
                      "unit": c["unit"] or None, "source_id": c["source_id"] or None,
                      "page": c["page"] or None, "used_in": c["used_in"], "is_mock": c["is_mock"]}
                     for c in reg.claims()]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    dry = ap.parse_args().dry
    url, key = _secret("SUPABASE_URL"), _secret("SUPABASE_SERVICE_KEY")
    if not dry and not (url and key):
        sys.exit("SUPABASE_URL, SUPABASE_SERVICE_KEY가 필요하다 (.streamlit/secrets.toml 또는 환경변수)")
    for table, body in rows():
        print(f"{table}: {len(body)}행")
        if dry:
            continue
        r = requests.post(f"{url.rstrip('/')}/rest/v1/{table}", json=body, timeout=60,
                          headers={"apikey": key, "Authorization": f"Bearer {key}",
                                   "Content-Type": "application/json",
                                   "Prefer": "resolution=merge-duplicates,return=minimal"})
        if r.status_code >= 300:
            sys.exit(f"{table} 실패: {r.status_code} {r.text}")
    print("완료" if not dry else "(dry run)")
