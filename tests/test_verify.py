import json

import pandas as pd
import pytest

from lib.mcda import CRITERIA, alternatives_for_zone, topsis
from verify import gate, record as rec, registry as reg
from verify.store import LocalStore

CLAIMS = """claim_id,subject,value,unit,source_id,page,used_in,is_mock
STD-As-1,As 1지역,25,mg/kg,SEC,1,data/standards.csv?substance=As#region1_mgkg,false
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "data/standards.csv").write_text("substance,region1_mgkg,source,verified\nAs,25,x,no\n",
                                                 encoding="utf-8")
    (tmp_path / "claims.csv").write_text(CLAIMS, encoding="utf-8")
    monkeypatch.setattr(reg, "ROOT", tmp_path)
    monkeypatch.setattr(reg, "CLAIMS", tmp_path / "claims.csv")
    monkeypatch.setattr(reg, "VERDICTS", tmp_path / "verdicts.jsonl")
    store = LocalStore(tmp_path / "e.db")
    for sid, primary, text in [("SEC", False, "발표자료 표: 1지역 As 25 mg/kg"),
                               ("LAW", True, "별표3 1지역 비소(As) 25")]:
        store.add_source({"source_id": sid, "title": sid, "kind": "law", "is_primary": primary})
        store.add_chunks(sid, [{"page": 1, "chunk_index": 0, "content": text}])
    return store


def chunk_of(store, sid):
    return store.search("As", sid)[0]["chunk_id"]


def test_fake_quote_is_rejected(env):
    with pytest.raises(SystemExit, match="원문에 없다"):
        rec.record("STD-As-1", "NEEDS_PRIMARY", chunk_of(env, "SEC"), "As 30 mg/kg", "r", store=env)


def test_confirmed_needs_primary_source(env):
    with pytest.raises(SystemExit, match="2차 출처"):
        rec.record("STD-As-1", "CONFIRMED", chunk_of(env, "SEC"), "As 25 mg/kg", "r", store=env)
    rec.record("STD-As-1", "CONFIRMED", chunk_of(env, "LAW"), "비소(As) 25", "r", store=env)
    assert reg.latest("adversarial")["STD-As-1"]["verdict"] == "CONFIRMED"


def test_gate_fails_on_refuted_and_drift(env):
    assert gate.run(strict=False) == 0          # 미검증은 경고만
    assert gate.run(strict=True) == 1           # strict에서는 실패
    rec.record("STD-As-1", "REFUTED", chunk_of(env, "LAW"), "비소(As) 25", "r", store=env)
    assert gate.run(strict=False) == 1
    (reg.ROOT / "data/standards.csv").write_text("substance,region1_mgkg,source,verified\nAs,30,x,no\n",
                                                 encoding="utf-8")
    assert gate.run(strict=False) == 1


def test_gate_catches_unregistered_value(env):
    (reg.ROOT / "data/standards.csv").write_text(
        "substance,region1_mgkg,source,verified\nAs,25,x,no\nPb,200,x,no\n", encoding="utf-8")
    assert gate.run(strict=False) == 1


def test_rank_stability_sums_to_one():
    from lib.mcda import PRESETS, rank_stability
    alts = pd.read_csv("data/mock_alternatives.csv")
    zone = pd.read_csv("data/mock_zones.csv").set_index("zone_id").loc["Z4"]
    s = rank_stability(alternatives_for_zone(alts, zone), PRESETS["전문가 기본값"], n=50)
    assert abs(s.sum() - 1) < 1e-9 and set(s.index) == set(alts["alt_id"])


def test_forest_zone_excludes_solar_and_ranks():
    alts = pd.read_csv("data/mock_alternatives.csv")
    zone = pd.read_csv("data/mock_zones.csv").set_index("zone_id").loc["Z1"]
    df = alternatives_for_zone(alts, zone)
    assert "E" not in set(df["alt_id"])
    ranked = topsis(df, {c: 1 for c, _, _ in CRITERIA})
    assert ranked["rank"].min() == 1 and ranked["score"].between(0, 1).all()
