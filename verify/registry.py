"""레지스트리 파일(sources.csv, claims.csv, verdicts.jsonl)과 데이터 파일 값 조회."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "verify" / "sources.csv"
CLAIMS = ROOT / "verify" / "claims.csv"
VERDICTS = ROOT / "verify" / "verdicts.jsonl"

# 파일 전체가 목업인 데이터 파일. 화면 표시('목업')로 관리하고 수치별 등록은 하지 않는다.
MOCK_FILES = {"data/mock_zones.csv", "data/mock_alternatives.csv", "data/mock_scenarios.csv",
              "data/mock_landuse.csv", "data/mock_boreholes.csv",
              "data/mock_samples.csv"}
# 수치마다 claims 등록이 필요한 데이터 파일과 열
REGISTERED = {"data/standards.csv": {"key": "substance", "columns": ["region1_mgkg"]},
              "data/model_params.csv": {"key": "param_id", "columns": ["value"]}}


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def sources() -> dict:
    return {r["source_id"]: r for r in read_csv(SOURCES)}


def claims() -> list[dict]:
    rows = read_csv(CLAIMS)
    for r in rows:
        r["is_mock"] = r["is_mock"].strip().lower() == "true"
        r["value"] = float(r["value"]) if r["value"] else None
    return rows


def verdicts() -> list[dict]:
    if not VERDICTS.exists():
        return []
    return [json.loads(line) for line in VERDICTS.read_text(encoding="utf-8").splitlines() if line.strip()]


def append_verdict(v: dict):
    with open(VERDICTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(v, ensure_ascii=False) + "\n")


def latest(stage: str) -> dict:
    out = {}
    for v in verdicts():
        if v["stage"] == stage:
            out[v["claim_id"]] = v
    return out


def data_value(used_in: str) -> float | None:
    """'data/standards.csv?substance=As#region1_mgkg' 형식의 위치에서 값을 읽는다."""
    path, _, rest = used_in.partition("?")
    filt, _, col = rest.partition("#")
    key, _, val = filt.partition("=")
    for row in read_csv(ROOT / path):
        if row.get(key) == val:
            return float(row[col])
    return None
