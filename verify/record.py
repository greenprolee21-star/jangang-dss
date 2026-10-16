"""적대적 검증 판정 기록. 인용문이 증거 원문에 글자 그대로 있어야 기록된다.

python -m verify.record <claim_id> <VERDICT> --chunk <id> --quote "<원문>" --reason "<이유>"
"""
import argparse
import sys
from datetime import datetime, timezone

from verify import registry as reg
from verify.store import normalize, open_store

VERDICTS = {"CONFIRMED", "NEEDS_PRIMARY", "REFUTED", "UNVERIFIABLE"}
NEED_QUOTE = {"CONFIRMED", "NEEDS_PRIMARY", "REFUTED"}


def record(claim_id, verdict, chunk_id, quote, reason, verifier="adversarial-verifier", store=None):
    claims = {c["claim_id"]: c for c in reg.claims()}
    if claim_id not in claims:
        sys.exit(f"거부: {claim_id}는 claims.csv에 없다")
    if verdict not in VERDICTS:
        sys.exit(f"거부: 판정은 {sorted(VERDICTS)} 중 하나")
    store = store or open_store()
    ch = None
    if verdict in NEED_QUOTE:
        if chunk_id is None or not quote:
            sys.exit(f"거부: {verdict}에는 --chunk와 --quote가 필요하다")
        ch = store.chunk(chunk_id)
        if not ch:
            sys.exit(f"거부: chunk {chunk_id} 없음")
        if normalize(quote) not in ch["content"]:
            sys.exit("거부: 인용문이 증거 원문에 없다 (원문을 그대로 복사할 것)")
        if verdict == "CONFIRMED" and not store.sources().get(ch["source_id"], {}).get("is_primary"):
            sys.exit("거부: 2차 출처로는 CONFIRMED를 줄 수 없다. NEEDS_PRIMARY를 쓸 것")
    v = {"claim_id": claim_id, "stage": "adversarial", "verdict": verdict, "value": claims[claim_id]["value"],
         "chunk_id": chunk_id, "source_id": ch and ch["source_id"], "page": ch and ch["page"],
         "quote": quote and normalize(quote), "reason": reason, "verifier": verifier, "store": store.kind,
         "ts": datetime.now(timezone.utc).isoformat()}
    store.add_verification(v)
    reg.append_verdict(v)
    print(f"기록: {claim_id} {verdict}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("claim_id")
    ap.add_argument("verdict")
    ap.add_argument("--chunk", type=int)
    ap.add_argument("--quote")
    ap.add_argument("--reason", required=True)
    ap.add_argument("--verifier", default="adversarial-verifier")
    a = ap.parse_args()
    record(a.claim_id, a.verdict, a.chunk, a.quote, a.reason, a.verifier)
