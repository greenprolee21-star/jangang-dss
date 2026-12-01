"""노출량 계산 테스트: 지침 식과 단위 환산이 맞는지 본다 (건강 판정이 아니라 노출 수준 계산)."""
import numpy as np

from lib import health as hl


def test_exposure_falls_as_soil_concentration_falls():
    p = hl.load()
    t = hl.table(42.7, 10.8, p)
    assert t["하루 노출량 (mg/kg-day)"].is_monotonic_decreasing
    assert t["단계"].tolist() == list(hl.PHASES)


def test_epa_2025_values_are_stricter_than_korean_guideline():
    p = hl.load()
    kr, epa = hl.assess(42.7, p, "KR"), hl.assess(42.7, p, "EPA")
    assert np.isclose(kr["total"], epa["total"])            # 노출량은 같고 기준만 다르다
    assert epa["hq"] > kr["hq"] and epa["risk"] > kr["risk"]
    assert np.isclose(epa["hq"] / kr["hq"], p["RFD_KR"] / p["RFD_EPA"])


def test_children_get_higher_exposure_than_adults():
    p = hl.load()
    assert hl.intake(42.7, p, child=True)["ingestion"] > hl.intake(42.7, p, child=False)["ingestion"]


def test_construction_phase_raises_inhalation_only():
    p = hl.load()
    base, const = hl.intake(42.7, p, phase="정화 전"), hl.intake(42.7, p, phase="공사 중")
    assert np.isclose(base["ingestion"], const["ingestion"])
    assert np.isclose(const["inhalation"] / base["inhalation"], p["PEF_BASE"] / p["PEF_CONST"])


def test_ingestion_follows_guideline_formula():
    p = hl.load()
    ivba = (p["IVBA_LOW"] + p["IVBA_HIGH"]) / 2 / 100
    want = 42.7 * p["CRS_ADULT"] * 1e-6 * ivba / p["BW_ADULT"] * (p["EF_RESID"] / 365)
    assert np.isclose(hl.intake(42.7, p)["ingestion"], want)


def test_micromolar_to_ugl_conversion():
    assert np.isclose(hl.um_to_ugl(1), 74.922)


def test_organ_table_marks_missing_human_organoid_studies():
    df = hl.organs()
    gaps = df[df["conc_low_um"].isna()]["organ_name"].tolist()
    assert "간" in gaps and "심혈관" in gaps                 # 사람 오가노이드 연구를 찾지 못한 장기
    assert (df[df["conc_low_um"].notna()]["caveat"].str.len() > 0).all()
