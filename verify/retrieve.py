"""증거 조각 검색. python -m verify.retrieve "1지역 비소" [--source S] [-k 5]"""
import argparse

from verify.store import open_store

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--source")
    ap.add_argument("-k", type=int, default=5)
    a = ap.parse_args()
    for h in open_store().search(a.query, a.source, a.k):
        tag = "1차" if h["is_primary"] else "2차"
        print(f"--- chunk {h['chunk_id']} | {h['source_id']} p.{h['page']} | {tag} | score {h['score']:.2f}")
        print(h["content"])
