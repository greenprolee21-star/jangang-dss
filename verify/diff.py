"""이중 추출 대조. python -m verify.diff a.csv b.csv [--sample 0.1]

두 회분의 셀 불일치를 모두 출력하고, 일치한 행 중 일부를 사람 검수용으로 뽑는다.
"""
import argparse
import csv
import random


def load(p):
    with open(p, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--sample", type=float, default=0.1)
    x = ap.parse_args()
    A, B = load(x.a), load(x.b)
    if len(A) != len(B):
        print(f"행 수가 다름: {len(A)} vs {len(B)}")
    same = []
    for i, (ra, rb) in enumerate(zip(A, B), start=2):
        diffs = [k for k in ra if ra.get(k) != rb.get(k)]
        for k in diffs:
            print(f"불일치 행 {i} [{k}]: '{ra.get(k)}' vs '{rb.get(k)}'")
        if not diffs:
            same.append(i)
    n = max(1, round(len(same) * x.sample)) if same else 0
    print(f"\n사람 검수 표본 {n}행: {sorted(random.sample(same, n))}")
