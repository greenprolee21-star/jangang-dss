"""결정적 검증: 인용 출처에 수치가 실제로 있는지, 데이터 파일과 레지스트리가 일치하는지 본다.

python -m verify.check            # 전체 요약
python -m verify.check --pending  # 적대적 검증이 필요한 수치와 증거 후보
"""
import argparse
import re
from datetime import datetime, timezone

from verify import registry as reg
from verify.store import open_store, terms

WINDOW = 160  # 핵심어와 수치 사이 허용 거리(글자)


def number_patterns(v: float) -> list[str]:
    s = [f"{v:g}"]
    if v == int(v) and abs(v) >= 1000:
        s.append(f"{int(v):,}")
    return [rf"(?<![\d.,]){re.escape(x)}(?![\d])" for x in s]


def supported(claim: dict, hit: dict) -> bool:
    text = hit["content"]
    ts = terms(claim["subject"])
    if not all(t in text for t in ts):
        return False
    anchors = [m.start() for t in ts for m in re.finditer(re.escape(t), text)]
    for pat in number_patterns(claim["value"]):
        for m in re.finditer(pat, text):
            if any(abs(m.start() - a) <= WINDOW for a in anchors):
                return True
    return False


def run(pending: bool):
    store = open_store()
    det = reg.latest("deterministic")
    adv = reg.latest("adversarial")
    rows = []
    for c in reg.claims():
        if c["is_mock"]:
            rows.append((c["claim_id"], "MOCK", "-", c["subject"]))
            continue
        hits = store.search(c["subject"], c["source_id"] or None, k=50)
        if c["page"]:
            hits = [h for h in hits if str(h["page"]) == c["page"]]
        ok = [h for h in hits if supported(c, h)]
        verdict = "SUPPORTED" if ok else "NOT_FOUND"
        drift = reg.data_value(c["used_in"])
        if drift is None or drift != c["value"]:
            verdict = "NOT_FOUND"
            print(f"! {c['claim_id']}: 데이터 파일 값({drift})과 레지스트리 값({c['value']})이 다름")
        prev = det.get(c["claim_id"], {})
        if prev.get("verdict") != verdict or prev.get("value") != c["value"]:
            reg.append_verdict({"claim_id": c["claim_id"], "stage": "deterministic", "verdict": verdict,
                                "value": c["value"], "chunk_id": ok[0]["chunk_id"] if ok else None,
                                "source_id": c["source_id"], "page": c["page"], "verifier": "verify.check",
                                "store": store.kind, "ts": datetime.now(timezone.utc).isoformat()})
        a = adv.get(c["claim_id"])
        a_v = a["verdict"] if a and a.get("value") == c["value"] else "PENDING"
        rows.append((c["claim_id"], verdict, a_v, f"{c['subject']} = {c['value']:g} {c['unit']}"))
        if pending and a_v == "PENDING":
            print(f"\n## {c['claim_id']}: {c['subject']} = {c['value']:g} {c['unit']} "
                  f"(인용: {c['source_id']} p.{c['page']}, 결정적: {verdict})")
            for h in (ok or hits)[:3]:
                print(f"  후보 chunk {h['chunk_id']} ({h['source_id']} p.{h['page']})")
            others = [h for h in store.search(c["subject"], k=50) if h["source_id"] != c["source_id"]]
            print(f"  다른 출처에서 핵심어가 나온 조각: {len(others)}개")
    if not pending:
        print(f"{'claim':<14} {'결정적':<10} {'적대적':<14} 내용")
        for r in rows:
            print(f"{r[0]:<14} {r[1]:<10} {r[2]:<14} {r[3]}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pending", action="store_true")
    run(ap.parse_args().pending)
