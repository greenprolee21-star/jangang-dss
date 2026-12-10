"""추정 지도의 비소 기준 초과 면적을 장항 공식 오염면적과 같은 조건으로 맞춰 비교한다 → data/v2/area_compare.csv

실행: .venv/Scripts/python.exe -I -X utf8 scripts/compare_area_official.py
지도·기본 설정·계수는 바꾸지 않는다. 모든 면적은 이 스크립트가 분석 격자(10 m 칸)에서 센다.

공식 수치 (등록 출처, 값은 data/v2/depth_references.csv와 verify/sources/src_*.txt 발췌에서 읽는다)
- SRC-ME2012: 반경 4 km 안 오염면적 2,239천㎡ (2008~09 정밀조사, 2009 종합대책). 매입구역 면적 약 1,158천㎡(오염면적 아님)
- SRC-KECO2017: 매입구역(반경 약 1.5 km) 오염면적 897,889㎡, 비매입구역(1.5~4 km) 225,784㎡. 정화기준 비소 25 mg/kg
- SRC-ME2012-PLAN: 2012 정화계획 오염분포도 (data/v2/plan2012_as_class.npz, scripts/digitize_plan2012.py)
- SRC-WOO2010 Table 2: 같은 장항 흙 8점의 왕수 / 1N HCl 비소 (verify/sources/src_WOO2010.txt 판독본)

확인하지 못한 것 (출력에 [미확인]으로 표시)
- 매입구역 경계 다각형: 저장소에 없다. 출처에 적힌 '반경 약 1.5 km'를 원으로 쓴다.
- 2008~09 당시 1N HCl 기준값(우려 6, 대책 15 mg/kg): 저장소 문서에만 적혀 있고 등록 출처 원문에서 찾지 못했다.
  아래 '옛 기준 환산'은 이 값이 맞다고 할 때의 조건부 계산이다.
- 분석 격자는 굴뚝에서 0.98~1.69 km(방향별)까지만 덮는다. 4 km 범위의 공식 면적과 비교하면 격자 밖 1.7~4 km는 빠진다.
"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lib import area_compare as ac, field, hydro, plan2012, plume, site_conditions as sc, sources  # noqa: E402

OUT = plume.V2 / "area_compare.csv"
SRC_DIR = ROOT / "verify" / "sources"
BASES = {"forest": "숲 반영(기본)", "noforest": "숲 미반영", "sources": "시설별 배출원"}
R_PURCHASE_M = 1500          # '반경 약 1.5 km' (SRC-ME2012, SRC-KECO2017). 경계 다각형은 [미확인]
BANDS_M = (0, 500, 1000, 1500, 2000, 2500)
LC_NAMES = {10: "수목", 20: "관목", 30: "초지", 40: "농경지", 50: "시가지", 60: "나지", 80: "수면", 90: "초본습지"}
OLD_STD_HCL = {"우려": 6.0, "대책": 15.0}   # [미확인] 등록 출처에서 확인 못 함 (digitize_plan2012.py·DATA_PROVENANCE 3.6 기재값)
REGION2_AS = 50.0            # 2지역(임야 등) 우려기준. PARAM-WASH_EFF "임야 토양 2지역 50 mg/kg", SRC-AHN2017 (아래에서 원문 확인)
UNVERIFIED = "[미확인]"


# ---------------- 출처에서 값 읽기 ----------------
def officials() -> dict:
    """공식 면적(ha). depth_references.csv(claims 등록값) + ME2012 발췌의 매입구역 면적."""
    d = pd.read_csv(plume.V2 / "depth_references.csv").set_index("ref_id")

    def ha(rid):
        unit = {"m2": 1e-4, "1000m2": 0.1}[d.loc[rid, "area_unit"]]
        return float(d.loc[rid, "area"]) * unit

    t = (SRC_DIR / "src_ME2012.txt").read_text(encoding="utf-8")
    m = re.search(r"매입\(약 ([\d,]+)천㎡\)", t)
    assert m, "ME2012 발췌에서 매입구역 면적을 찾지 못했다"
    k = (SRC_DIR / "src_KECO2017.txt").read_text(encoding="utf-8")
    assert re.search(r"정화기준\(mg/kg\) : 비소 25", k), "KECO2017 발췌에서 정화기준 비소 25를 찾지 못했다"
    return {"ME2012_4KM": ha("ME2012_4KM"), "KECO_PURCHASE": ha("KECO2017_PURCHASE"),
            "KECO_NONPURCHASE": ha("KECO2017_NONPURCHASE"), "KECO_TOTAL": ha("KECO2017_TOTAL"),
            "ME2012_PURCHASE_ZONE": float(m.group(1).replace(",", "")) * 0.1}


def woo2010_ratio() -> pd.DataFrame:
    """우상덕 외 2010 Table 2의 비소: 왕수 vs 1N HCl (같은 시료 8점). 판독본의 As 열(각 줄 마지막 값)."""
    t = (SRC_DIR / "src_WOO2010.txt").read_text(encoding="utf-8")
    ar_part, hcl_part = t.split("Extracted using aqua regia")[1].split("같은 Table 2의 왼쪽 절반")

    def pick(s):
        return {m.group(1): float(m.group(2).split()[-1]) for m in re.finditer(r"^(S\d) (.+)$", s, re.M)}

    df = pd.DataFrame({"aqua_regia": pick(ar_part), "hcl_1n": pick(hcl_part)})
    assert len(df) == 8 and df.notna().all().all(), "WOO2010 Table 2 판독본 형식이 바뀌었다"
    return df.assign(ratio=df["aqua_regia"] / df["hcl_1n"])


def check_region2():
    t = (SRC_DIR / "param_WASH_EFF.txt").read_text(encoding="utf-8")
    assert re.search(r"2지역\s*50\s*mg/kg", t), "PARAM-WASH_EFF 발췌에서 2지역 50 mg/kg를 찾지 못했다"


# ---------------- 계산 ----------------
def main():
    off = officials()
    woo = woo2010_ratio()
    check_region2()
    ratio = {"최소": float(woo["ratio"].min()), "중앙": float(woo["ratio"].median()), "최대": float(woo["ratio"].max())}

    lats, lons, elev = field.load_grid()
    land = elev > hydro.SEA_M
    cell = field.cell_area_ha(lats)
    LAT, LON = np.meshgrid(lats, lons, indexing="ij")
    x, y, r, az = plume.polar(LAT, LON, *plume.stack_janghang())
    lc = plume.load_landcover()["classes"]
    drop = np.isin(lc, list(sc.COVER_EXCLUDE))
    cls = plan2012.load()
    std = float(pd.read_csv(ROOT / "data" / "standards.csv").set_index("substance").loc["As", "region1_mgkg"])
    frame = land & (cls >= 0)
    col, red = cls >= 1, cls == 2
    in15 = r <= R_PURCHASE_M
    A = lambda m: ac.area_ha(m, cell)  # noqa: E731

    rows = []

    def add(section, basis, item, extent="", cover="", thr=np.nan, ours=np.nan, official=np.nan, ref="", note=""):
        rows.append({"section": section, "basis": basis, "item": item, "extent": extent, "cover": cover,
                     "threshold_mgkg": thr, "ours_ha": ours, "official_ha": official,
                     "ours_over_official": ours / official if official and np.isfinite(official) and np.isfinite(ours) else np.nan,
                     "official_ref": ref, "note": note})

    # 격자가 공식 범위를 얼마나 덮는지 (지도와 무관)
    edge = np.zeros_like(land)
    edge[0, :] = edge[-1, :] = edge[:, 0] = edge[:, -1] = True
    cov_note = (f"격자 가장자리까지 거리 남 {-y.min():.0f} m·서 {-x.min():.0f} m(가장자리 모두 바다)·북 {y.max():.0f} m·"
                f"동 {x.max():.0f} m. 1.5 km 원 안 격자 가장자리 칸의 육지 비율 {land[edge & in15].mean():.0%}")
    add("범위", "-", "분석 격자가 덮는 범위", "분석 격자 전체", note=cov_note)
    add("범위", "-", "1.5 km 원 안 육지 면적", "굴뚝 1.5 km 안", "전체", ours=A(land & in15),
        official=off["ME2012_PURCHASE_ZONE"], ref="SRC-ME2012 매입구역 면적 약 1,158천㎡ (오염면적 아님)",
        note="원 안 육지가 실제 매입구역보다 넓다: 매입구역은 '도로 및 농·수로 등을 경계로' 정함 (SRC-ME2012). 경계 다각형 " + UNVERIFIED)
    add("범위", "-", "1.5 km 원 안 육지 면적", "굴뚝 1.5 km 안", "시가지·수면 제외", ours=A(land & in15 & ~drop),
        official=off["ME2012_PURCHASE_ZONE"], ref="SRC-ME2012 매입구역 면적 약 1,158천㎡ (오염면적 아님)")
    add("범위", "-", "2012 지도 색칠 면적 (격자 안)", "2012 지도 틀 안", "전체", ours=A(frame & col),
        official=off["ME2012_4KM"], ref="SRC-ME2012 반경 4 km 오염면적",
        note=f"색칠 칸 = 우려 초과 {A(frame & (cls == 1)):.1f} ha + 대책 초과 {A(frame & red):.1f} ha (1N HCl). "
             "비율 = 4 km 공식 면적 중 격자 안에 그려진 몫(다른 중금속 포함 여부 " + UNVERIFIED + ")")
    add("범위", "-", "2012 지도 색칠 중 시가지·수면 칸", "2012 지도 틀 안", "시가지·수면만", ours=A(frame & col & drop),
        note=f"시가지 {A(frame & col & (lc == 50)):.1f} ha, 수면 {A(frame & col & (lc == 80)):.1f} ha (WorldCover 2021, 조사 2008~09와 시점 다름). "
             f"색칠 비율: 시가지·수면 칸 {np.mean(col[frame & drop]):.0%}, 나머지 육지 {np.mean(col[frame & ~drop]):.0%}")
    add("범위", "-", "2012 지도 색칠 면적 (1.5 km 안)", "2012 지도 틀 안·1.5 km 안", "전체", ours=A(frame & col & in15),
        official=off["KECO_PURCHASE"], ref="SRC-KECO2017 매입구역 오염면적")
    meas = plume.load_measured()
    _, _, r_m, _ = plume.polar(meas["lat"], meas["lon"], *plume.stack_janghang())
    for lab, sel in (("논문 지점 14점", meas["ou"].isna()), ("양경 2014 매입구역 6개 구역 96점", meas["ou"].notna()),
                     ("110점 전체", meas["ou"].notna() | meas["ou"].isna())):
        s = meas.loc[sel, "as_mgkg"]
        add("범위", "-", f"실측 중 기준 25 초과 비율: {lab}", "실측 지점", thr=std,
            note=f"{(s > std).mean():.0%} ({int((s > std).sum())}/{len(s)}점), 굴뚝 거리 {r_m[sel].min():.0f}~{r_m[sel].max():.0f} m, "
                 "왕수 (data/v2/janghang_measured_as.csv, janghang_yang2014_as.csv)")
    add("범위", "-", "KECO2017 매입구역 오염면적 ÷ ME2012 매입구역 면적", "매입구역", ours=off["KECO_PURCHASE"],
        official=off["ME2012_PURCHASE_ZONE"], ref="SRC-KECO2017 ÷ SRC-ME2012",
        note="공식 자료끼리의 비: 매입구역 땅 중 오염면적으로 잡힌 몫 (두 자료의 시점 2009·2017이 다름)")
    for k, v in ratio.items():
        add("기준·측정법", "-", f"왕수/1N HCl 비 ({k})", thr=v,
            note=f"SRC-WOO2010 Table 2 비소 8점 (왕수 {woo['aqua_regia'].min():g}~{woo['aqua_regia'].max():g}, "
                 f"1N HCl {woo['hcl_1n'].min():g}~{woo['hcl_1n'].max():g} mg/kg). 왕수 열만 적대적 검증 CONFIRMED, 염산 열은 판독본 그대로")

    extents = {"분석 격자 전체": land, "굴뚝 1.5 km 안": land & in15, "굴뚝 1.5 km 밖(격자 안)": land & ~in15,
               "2012 지도 틀 안": frame}
    targets = {
        "분석 격자 전체": [("ME2012_4KM", "SRC-ME2012 반경 4 km 오염면적 (격자 밖 1.7~4 km 포함)"),
                      ("KECO_TOTAL", "SRC-KECO2017 합계 (4 km, 격자 밖 포함)")],
        "굴뚝 1.5 km 안": [("KECO_PURCHASE", "SRC-KECO2017 매입구역 오염면적 (반경 약 1.5 km)")],
        "굴뚝 1.5 km 밖(격자 안)": [("KECO_NONPURCHASE", "SRC-KECO2017 비매입구역 오염면적 (1.5~4 km, 격자는 일부만 덮음)")],
        "2012 지도 틀 안": [(None, "SRC-ME2012-PLAN 2012 지도 색칠 면적 (같은 칸)")],
    }
    covers = {"전체": None, "시가지·수면 제외": drop}

    for basis, bname in BASES.items():
        # site_conditions.kriged_as_plume과 같은 지도 (그 함수가 부르는 함수를 직접 불러 μ·σ도 받는다)
        mp = plume.janghang_map(lats, lons, land, basis) if basis != "sources" else sources.sources_map(lats, lons, land)
        conc = mp["conc"]
        conc_x = sc.cover_excluded(conc, std, lc, cell)[0]
        cv = {"전체": conc, "시가지·수면 제외": conc_x}

        def dom(ext, cover):
            m = extents[ext]
            return m & ~drop if cover == "시가지·수면 제외" else m

        def area(thr, ext, cover):
            return A(ac.over(cv[cover], thr) & dom(ext, cover))

        # 1·4. 같은 범위 + 토지피복
        for ext, tl in targets.items():
            for cover in covers:
                ours = area(std, ext, cover)
                for key, ref in tl:
                    offv = A(dom(ext, cover) & col) if key is None else off[key]
                    add("범위·피복", bname, "기준 초과 면적", ext, cover, std, ours, offv, ref,
                        f"그 범위 육지 {A(dom(ext, cover)):.1f} ha 중 {ours / max(A(dom(ext, cover)), 1e-9):.0%}")

        # 기대 초과 면적: 칸마다 P(농도 > 기준) = Φ((μ − ln 기준)/σ)의 합. σ = 지도가 쓰는 실측 잔차 표준편차(칸마다 같음).
        # 지도는 중앙값으로 칸을 '초과/미만'으로 자르지만, 필지 단위 조사는 칸 안 변동 때문에 일부만 초과로 잡힌다
        p_over = np.where(np.isnan(mp["mu"]), 0.0, norm.cdf((mp["mu"] - np.log(std)) / mp["sd"]))
        sd0 = float(np.nanmean(mp["sd"]))
        for ext, ref_key in (("분석 격자 전체", "ME2012_4KM"), ("굴뚝 1.5 km 안", "KECO_PURCHASE"), ("2012 지도 틀 안", None)):
            for cover in covers:
                d = dom(ext, cover)
                offv = A(d & col) if ref_key is None else off[ref_key]
                add("기대 초과 면적", bname, "칸별 초과 확률의 합", ext, cover, std, float(p_over[d].sum() * cell), offv,
                    "SRC-ME2012-PLAN 색칠 (같은 칸)" if ref_key is None else ref_key,
                    f"σ = {sd0:.3f} (log, 지도 fit의 잔차 표준편차). 중앙값 지도 면적 {area(std, ext, cover):.1f} ha")

        # 3. 기준·측정법: 옛 1N HCl 기준을 왕수로 환산한 문턱 (조건부)
        for kind, t_hcl in OLD_STD_HCL.items():
            for k, rv in ratio.items():
                thr = t_hcl * rv
                for ext in ("분석 격자 전체", "굴뚝 1.5 km 안", "2012 지도 틀 안"):
                    for cover in covers:
                        add("기준·측정법", bname, f"옛 {kind}기준 {t_hcl:g}(1N HCl) × 비({k}) 초과 면적", ext, cover, thr,
                            area(thr, ext, cover), note=f"옛 기준값 {UNVERIFIED} 조건부. 비 {rv:.2f}")
        thr2 = np.where(lc == 10, REGION2_AS, std)
        for ext in ("분석 격자 전체", "굴뚝 1.5 km 안"):
            for cover in covers:
                add("기준·측정법", bname, "수목 칸만 2지역 기준 50 적용 시 초과 면적", ext, cover, np.nan,
                    A(ac.over(cv[cover], thr2) & dom(ext, cover)),
                    note="참고: WorldCover 수목 ≠ 지목 임야. 장항 정화기준은 비소 25 (SRC-KECO2017)라 공식과 맞춘 조건은 아님")

        # 5. 내재 문턱: 지도 면적 = 공식 면적이 되는 농도
        imp = [("굴뚝 1.5 km 안", off["KECO_PURCHASE"], "SRC-KECO2017 매입구역", "같은 범위 (원 근사)"),
               ("분석 격자 전체", off["KECO_TOTAL"], "SRC-KECO2017 합계", "하한: 격자 밖 면적을 더하면 문턱은 더 높아진다"),
               ("분석 격자 전체", off["ME2012_4KM"], "SRC-ME2012 4 km", "하한: 격자 밖 면적을 더하면 문턱은 더 높아진다")]
        for ext, tgt, ref, note in imp:
            for cover in covers:
                add("내재 문턱", bname, "면적이 공식 면적과 같아지는 문턱", ext, cover,
                    ac.implied_threshold(cv[cover], dom(ext, cover), tgt, cell), tgt, tgt, ref, note)
        for cover in covers:
            for lab, msk in (("색칠(우려 초과 이상)", col), ("빨강(대책 초과)", red)):
                tgt = A(dom("2012 지도 틀 안", cover) & msk)
                add("내재 문턱", bname, f"면적이 2012 지도 {lab}과 같아지는 문턱", "2012 지도 틀 안", cover,
                    ac.implied_threshold(cv[cover], dom("2012 지도 틀 안", cover), tgt, cell), tgt, tgt,
                    "SRC-ME2012-PLAN", "같은 칸·같은 범위")

        # 2. 2012 지도와 겹침
        for cover in covers:
            d = dom("2012 지도 틀 안", cover)
            t_eq = ac.implied_threshold(cv[cover], d, A(d & col), cell)
            for lab, thr in (("기준 25", std), ("면적을 맞춘 문턱", t_eq)):
                cf = ac.confusion(ac.over(cv[cover], thr), col, d, cell)
                for k in ("both", "ours_only", "official_only", "neither"):
                    add("2012 지도 겹침", bname, f"{lab}: {k}", "2012 지도 틀 안", cover, thr, cf[k],
                        note={"both": "둘 다 초과", "ours_only": "지도만 초과", "official_only": "2012 지도만 색칠",
                              "neither": "둘 다 아님(색 없음 = 기준 미만 또는 미조사)"}[k])
                add("2012 지도 겹침", bname, f"{lab}: jaccard", "2012 지도 틀 안", cover, thr, np.nan,
                    note=f"{cf['jaccard']:.3f} = 둘 다 / 둘 중 하나라도")

        # 2. 지도만 초과 / 2012만 색칠 칸이 어디에 있나 (피복 전체; 기준 25, 그리고 면적을 맞춘 문턱)
        t_eq = ac.implied_threshold(conc, frame, A(frame & col), cell)
        o, oq = ac.over(conc, std) & frame, ac.over(conc, t_eq) & frame
        groups = {"ours_only": o & ~col, "official_only": ~o & col & frame,
                  f"ours_only@{t_eq:.0f}": oq & ~col, f"official_only@{t_eq:.0f}": ~oq & col & frame}
        for g, m in groups.items():
            tot = A(m)
            for lo, hi in zip(BANDS_M[:-1], BANDS_M[1:]):
                a = A(m & (r >= lo) & (r < hi))
                add("겹치지 않는 칸 위치", bname, f"{g}: 거리 {lo / 1000:g}~{hi / 1000:g} km", "2012 지도 틀 안", "전체", std, a,
                    note=f"{a / tot:.0%}" if tot else "")
            sec = ac.sector(az)
            for i, s in enumerate(ac.SECTORS):
                a = A(m & (sec == i))
                add("겹치지 않는 칸 위치", bname, f"{g}: 방위 {s}", "2012 지도 틀 안", "전체", std, a,
                    note=f"{a / tot:.0%}" if tot else "")
            for code, nm in LC_NAMES.items():
                a = A(m & (lc == code))
                if a:
                    add("겹치지 않는 칸 위치", bname, f"{g}: 피복 {nm}", "2012 지도 틀 안", "전체", std, a,
                        note=f"{a / tot:.0%}" if tot else "")

        # 굴뚝 거리별 모양: 지도 초과 비율 vs 2012 색칠 비율
        for lo, hi in zip(BANDS_M[:-1], BANDS_M[1:]):
            b = (r >= lo) & (r < hi)
            lb, fb = land & b, frame & b
            fx = fb & ~drop
            share = lambda m, d: f"{np.mean(m[d]):.0%}" if d.any() else "-"  # noqa: E731
            add("거리 구간", bname, f"{lo / 1000:g}~{hi / 1000:g} km", "2012 지도 틀 안", "전체", std,
                A(ac.over(conc, std) & fb), A(col & fb), "SRC-ME2012-PLAN 색칠 면적",
                f"틀 안 육지 {A(fb):.1f} ha · 지도 초과 {share(ac.over(conc, std), fb)} · 2012 색칠 {share(col, fb)} "
                f"(빨강 {share(red, fb)}; 시가지·수면 빼면 색칠 {share(col, fx)}) · "
                f"지도 중앙값 {np.nanmedian(conc[lb]) if lb.any() else np.nan:.1f} mg/kg")

        # 차이 분해 (Shapley: 요인 적용 순서를 모두 평균). ME2012 4 km는 격자가 범위를 다 덮지 못해 분해하지 않는다
        def f_keco(S):
            return area(std, "굴뚝 1.5 km 안" if "범위" in S else "분석 격자 전체",
                        "시가지·수면 제외" if "피복" in S else "전체")
        _decompose(add, bname, "SRC-KECO2017 매입구역 (1.5 km)", f_keco, ("범위", "피복"), off["KECO_PURCHASE"],
                   "남는 차이 = 같은 범위·같은 기준(25)·같은 피복에서도 지도가 더 넓은 몫 (원 근사 + 모형 수준·모양)")
        # 남는 차이를 다시 나눔 (조건부): 실제 매입구역(1,158천㎡)이 원 안 시가지·수면 아닌 육지와 같은 초과 비율이라고 보면
        full = f_keco(frozenset({"범위", "피복"}))
        share_disk = full / A(land & in15 & ~drop)
        ours_zone = off["ME2012_PURCHASE_ZONE"] * share_disk
        gap = f_keco(frozenset()) - off["KECO_PURCHASE"]
        cond = "조건부: 매입구역 1,158천㎡(SRC-ME2012)가 1.5 km 원 안 시가지·수면 아닌 육지와 같은 초과 비율 " \
               f"({share_disk:.0%})이라고 볼 때. 경계 다각형 {UNVERIFIED}"
        add("차이 분해", bname, "SRC-KECO2017 매입구역 (1.5 km): 남는 차이 중 원과 실제 매입구역의 면적 차", ours=full - ours_zone,
            official=off["KECO_PURCHASE"], note=f"차이의 {(full - ours_zone) / gap:.0%}. {cond}")
        add("차이 분해", bname, "SRC-KECO2017 매입구역 (1.5 km): 남는 차이 중 매입구역 안 모형 몫", ours=ours_zone - off["KECO_PURCHASE"],
            official=off["KECO_PURCHASE"], note=f"차이의 {(ours_zone - off['KECO_PURCHASE']) / gap:.0%}. 매입구역 안 지도 초과 "
                                                f"{ours_zone:.1f} ha vs 공식 {off['KECO_PURCHASE']:.1f} ha. {cond}")
        for k, rv in ratio.items():
            thr_m = OLD_STD_HCL["우려"] * rv

            def f_pl(S, thr_m=thr_m):
                cover = "시가지·수면 제외" if "피복" in S else "전체"
                return area(thr_m if "기준·측정법" in S else std, "2012 지도 틀 안", cover)
            _decompose(add, bname, f"2012 지도 색칠 (같은 칸, 옛 우려기준 × 비 {k} {UNVERIFIED})", f_pl, ("피복", "기준·측정법"),
                       A(frame & col), "남는 차이 = 모형 수준·모양. 목표는 피복 전체 기준 색칠 면적")

    df = pd.DataFrame(rows)
    df.to_csv(OUT, index=False, encoding="utf-8-sig", float_format="%.6g")
    _print(df)
    print("saved", OUT, len(df), "rows")


def _decompose(add, bname, target_name, f, factors, target, note):
    base, full = f(frozenset()), f(frozenset(factors))
    gap = base - target
    sh = ac.shapley(f, factors)
    add("차이 분해", bname, f"{target_name}: 시작(격자 전체·기준 25·피복 전체)", ours=base, official=target)
    for k, v in sh.items():
        add("차이 분해", bname, f"{target_name}: 요인 {k}", ours=v, official=target, note=f"차이의 {v / gap:.0%}" if gap else "")
    add("차이 분해", bname, f"{target_name}: 남는 차이", ours=full - target, official=target,
        note=f"차이의 {(full - target) / gap:.0%}. {note}" if gap else note)


def _print(df: pd.DataFrame):
    pd.set_option("display.width", 220, "display.max_colwidth", 70, "display.max_rows", 400)
    show = ["basis", "item", "extent", "cover", "threshold_mgkg", "ours_ha", "official_ha", "ours_over_official", "note"]
    for sec in ("범위", "범위·피복", "기대 초과 면적", "내재 문턱", "차이 분해"):
        print(f"\n=== {sec} ===")
        print(df.loc[df["section"] == sec, show].round(3).to_string(index=False))
    s = df[(df["section"] == "기준·측정법") & (df["basis"].isin(["-", BASES["forest"]]))]
    print("\n=== 기준·측정법 (숲 반영) ===")
    print(s[show].round(3).to_string(index=False))
    s = df[(df["section"].isin(["2012 지도 겹침", "거리 구간"])) & (df["basis"] == BASES["forest"])]
    print("\n=== 2012 지도 겹침·거리 구간 (숲 반영) ===")
    print(s[show].round(3).to_string(index=False))
    s = df[(df["section"] == "겹치지 않는 칸 위치") & (df["basis"] == BASES["forest"])]
    print("\n=== 겹치지 않는 칸 위치 (숲 반영, 기준 25) ===")
    print(s[["item", "ours_ha", "note"]].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
