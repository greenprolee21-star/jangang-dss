"""출처 원문을 쪽 단위로 나눠 증거 저장소에 적재한다.

python -m verify.ingest <source_id>   # 하나
python -m verify.ingest --all         # local_path가 있는 출처 전부
"""
import argparse
import subprocess
import sys

from verify.registry import ROOT, sources
from verify.store import normalize, open_store

CHUNK, OVERLAP = 700, 150


def pages(path) -> list[str]:
    if path.suffix.lower() == ".pdf":
        out = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"],
                             capture_output=True, check=True).stdout.decode("utf-8", "replace")
        return out.split("\f")
    return [path.read_text(encoding="utf-8")]


def chunks(page_texts: list[str]) -> list[dict]:
    out = []
    for p, text in enumerate(page_texts, start=1):
        text = normalize(text)
        start = 0
        while start < len(text):
            out.append({"page": p, "chunk_index": len(out), "content": text[start:start + CHUNK]})
            start += CHUNK - OVERLAP
    return out


def ingest(source_id: str, store) -> int:
    s = dict(sources()[source_id])
    if not s["local_path"]:
        print(f"{source_id}: local_path가 비어 있어 건너뜀 (원문 확보 필요)")
        return 0
    path = ROOT / s["local_path"]
    if not path.exists():
        print(f"{source_id}: {s['local_path']} 파일 없음", file=sys.stderr)
        return 0
    s["is_primary"] = s["is_primary"].strip().lower() == "true"
    cs = chunks(pages(path))
    store.add_source(s)
    store.add_chunks(source_id, cs)
    print(f"{source_id}: {len(cs)}개 조각 적재 ({store.kind})")
    return len(cs)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("source_id", nargs="?")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    store = open_store()
    for sid in (list(sources()) if a.all else [a.source_id]):
        ingest(sid, store)
