"""lib/area_compare.py: 공식 면적 비교 도구 (scripts/compare_area_official.py)."""
import numpy as np

from lib import area_compare as ac


def test_implied_threshold_gives_target_area_and_nan_when_unreachable():
    conc = np.array([[10.0, 20.0, 30.0], [40.0, 50.0, np.nan]])
    dom = np.ones(conc.shape, bool)
    t = ac.implied_threshold(conc, dom, target_ha=2.0, cell_ha=1.0)
    assert 30 < t < 40 and ac.area_ha(ac.over(conc, t) & dom, 1.0) == 2.0
    assert ac.area_ha(ac.over(conc, ac.implied_threshold(conc, dom, 5.0, 1.0)), 1.0) == 5.0
    assert np.isnan(ac.implied_threshold(conc, dom, target_ha=6.0, cell_ha=1.0))   # 값 있는 칸 5개뿐


def test_confusion_counts_and_jaccard():
    ours = np.array([True, True, False, False])
    off = np.array([True, False, True, False])
    cf = ac.confusion(ours, off, np.ones(4, bool), cell_ha=0.5)
    assert (cf["both"], cf["ours_only"], cf["official_only"], cf["neither"]) == (0.5, 0.5, 0.5, 0.5)
    assert abs(cf["jaccard"] - 1 / 3) < 1e-12


def test_shapley_shares_sum_to_total_change_and_sector_bins():
    vals = {frozenset(): 10.0, frozenset("a"): 6.0, frozenset("b"): 8.0, frozenset("ab"): 5.0}
    sh = ac.shapley(lambda s: vals[frozenset(s)], ("a", "b"))
    assert abs(sum(sh.values()) - 5.0) < 1e-12 and abs(sh["a"] - 3.5) < 1e-12
    assert list(ac.sector(np.array([0, 20, 46, 90, 180, 270, 350]))) == [0, 0, 1, 2, 4, 6, 0]
