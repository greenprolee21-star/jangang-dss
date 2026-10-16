"""증거 저장소. Supabase 키가 있으면 Supabase, 없으면 로컬 SQLite를 쓴다.

두 저장소는 같은 인터페이스를 가진다: add_source, add_chunks, search, chunk, add_verification.
"""
import os
import re
import sqlite3
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
LOCAL_DB = ROOT / "verify" / ".local" / "evidence.db"


def normalize(text: str) -> str:
    """공백을 한 칸으로 접는다. 적재와 인용 대조가 같은 규칙을 쓴다."""
    return re.sub(r"\s+", " ", text).strip()


def terms(q: str) -> list[str]:
    return [t for t in re.split(r"\s+", q.strip()) if t]


def _secret(name: str) -> str | None:
    if os.environ.get(name):
        return os.environ[name]
    for p in (ROOT / ".streamlit" / "secrets.toml", Path.home() / ".streamlit" / "secrets.toml"):
        if p.exists():
            m = re.search(rf'^{name}\s*=\s*"([^"]*)"', p.read_text(encoding="utf-8"), re.M)
            if m and m.group(1):
                return m.group(1)
    return None


class LocalStore:
    kind = "local"

    def __init__(self, path: Path = LOCAL_DB):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            create table if not exists sources (source_id text primary key, title text, kind text,
                is_primary integer, url text);
            create table if not exists chunks (id integer primary key autoincrement, source_id text,
                page integer, chunk_index integer, content text, unique (source_id, chunk_index));
        """)

    def add_source(self, s: dict):
        self.db.execute("insert or replace into sources values (?,?,?,?,?)",
                        (s["source_id"], s["title"], s["kind"], int(s["is_primary"]), s.get("url")))
        self.db.execute("delete from chunks where source_id = ?", (s["source_id"],))
        self.db.commit()

    def add_chunks(self, source_id: str, chunks: list[dict]):
        self.db.executemany(
            "insert into chunks (source_id, page, chunk_index, content) values (?,?,?,?)",
            [(source_id, c["page"], c["chunk_index"], c["content"]) for c in chunks])
        self.db.commit()

    def search(self, q: str, src: str | None = None, k: int = 8) -> list[dict]:
        ts = terms(q)
        if not ts:
            return []
        where = " or ".join("content like ?" for _ in ts)
        args = [f"%{t}%" for t in ts]
        sql = f"select c.id, c.source_id, c.page, c.content, s.is_primary from chunks c " \
              f"join sources s using (source_id) where ({where})"
        if src:
            sql += " and c.source_id = ?"
            args.append(src)
        rows = self.db.execute(sql, args).fetchall()
        hits = [{"chunk_id": r[0], "source_id": r[1], "page": r[2], "content": r[3],
                 "is_primary": bool(r[4]), "score": sum(t in r[3] for t in ts) / len(ts)} for r in rows]
        return sorted(hits, key=lambda h: -h["score"])[:k]

    def chunk(self, chunk_id: int) -> dict | None:
        r = self.db.execute("select id, source_id, page, content from chunks where id = ?",
                            (chunk_id,)).fetchone()
        return r and {"chunk_id": r[0], "source_id": r[1], "page": r[2], "content": r[3]}

    def sources(self) -> dict:
        return {r[0]: {"title": r[1], "is_primary": bool(r[2])}
                for r in self.db.execute("select source_id, title, is_primary from sources")}

    def add_verification(self, v: dict):
        pass  # 로컬 모드는 verdicts.jsonl만 기록한다


class SupabaseStore:
    kind = "supabase"

    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/") + "/rest/v1"
        self.h = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def _post(self, path, body, prefer="return=minimal"):
        r = requests.post(f"{self.url}/{path}", json=body, headers={**self.h, "Prefer": prefer}, timeout=60)
        r.raise_for_status()
        return r.json() if r.text else None

    def add_source(self, s: dict):
        body = {k: s.get(k) or None for k in ("source_id", "title", "kind", "publisher", "published_on", "url")}
        body["is_primary"] = bool(s["is_primary"])
        self._post("sources?on_conflict=source_id", body, "resolution=merge-duplicates,return=minimal")
        requests.delete(f"{self.url}/source_chunks", params={"source_id": f"eq.{s['source_id']}"},
                        headers=self.h, timeout=60).raise_for_status()

    def add_chunks(self, source_id: str, chunks: list[dict]):
        for i in range(0, len(chunks), 200):
            self._post("source_chunks", [{"source_id": source_id, **c} for c in chunks[i:i + 200]])

    def search(self, q: str, src: str | None = None, k: int = 8) -> list[dict]:
        hits = self._post("rpc/search_evidence", {"q": q, "src": src, "k": k}, "return=representation")
        prim = self.sources()
        for h in hits:
            h["is_primary"] = prim.get(h["source_id"], {}).get("is_primary", False)
        return hits

    def chunk(self, chunk_id: int) -> dict | None:
        r = requests.get(f"{self.url}/source_chunks", params={"id": f"eq.{chunk_id}",
                         "select": "id,source_id,page,content"}, headers=self.h, timeout=60)
        r.raise_for_status()
        rows = r.json()
        return rows and {"chunk_id": rows[0]["id"], **{k: rows[0][k] for k in ("source_id", "page", "content")}}

    def sources(self) -> dict:
        r = requests.get(f"{self.url}/sources", params={"select": "source_id,title,is_primary"},
                         headers=self.h, timeout=60)
        r.raise_for_status()
        return {s["source_id"]: s for s in r.json()}

    def add_verification(self, v: dict):
        self._post("verifications", {k: v.get(k) for k in
                                     ("claim_id", "stage", "verdict", "chunk_id", "quote", "reason", "verifier")})


def open_store():
    """팀원 쓰기에는 로그인 토큰 대신 관리자 로컬의 service 키를 쓴다. 키는 커밋하지 않는다."""
    url, key = _secret("SUPABASE_URL"), _secret("SUPABASE_SERVICE_KEY")
    return SupabaseStore(url, key) if url and key else LocalStore()
