"""CI 검증 게이트. 저장소 안의 파일만 본다(증거 저장소 접속 불필요).

실패: 데이터-레지스트리 불일치, 등록 안 된 수치, REFUTED, 인용 없는 판정
경고(--strict면 실패): 적대적 검증 미완료, NEEDS_PRIMARY, UNVERIFIABLE
"""
import argparse
import sys

from verify import registry as reg


def run(strict: bool) -> int:
    fails, warns = [], []
    claims = reg.claims()
    registered = {c["used_in"] for c in claims}
    for c in claims:
        if c["is_mock"]:
            continue
        v = reg.data_value(c["used_in"])
        if v is None or v != c["value"]:
            fails.append(f"{c['claim_id']}: 데이터 값 {v} ≠ 레지스트리 값 {c['value']}")
    for path, spec in reg.REGISTERED.items():
        if not (reg.ROOT / path).exists():
            continue
        for row in reg.read_csv(reg.ROOT / path):
            for col in spec["columns"]:
                cell = (row.get(col) or "").strip()
                if not cell or cell == "0":
                    continue      # 빈 칸과 0(해당 없음)은 등록 대상 수치가 아니다
                loc = f"{path}?{spec['key']}={row[spec['key']]}#{col}"
                if loc not in registered:
                    fails.append(f"등록 안 된 수치: {loc}")
    adv = reg.latest("adversarial")
    for c in claims:
        if c["is_mock"]:
            continue
        a = adv.get(c["claim_id"])
        if not a or a.get("value") != c["value"]:
            warns.append(f"{c['claim_id']}: 적대적 검증 미완료")
            continue
        if a["verdict"] == "REFUTED":
            fails.append(f"{c['claim_id']}: REFUTED — {a['reason']}")
        elif a["verdict"] in ("NEEDS_PRIMARY", "UNVERIFIABLE"):
            warns.append(f"{c['claim_id']}: {a['verdict']} — {a['reason']}")
        if a["verdict"] in ("CONFIRMED", "NEEDS_PRIMARY", "REFUTED") and not a.get("quote"):
            fails.append(f"{c['claim_id']}: 인용 없는 판정")
    for w in warns:
        print("경고:", w)
    for f in fails:
        print("실패:", f)
    bad = fails + (warns if strict else [])
    print(f"검증 게이트: 실패 {len(fails)}건, 경고 {len(warns)}건 -> {'FAIL' if bad else 'PASS'}")
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    sys.exit(run(ap.parse_args().strict))
