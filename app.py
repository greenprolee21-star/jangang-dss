"""장항 정화 견적·입찰 검토 대시보드 (v2).

사용자: 정화업체·환경 컨설팅사의 견적·설계 담당자.
전제: 정화 물량은 발주처가 정확히 알고 고시한다. 장항에는 실제 발주 문서가 없으므로 시연용 발주 조건을
비소 농도 지도(기본: 타코마 학습 + 장항 실측 맞춤 추정 지도, lib/plume.py)에서 만든다.
공법 효율·단가는 문헌의 최소~최대 범위에서 뽑아 반복 계산한다.
수치는 모두 data/v2/*.csv에서 오고, 출처와 가정 여부는 ⑧ 화면과 docs/DATA_PROVENANCE.md에 정리돼 있다.
v1 대시보드는 app_v1.py로 보존했다 (streamlit run app_v1.py).
"""
import contextlib
import html as _hx
import io
import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st
from streamlit_option_menu import option_menu

from lib import bid as bidm
from lib import efficiency as eff
from lib import estimate as est
import re as _re_mod
_re_zone = _re_mod.compile(r"^기준 ")          # 구역 이름 '기준 1~2배' → '기준의 1~2배' (앞머리만)
from lib import field, hydro, maps, plume, raster, site_conditions as sc, ui
from lib import process_sim as ps
from lib import process_plan as pplan
from lib import sources as src_mod
from lib import energy as en_mod, fleet as fleet_mod, optimize as opt_mod
from lib import decision as dc
from lib import timelapse3d as tl3d
import streamlit.components.v1 as components
from lib import sizing
from lib.db import claim_board, load_tables
from lib.site3d import basemaps, credit_chip, credit_html, credit_text
from verify import gate

st.set_page_config(page_title="장항 정화 견적·입찰 검토 v2", layout="wide", page_icon="🧮")
st.markdown(ui.CSS, unsafe_allow_html=True)
ui.setup_plotly()
CELL_M = 10
ZONE_RGB = {1: (250, 204, 21), 2: (249, 115, 22), 3: (220, 38, 38)}
METHOD_NAMES = {k: f"{k}. {v}" for k, v in eff.METHODS.items()}


def cap(text: str, show: str = ""):
    """설명·근거 문구. 화면에는 쓰지 않고 'ⓘ 근거'에 마우스를 올리면 뜬다 (글을 줄여 한눈에 보이게).
    show = 꼭 화면에 보여야 하는 짧은 한 줄 (그 뒤에 ⓘ)."""
    import html as _h
    if not show and globals().get("PG", N_PAGES - 1) != N_PAGES - 1:   # 상업용 화면: 계산 방법 설명(ⓘ 근거)은 맨 뒤 ⑧ 근거 화면에만 둔다
        return
    body = f'{_h.escape(show)} <span class="ii">ⓘ</span>' if show else '<span class="ii">ⓘ 근거</span>'
    st.markdown(f'<div class="capi" title="{_h.escape(text, quote=True)}">{body}</div>', unsafe_allow_html=True)


def note(short: str, full: str = "", tone: str = "warn"):
    """경고·안내 한 줄. 자세한 내용(full)은 마우스를 올리면 뜬다."""
    import html as _h
    st.markdown(f'<div class="note {tone}" title="{_h.escape(full or short, quote=True)}">'
                f'{"!" if tone == "warn" else "ⓘ"} {_h.escape(short)}</div>', unsafe_allow_html=True)


def _num_fmt(s: pd.Series):
    """숫자 열의 표시 형식: 정수는 천 단위 쉼표, 실수는 크기에 따라 소수 0·1·2자리."""
    if pd.api.types.is_bool_dtype(s) or not pd.api.types.is_numeric_dtype(s):
        return None
    if pd.api.types.is_integer_dtype(s):
        return "{:,}"
    m = s.abs().max(skipna=True)
    if not np.isfinite(m) or m >= 100:
        return "{:,.0f}"
    return "{:,.1f}" if m >= 1 else "{:,.2f}"


def table(data, height=None, column_config=None, **_):
    """표. 행이 25개 이하면 읽기 쉬운 HTML 표(숫자 정렬·쉼표·빈칸 처리)로, 길거나 높이를 정한 참고 표와
    링크 열이 있는 표는 스크롤·정렬되는 st.dataframe으로 그린다. data는 DataFrame 또는 Styler."""
    from pandas.io.formats.style import Styler
    df = data.data if isinstance(data, Styler) else data
    if height is not None or column_config is not None or len(df) > 25:
        st.dataframe(data, hide_index=True, use_container_width=True, height=height, column_config=column_config)
        return
    if isinstance(data, Styler):
        sty = data
    else:
        sty = df.style.format(na_rep="", escape="html")
        fm = {c: f for c in df.columns if (f := _num_fmt(df[c]))}
        if fm:
            sty = sty.format(fm, na_rep="", escape="html")
    num = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
    if num and df.columns.is_unique:
        sty = sty.set_properties(subset=num, **{"text-align": "right", "font-variant-numeric": "tabular-nums"})
    st.markdown(f'<div class="dtab">{sty.hide(axis="index").to_html()}</div>', unsafe_allow_html=True)


def pct_txt(x: float) -> str:
    """0보다 크지만 반올림하면 0%가 되는 비율은 '1% 미만'으로 쓴다."""
    return "1% 미만" if 0 < x < 0.005 else f"{x:.0%}"


# ---------------- 데이터·모형 (캐시) ----------------
@st.cache_data
def base():
    _, _, standards, _ = load_tables()
    lats, lons, elev = field.load_grid()
    return standards, lats, lons, elev, field.load_samples()


standards, lats, lons, elev, samples = base()
land = elev > hydro.SEA_M
STD_AS = float(standards.set_index("substance").loc["As", "region1_mgkg"])
CELL_HA = field.cell_area_ha(lats)
WIND_TO = pplan.wind_axis()          # 장항 바람장미의 합성 '불어 가는' 방향 (굴착 순서 '바람 위쪽부터'용)


CONC_SOURCES = {
    "forest": "추정 지도 · 장항 실측 110점 + 숲 비율 (기본)",
    "noforest": "추정 지도 · 장항 실측 110점, 숲 미반영 (비교)",
    "sources": "추정 지도 · 시설별 배출원 (굴뚝 + 공장 핵심부 + 원광 야적장, 비교)",
    "mock": "가상 시료 80점 (v2 초기 시연용)",
}
CONC_SHORT = {"forest": "추정 지도 (기본)", "noforest": "숲 미반영", "sources": "시설별 배출원", "mock": "가상 시료"}
SRC_NAME = {"SRC-WOO2010": "우상덕 외 2010", "SRC-AHN2017": "안진성 외 2017", "SRC-YANG2014": "양경 외 2014"}


@st.cache_data(show_spinner="2012 오염분포도로 검증하는 중…")
def plan2012_check() -> dict:
    """추정 지도별로 2012 오염분포도의 빨강(대책 초과) > 노랑(우려 초과) 순서를 맞히는지 (lib/plan2012.py)."""
    from lib import plan2012
    cls = plan2012.load()
    LAT_, LON_ = np.meshgrid(lats, lons, indexing="ij")
    _, _, r_, _ = plume.polar(LAT_, LON_, *plume.stack_janghang())
    rows = []
    for key in ("forest", "noforest", "sources"):
        v = conc_as(key)
        t, ba = plan2012.best_split(v, cls, land)
        rows.append({"지도": CONC_SOURCES[key], "AUC (빨강 > 노랑)": round(plan2012.auc_red_over_yellow(v, cls, land), 3),
                     "빨강·노랑 가르는 지도 값 (mg/kg, 왕수)": round(t), "그 값의 균형 정확도": round(ba, 2)})
    rows.append({"지도": "비교: 굴뚝에서 가까울수록 높다고만 봄", "AUC (빨강 > 노랑)":
                 round(plan2012.auc_red_over_yellow(-r_, cls, land), 3), "빨강·노랑 가르는 지도 값 (mg/kg, 왕수)": None,
                 "그 값의 균형 정확도": None})
    return {"auc": rows, "bands": plan2012.red_share_by_distance(cls, land, r_)}


@st.cache_data(show_spinner="장비 계획을 바꿔 가며 공정을 계산하는 중… (1~2분)", max_entries=8)
def opt_run(combo_items: tuple, order: str, p_items: tuple, opts_items: tuple, src: str, depth_m: float, start_items: tuple,
            bid_won: float, target: float, n_screen: int, n_final: int, max_steps: int) -> dict:
    """장비 계획 최적화 (lib/optimize.py). 같은 seed로 계획마다 공정 시뮬레이션을 돌린다."""
    o = dict(opts_items)
    zs = zones_for(src, depth_m, int(dict(opts_items).get("EXCL_COVER", 0)))
    u = ps.build_units(zs, dict(combo_items), lats, lons, STD_AS, depth_m, o["SOIL_BD"], plume.stack_janghang(), order,
                       elev=elev, wind_to=WIND_TO)
    if u.n == 0:
        return {}
    return opt_mod.optimize(dict(start_items), u, o, dict(p_items), mp, costs, general, ps.load_weather(), bid_won,
                            target=target, n_screen=n_screen, n_final=n_final, max_steps=max_steps)


@st.cache_data(show_spinner=False)
def sources_status() -> dict:
    """시설별 배출원 지도의 식별 상태 (lib/sources.fit): 배경이 실측 지점 기여의 거의 전부면 시설별 기여는 구분되지 않는다."""
    ft = src_mod.sources_map(lats, lons, land)["fit"]
    return {"identified": bool(ft["facility_identified"]), "bg": ft["bg"], "bg_share": ft["bg_share_at_points"]}


@st.cache_data
def facility_polygons() -> list:
    """배출원 후보 다각형 (data/v2/janghang_sources.geojson). 민감도용 슬래그 후보는 옅게."""
    gj = json.loads(src_mod.SOURCES_FILE.read_text(encoding="utf-8"))
    out = []
    for f in gj["features"]:
        if f["geometry"]["type"] != "Polygon":
            continue
        pr = f["properties"]
        out.append({"polygon": f["geometry"]["coordinates"][0], "name": pr["name"],
                    "fill": [251, 191, 36, 40 if pr.get("sensitivity_only") else 90]})
    return out


@st.cache_data(show_spinner="비소 농도 지도를 계산하는 중…")
def conc_as(src: str):
    """비소 예측 농도 격자(중앙값, mg/kg). forest·noforest는 lib/plume.py의 회귀 지도, mock은 v1 가상 시료 크리깅."""
    if src == "mock":
        return sc.kriged_as(samples, lats, lons, land)
    return sc.kriged_as_plume(lats, lons, land, src)


@st.cache_data
def cover_split(src: str):
    """(시가지·수면을 뺀 농도 격자, 기준 초과 칸 중 뺀 면적 ha)."""
    return sc.cover_excluded(conc_as(src), STD_AS, plume.load_landcover()["classes"], CELL_HA)


def zones_for(src: str, depth_m: float, excl_cover: int):
    """농도 단계별 구역. excl_cover=1이면 시가지·수면 칸을 정화 물량에서 뺀다 (사이드바 옵션)."""
    conc_ = cover_split(src)[0] if excl_cover else conc_as(src)
    return sc.zones_from_kriging(conc_, STD_AS, CELL_HA, depth_m)


@st.cache_data
def measured_points():
    """지도에 찍을 실측: 논문 지점 14점은 한 점씩, 양경 2014 구역 시료 96점은 구역마다 한 점(평균)으로."""
    m = plume.load_measured()
    pts = m[m["ou"].isna()].copy()
    pts["label"] = pts.apply(lambda r: f"{r.point_id} · {r.land_use} · 비소 {r.as_mgkg:g} mg/kg "
                                       f"({r.depth_cm} cm, {SRC_NAME[r.source_id]})", axis=1)
    ou = (m[m["ou"].notna()].groupby("ou")
          .agg(lat=("lat", "first"), lon=("lon", "first"), land_use=("land_use", "first"), depth_cm=("depth_cm", "first"),
               source_id=("source_id", "first"), n=("as_mgkg", "size"), as_mgkg=("as_mgkg", "mean"),
               lo=("as_mgkg", "min"), hi=("as_mgkg", "max")).reset_index().rename(columns={"ou": "point_id"}))
    ou["label"] = ou.apply(lambda r: f"{r.point_id} · {r.land_use} · {r.n}점 평균 {r.as_mgkg:.1f} mg/kg "
                                     f"(범위 {r.lo:g}~{r.hi:g}, {r.depth_cm} cm, 양경 외 2014)", axis=1)
    cols = ["point_id", "lat", "lon", "as_mgkg", "land_use", "depth_cm", "source_id", "label"]
    return pd.concat([pts[cols], ou[cols]], ignore_index=True)


@st.cache_data
def params():
    return est.load()


@st.cache_data
def cost_refs():
    return pd.read_csv(est.DATA / "cost_references.csv")


mp, costs, general = params()
D = est.defaults(general)
P_DEF = ps.load_params()                     # 공정 계수 기본값 (process_params.csv)
FLEET_KEYS = ("WASH_UNITS", "DISP_UNITS", "STAB_UNITS")   # 사이드바 장비 수 (조합마다 추천값을 쓰는 계산에서는 뺀다)


@st.cache_data(max_entries=256)
def fleet_rec(combo_items: tuple, src: str, depth_m: float, excl_cover: int, opts_items: tuple, p_items: tuple) -> dict:
    """조합의 추천 장비 수 (lib/sizing.py, 정적 계산). opts·p에 기한·교대·깊이·날씨 규칙이 다 들어 있다."""
    return sizing.recommend(zones_for(src, depth_m, excl_cover), dict(combo_items), mp, dict(opts_items), dict(p_items))


def combo_rec(combo: dict, opts: dict, p: dict | None = None) -> dict:
    return fleet_rec(tuple(sorted(combo.items())), conc_src, depth, int(excl_cover),
                     tuple(sorted({k: v for k, v in opts.items() if k not in FLEET_KEYS}.items())),
                     tuple(sorted((p or P_DEF).items())))


def rec_note(rec: dict) -> str:
    """기한을 못 맞출 때 덧붙이는 말."""
    if rec["attainable"]:
        return ""
    lim = rec["limit"]
    if "haul_day" in lim.values():
        why = "하루 반출 상한"
    elif lim.get("wash") == "cap":
        why = f"세척 플랜트 사례 최대 {sizing.plant_max(mp)}기"
    else:
        why = "장비 입력 상한" if lim else "장비 상한"
    mo = f"약 {rec['months']:,.0f}개월" if np.isfinite(rec["months"]) else "상한 초과"
    return f" · 기한 불가({why}), 이 장비로 {mo}"


# ---------------- 사이드바: 가정값 조정 ----------------
# 도움말(?)에 넣는 실제 사례: 사용자가 고른 값이 현실적인지 비교하도록 (값은 모두 data/v2의 등록된 표에서 읽는다)
from lib import actuals as act_mod
ACT = act_mod.load()                                         # 장항 정화사업 실적 (janghang_actuals.csv)
DREF = est.depth_references().set_index("ref_id")           # 장항 오염면적·토량 (depth_references.csv)
JH_ALT_M3 = float(cost_refs().set_index("ref_id").loc["JANGHANG_ALT_2017", "soil_m3"])   # 송림숲 대안공법 물량
ST_T = 0.90718474                                           # short ton → t (FRTR 세척 속도 단위)
N_PAGES = 8                                                # 아래 PAGES와 같은 수 (사이드바가 화면 번호를 먼저 알아야 해서 여기서 정한다)
try:      # ?page=3 처럼 주소로 화면을 바로 열 수 있다 (발표·공유용). ?page=0 = ① 발주 조건·최적 공정 (기본)
    _start = min(max(int(st.query_params.get("page", 0)), 0), N_PAGES - 1)
except ValueError:
    _start = 0
if "page_i" not in st.session_state:          # 처음 열 때만 주소의 ?page=를 따른다
    st.session_state["page_i"] = _start
PG = st.session_state["page_i"]
# 사이드바 묶음마다 그 값을 쓰는 화면 (화면 번호). 발주 조건은 모든 화면이 쓴다
SB_SHIFT = {0, 1, 3, 4, 5}          # 세척 2교대: ①·④은 조합마다 장비를 스스로 정하지만 교대 방식은 이 값을 따른다
SB_FLEET = set()                     # 장비 수는 ① 추천 계획에서 온다 (② 공정 계획에서 바꿀 수 있음)
SB_RUNS = {2}                        # 반복 횟수: ③의 반복 계산 (⑤는 하루 단위 계산 300회로 고정)
SB_BID = {4}                         # 허용 손실 확률: ⑤ 입찰가
SB_MAP = {0, 1, 5}               # 배경 영상: 지도가 있는 화면


def keep(key: str, default, rec: bool = False):
    """화면을 옮겨 위젯이 안 그려져도 값이 남게 한다(Streamlit은 그려지지 않은 위젯 값을 지운다).
    rec=True: 사용자가 손대지 않았으면(지난 추천값 그대로면) 새 추천값을 따라간다."""
    prev = st.session_state.get("_rec_" + key)
    if key not in st.session_state or (rec and prev is not None and st.session_state[key] == prev):
        st.session_state[key] = default
    else:
        st.session_state[key] = st.session_state[key]
    if rec:
        st.session_state["_rec_" + key] = default
    return st.session_state[key]


def sb_head(title: str, sub: str = ""):
    st.markdown(f'<div class="sb-h">{title}{f"<span>{sub}</span>" if sub else ""}</div>', unsafe_allow_html=True)


with st.sidebar:
    st.markdown('<div class="sb-title">장항 정화 견적·입찰 검토</div>', unsafe_allow_html=True)
    sb_head("발주 조건", "모든 화면")
    conc_src = st.radio("비소 농도 지도", list(CONC_SOURCES), format_func=CONC_SHORT.get,
                        help="추정 지도: 타코마 구리제련소 실측 2만여 구획에서 배운 거리·바람 감소 모양에, 장항 실측 "
                             "110점(논문 3편)으로 농도 수준과 숲 효과를 맞춘 회귀. 숲 비율은 ESA WorldCover 2021 위성 "
                             "토지피복. 실측 지도가 아닙니다. 실제 장항 정화사업은 오염면적 "
                             f"{DREF.loc['KECO2017_TOTAL', 'area_m2'] / 1e4:,.0f} ha · 정화대상토량 "
                             f"{DREF.loc['KECO2017_TOTAL', 'soil_m3'] / 1e4:,.1f}만 m³(한국환경공단 2017), 2008~09 정밀조사 "
                             f"반경 4 km는 {DREF.loc['ME2012_4KM', 'area_m2'] / 1e4:,.0f} ha · "
                             f"{DREF.loc['ME2012_4KM', 'soil_m3'] / 1e4:,.1f}만 m³(환경부 2012)이다. 추정 지도는 기준 초과 "
                             "면적이 이보다 넓게 나와 물량이 크다(화면 위 띠의 ha·m³와 비교). 보기: "
                             + " / ".join(CONC_SOURCES.values()))
    depth = st.slider("정화 깊이 (m)", 0.1, 1.5, float(D["DEPTH_M"]), 0.05,
                      help=f"기본값 {D['DEPTH_M']:.2f} m = 장항 정화사업 정화대상토량 704,602 m³ ÷ 오염면적 1,123,673 m² "
                           f"(한국환경공단 2017, 코드 계산). 장항 사례 범위: 매입구역 "
                           f"{DREF.loc['KECO2017_PURCHASE', 'depth_m']:.2f} m ~ 비매입구역 "
                           f"{DREF.loc['KECO2017_NONPURCHASE', 'depth_m']:.2f} m(⑧ 화면). 이 안이면 사례와 맞는다. "
                           "실제 발주에서는 고시 물량을 그대로 쓴다.")
    excl_cover = st.toggle("시가지·수면 제외", value=False,
                           help="ESA WorldCover 2021(10 m) 위성 토지피복에서 시가지(도로·건물·제련소 부지)와 수면(하천·저수지)인 "
                                "칸을 구역에서 뺀다. 포장·건물 아래 흙은 철거 때 따로 다룬다고 보는 가정. 10 m 해상도라 좁은 "
                                "도로는 잘 안 잡히고, 2021 영상이라 이미 정화한 땅이 초지·나지로 보일 수 있다.")
    deadline = st.slider("준공 기한 (개월)", 6, 120, int(D["DEADLINE_MONTHS"]), 1,
                         help=f"가정값 (시연용, 근거 없음). 장항 실적: 비매입구역 {ACT['JH_NB_SOIL_M3'] / 1e4:,.1f}만 m³를 "
                              f"{ACT['JH_NB_MONTHS']:.0f}개월에 정화(기사), 매입구역 세척 {ACT['JH_B_WASH_M3'] / 1e4:,.1f}만 m³를 "
                              f"플랜트 {ACT['JH_B_PLANTS']:.0f}대로 {ACT['JH_B_START_YEAR']:.0f}년 {ACT['JH_B_START_MONTH']:.0f}월~"
                              f"{ACT['JH_B_END_YEAR']:.0f}년(완료 월 [미확인], 기사·논문). 물량이 이보다 크면 기한도 그만큼 "
                              "길게 잡아야 현실적이다.")
    risk_ok = st.toggle("위해성평가 기반 정화목표", value=bool(D["RISK_BASED_OK"]),
                        help="토양환경보전법 제15조의5: 위해성평가 결과를 정화 범위·시기·수준에 반영하는 경로. 켜면 안정화도 "
                             f"'기준 달성'으로 보되, 정화목표는 대책기준(비소 {D['AS_COUNTER_STD']:g} mg/kg)을 넘을 수 없어(위해성평가 지침) "
                             "모든 칸이 대책기준 이하인 구역에서만 그렇다. 대신 착공 전 위해성평가·공고·공람(20일 이상)·장관 검증을 거치고, "
                             "위해성이 없다고 인정될 때까지 사후관리(관리대장, 미루면 매년 모니터링·재검증)를 해야 하며, 평가에 쓴 "
                             f"토지이용을 바꾸면 다시 평가해야 한다. 장항 송림숲은 이 절차로 {JH_ALT_M3:,.0f} m³에 안정화·복토·식생을 "
                             "적용했다(한국환경공단 2017).")
    offsite_ok = st.toggle("반출정화 사유 인정", value=bool(D["OFFSITE_OK"]),
                           help="토양환경보전법 제15조의3③: 오염토양은 그 부지에서 정화하는 것이 원칙이고, 부지 밖 반출은 시행규칙 "
                                "제19조 사유(단일 부지 300 m² 미만, 협소 인정, 건설공사 착공 뒤 발견, 사고, 5 m³ 미만, 정화명령 기간 내 "
                                "미완료 후 검증기관 인정, 흩어진 부지, 연구, 장관 고시)에서만 허용된다. 장항 같은 넓은 정화사업 부지는 "
                                "기본적으로 해당하지 않아 꺼 둔다. 켜면 반출처리(F)도 '기준 달성'으로 본다. 세척 불합격토와 안정화 실패 "
                                "블록의 반출은 현장 정화 뒤 반출로 보고 켜짐과 관계없이 허용(해석)")
    basis = st.radio("단가 기준", ["JANGHANG", "FRTR"], horizontal=True,
                     format_func=lambda b: "장항 실적" if b == "JANGHANG" else "FRTR 환산",
                     help="장항 실적: 세척 235,660원/m³(2017년 진행 중 공구), 대안공법(안정화 등) 사업비÷물량. 장항 값이 없는 "
                          "반출·식물정화는 FRTR 환산값을 씁니다. FRTR 환산: 미국 FRTR 비용모델을 물가·환율로 바꾼 값.")
    keep("sb_shift", int(D["WASH_SHIFTS"]) == 2)
    if PG in SB_SHIFT:
        sb_head("운영·장비", "②⑤⑥ 화면" if PG in SB_FLEET else "교대만 · 장비는 ① 추천 계획")
        st.toggle("세척 2교대 (16시간)", key="sb_shift",
                  help="기본은 모든 장비 하루 8시간(근로기준법·표준품셈). 켜면 세척 플랜트만 2교대로 16시간 돌리고, "
                       "굴착·운반·되메움·안정화·식재는 낮 8시간 그대로. 공사기간 산정기준 제11조③의 연속작업(교대근무) "
                       "시나리오. 야간 할증 인건비는 단가에 넣지 않았고, 국내 정화 현장 교대 운영 사례는 확인하지 못함"
                       "[미확인]. 해외 사례: 도쿄 도요스는 세척 플랜트를 24시간 가동(도쿄도 2012). 국내 근거로는 끈 쪽이 맞다.")
    wash_2shift = bool(st.session_state["sb_shift"])
    # 추천 장비 수: ② 화면이 쓰는 조합(② 화면에서 고른 공법 → ④ 상위 조합 → 전 구역 세척 순)과 지금 기한·깊이로 계산
    _act = [z.zone_id for z in zones_for(conc_src, depth, int(excl_cover)) if z.volume_m3 > 0]
    _prev = st.session_state.get("best_combo") or {}
    REC_COMBO = {zid: st.session_state.get(f"p_{zid}") or (_prev.get(zid) if _prev.get(zid) in ps.SUPPORTED else "D")
                 for zid in _act}
    REC = combo_rec(REC_COMBO, {**D, "standard": STD_AS, "DEPTH_M": depth, "DEADLINE_MONTHS": deadline,
                                "WASH_SHIFTS": 2 if wash_2shift else 1})
    REC_N = sizing.as_inputs(REC)
    REC_HCAP = combo_rec(REC_COMBO, {**D, "standard": STD_AS, "DEPTH_M": depth, "DEADLINE_MONTHS": deadline,
                                     "WASH_SHIFTS": 2 if wash_2shift else 1},
                         {**P_DEF, "HAUL_DAY_CAP_T": P_DEF["HAUL_DAY_CAP_SENS_T"]}) if REC["used"]["haul"] else None
    _mo = f"약 {REC['months']:,.0f}개월" if np.isfinite(REC["months"]) else "상한 초과"
    keep("sb_wash", min(REC_N["wash"], sizing.plant_max(mp)), rec=True)
    keep("sb_haul", REC_N["haul"], rec=True)
    keep("sb_stab", REC_N["stab"], rec=True)
    _show_fleet = PG in SB_FLEET
    if _show_fleet:
        cap(show=f"추천 {sizing.text(REC)}" + ("" if REC["attainable"] else f" · {_mo}, 기한 불가"),
            text=f"추천: {sizing.text(REC)} (기한 {deadline}개월, 물량 ÷ 속도 어림 · 보정 ×{REC['margin']:g}"
            f"{', 가장 늦게 끝나는 공정 ' + sizing.LABEL[REC['binding']] if REC['binding'] else ''}){rec_note(REC)}. "
            f"조합 {' / '.join(f'{k}:{v}' for k, v in REC_COMBO.items())} 기준 · 아래 입력의 기본값(직접 바꾸면 그 값이 "
            "유지되고, 안 바꾸면 기한·조합이 바뀔 때 추천값을 따라감). 하루 반출량은 반출 장비 능력까지만 본다(반출 상한은 "
            "출처가 없어 뺌)."
            + (f" 세척 플랜트는 한 현장에서 동시에 돌린 문헌 사례 최대 {sizing.plant_max(mp)}기(런던 올림픽 공원 2010)까지만 "
               "둔다(장항 매입구역·도쿄 도요스는 3기, 도요스는 24시간 가동)." if REC["used"]["wash"] else "")
            + (f" 민감도: 하루 반출 상한 {P_DEF['HAUL_DAY_CAP_SENS_T']:,.0f} t(출처 없는 가정)을 두면 "
               + ("추천이 같다." if REC_HCAP["counts"] == REC["counts"] and REC_HCAP["attainable"] == REC["attainable"]
                  else f"{sizing.text(REC_HCAP)}{rec_note(REC_HCAP) or ', 기한 가능'}.") if REC_HCAP else ""))
        st.number_input("세척 플랜트 (기)", 1, sizing.plant_max(mp), key="sb_wash",
                        help=f"1기 처리 속도 {mp.loc['WASH_RATE', 'low']:g}~{mp.loc['WASH_RATE', 'high']:g} short ton/hr "
                             f"(약 {mp.loc['WASH_RATE', 'low'] * ST_T:.0f}~{mp.loc['WASH_RATE', 'high'] * ST_T:.0f} t/hr, "
                             "FRTR 비용모델·상용 플랜트 사양). 장항 매입구역 3공구 실적은 시간당 평균 "
                             f"{ACT['JH_B_RATE_M3H']:g} m³(약 {ACT['JH_B_RATE_M3H'] * D['SOIL_BD']:.0f} t, 범위 하한 근처, "
                             "하루 가동 시간 [미확인], 기사). 사례 대수: 장항 매입구역·도쿄 도요스 3기, 런던 2010 "
                             f"{sizing.plant_max(mp)}기(입력 최댓값). 대형 현장 사례는 3~{sizing.plant_max(mp)}기. "
                             "기본값은 위 추천값")
        st.number_input("굴착·반출 (조)", 1, 30, key="sb_haul",
                        help=f"1조 {D['DISP_RATE_T_HR']:g} t/hr (출처 없는 가정값). 하루 반출 사례: 용산 정비창은 "
                             "1년간 매일 25 t 트럭 100대 이상을 실어야 하는 양이었지만 실제로는 하루 10대 안팎에 그친 "
                             "경우가 많았다(대한경제 2021). 조를 늘린 만큼 반출처리시설이 받아 줄지는 [미확인]이라, "
                             "어떤 값을 넣어도 근거가 없다. 기본값은 위 추천 반출 조 수")
        st.number_input("안정화 (조)", 1, 30, key="sb_stab",
                        help=f"1조 {mp.loc['STAB_RATE', 'low']:g}~{mp.loc['STAB_RATE', 'high']:g} t/hr "
                             "(FRTR 원위치 얕은 혼합, 속도는 근거 있음). 한 현장에 몇 조를 투입했는지 사례는 [미확인]. "
                             "기본값은 위 추천값 (안정화 구역이 없으면 1)")
    wash_units, disp_units, stab_units = (int(st.session_state[k]) for k in ("sb_wash", "sb_haul", "sb_stab"))
    keep("sb_runs", 2000)
    keep("sb_loss", 0.1)
    if PG in SB_RUNS or PG in SB_BID:
        sb_head("계산", "③ 화면" if PG in SB_RUNS and PG not in SB_BID else "⑤ 입찰가")
        if PG in SB_RUNS:
            st.select_slider("반복 횟수", [500, 1000, 2000, 4000], key="sb_runs",
                             help="효율·단가를 문헌 범위에서 뽑아 반복 계산하는 횟수. 많을수록 분포가 안정되고 느려진다")
        if PG in SB_BID:
            st.select_slider("허용 손실 확률", [0.05, 0.1, 0.2, 0.3], key="sb_loss", format_func=lambda x: f"{x:.0%}",
                             help="입찰가 참고선: 이 확률로 손해를 보는 입찰가를 ⑤ 화면에 표시한다")
    n_mc, loss_target = int(st.session_state["sb_runs"]), float(st.session_state["sb_loss"])
    bms = basemaps()
    keep("sb_bm", list(bms)[0])
    if PG in SB_MAP:
        sb_head("지도")
        st.selectbox("배경 영상", list(bms), key="sb_bm")
    texture, bm_credit = bms[st.session_state["sb_bm"]]

OPTS = {**D, "standard": STD_AS, "DEPTH_M": depth, "DEADLINE_MONTHS": deadline, "WASH_UNITS": wash_units,
        "WASH_SHIFTS": 2 if wash_2shift else 1,
        "DISP_UNITS": disp_units, "STAB_UNITS": stab_units, "RISK_BASED_OK": int(risk_ok), "OFFSITE_OK": int(offsite_ok), "COST_BASIS": basis,
        "EXCL_COVER": int(excl_cover)}
conc = conc_as(conc_src)
IS_MOCK_MAP = conc_src == "mock"
MAP_NOTE = "가상 시료" if IS_MOCK_MAP else "추정 지도"
zones = zones_for(conc_src, depth, int(excl_cover))
COVER_OUT = cover_split(conc_src)[1]           # 기준 초과 칸 중 시가지·수면 면적 (ha)
ZMAP = {z.zone_id: z for z in zones}
ACTIVE = [z for z in zones if z.volume_m3 > 0]     # 지도에 따라 빈 구역이 생길 수 있다
ZCOLOR = {"Z1": "#fbbf24", "Z2": "#f472b6", "Z3": "#fb7185"}
total_v = sum(z.volume_m3 for z in zones)
total_a = sum(z.area_ha for z in zones)
# ① 추천 계획을 모든 화면의 기본 계획으로 쓴다 (2026-12-07). 계산 조건에서 사이드바 장비 수는 뺀다(추천이 장비를 정한다)
PLAN_OPTS = {**OPTS, **{k: D[k] for k in FLEET_KEYS}}
PLAN_METHODS = tuple(m for m in eff.METHODS if m != "F" or offsite_ok)    # 반출정화 사유가 없으면 반출(F) 배정은 탐색에서 뺀다
PLAN_DKEY = (tuple(sorted(PLAN_OPTS.items())), depth, conc_src, PLAN_METHODS, dc.MAX_UNITS)
PLAN_METHODS_TXT = ("·".join(eff.METHODS[m].split(" (")[0] for m in PLAN_METHODS)
                    + ("" if offsite_ok else " (반출처리는 법정 반출 사유가 없어 제외, 사이드바)"))


@st.cache_data(show_spinner="모든 공법 조합을 계산하는 중…")
def comparison(opts_items: tuple, p_items: tuple, depth_m: float, n: int, src: str):
    """④ 조합 비교: 조합마다 그 조합의 추천 장비 수로 계산 (lib/sizing.py). 사이드바 장비 수는 쓰지 않는다."""
    zs = zones_for(src, depth_m, int(dict(opts_items).get("EXCL_COVER", 0)))
    return sizing.compare(zs, mp, costs, general, dict(opts_items), dict(p_items), n=n)


def run(combo: dict, n: int):
    return est.simulate(zones, combo, mp, costs, general, OPTS, n=n)


DC_VER = Path(dc.__file__).stat().st_mtime


@st.cache_data(show_spinner="모든 공법 배정과 장비 규모를 계산하는 중…", max_entries=16)
def decision_table(opts_items: tuple, depth_m: float, src: str, methods: tuple, max_units: int, fastest: bool, n: int,
                   code_ver: float = 0.0):
    """① 화면(최적 공정): 구역 × 공법 배정을 모두 계산하고(완전 탐색), 배정마다 기한을 맞추는 장비 수를 정한다 (lib/decision.py).
    code_ver = lib/decision.py 수정 시각. 계산 코드가 바뀌면 예전 캐시(열이 다른 표)를 쓰지 않게 한다."""
    zs = zones_for(src, depth_m, int(dict(opts_items).get("EXCL_COVER", 0)))   # 사이드바 '시가지·수면 빼기'를 따른다
    return dc.evaluate_all(zs, mp, costs, general, dict(opts_items), methods=methods, n=n, max_units=max_units,
                           fastest=fastest)


@st.cache_data(show_spinner="하루 단위 공정을 계산하는 중…", max_entries=32)
def dyn_summary(combo_items: tuple, opts_items: tuple, src: str, depth_m: float, n: int, p_over: tuple = ()):
    """①·④·⑤ 화면용 동적 계산: ②과 같은 시뮬레이터를 공정 계수 기본값(process_params.csv, p_over로 굴착·되메움 조 수 등을
    덮어씀)으로 돌려 준공·원가 분포만 남긴다. fleet_p50 = 계획 간 차액(기한 대비 공기 차이 간접비 + 장비 유휴비, 일반관리비 포함)
    중앙값(lib/fleet.py, ④ 비교용)."""
    o = dict(opts_items)
    p = {**ps.load_params(), **dict(p_over)}
    zs = zones_for(src, depth_m, int(dict(opts_items).get("EXCL_COVER", 0)))
    u = ps.build_units(zs, dict(combo_items), lats, lons, STD_AS, depth_m, o["SOIL_BD"], plume.stack_janghang(),
                       "zone_asc")
    if u.n == 0:
        return None
    res = ps.simulate(u, o, mp, costs, general, p, ps.load_weather(), n_runs=n, basis=o["COST_BASIS"])
    out = ps.schedule_summary(res, o["DEADLINE_MONTHS"])
    tc = fleet_mod.time_costs(res, o, p, fleet_mod.load_params())
    out["fleet_p50"] = float(np.median(tc["extra"]))
    out["extra"] = tc["extra"]                                              # 회차별 장비 유휴비 (지체상금은 계약금액에 따라 화면에서)
    out["cost_fleet_p50"] = ps.pq(res["cost"] + tc["extra"], .5)           # 원가 미정 회차가 그 순위면 inf
    return out


def _plan_text(r, zcols) -> str:
    used = {r[z] for z in zcols}
    parts = []
    if "D" in used:
        parts.append(f"세척 {int(r['WASH_UNITS'])}기")
    if used & {"D", "F"}:
        parts.append(f"반출 {int(r['DISP_UNITS'])}조")
    if "B" in used:
        parts.append(f"안정화 {int(r['STAB_UNITS'])}조")
    return " · ".join(parts) or "장비 없음"


TOP_K = 3              # 1단계(빠른 어림)에서 고른 뒤 하루 단위로 다시 계산할 상위 후보 수 (시간 때문에 소수만)
OPT_STEPS = 30          # 장비 계획 최적화 걸음 상한. 1단계 장비에서 사례 최대 장비까지 갈 수 있게 (예전 12에서는 중간에 멈춤)


M_SHORT = {"D": "세척", "F": "반출", "B": "안정화", "C": "고사리"}


def cand_table(rec: dict, zones_: list) -> pd.DataFrame:
    """하루 단위로 다시 계산한 후보 (recommend의 dyn): 1위 = ① 추천·비교 카드와 같은 계획. 동적 값만."""
    d = rec["dyn"]
    zc = [z.zone_id for z in zones_ if z.volume_m3 > 0]
    zn = {z.zone_id: z.name.split(" · ")[0] for z in zones_}
    fq = lambda v, f: f.format(v) if np.isfinite(v) else "상한 초과"
    return pd.DataFrame({
        "순위": d["2단계 순위"],
        "공정": [" · ".join(f"{zn[z]} {M_SHORT[r[z]]}" for z in zc) for _, r in d.iterrows()],
        "장비": d["최종 장비"],
        "드는 돈(억)": [fq(v, "{:,.0f}") if np.isfinite(v) else "미정" for v in d["최종 원가(억)"]],
        "끝나는 시점(개월)": [fq(v, "{:,.0f}") for v in d["최종 P80"]],
        "기한 안 준공": [f"{v:.0%}" for v in d["최종 기한 준수"]],
        "기준 달성": [f"{v:.0%}" for v in d["달성 확률(1단계)"]],      # 세척 효율 범위로 본 정화 기준 달성 확률 (비용 순위에 쓰임)
        "내보내는 흙": [f"{v:.0%}" if np.isfinite(v) else "–" for v in d["내보내는 흙"]],
        "탄소(만 t)": [f"{v / 1e4:,.1f}" for v in d["_co2"]],
    })


# ---------------- 표 대신 쓰는 부품 (2026-12-08): ①처럼 구역은 색, 공법·장비는 이모지로 ----------------
M_ICON = {"D": "🧪", "F": "🚛", "B": "🧱", "C": "🌿"}
EQ_ICON = {"세척": "🧪", "굴착": "⛏️", "반출": "🚛", "안정화": "🧱", "되메움": "🚜", "2교대": "🌙"}


def zchip(zid: str, text: str) -> str:
    """구역 색 칩 (① 구역 목록과 같은 색)."""
    c = ZCOLOR.get(zid, "#9ca3af")
    return f'<span class="zchip" style="background:{c}2e;border-color:{c}a6">{text}</span>'


def plan_chips(combo: dict) -> str:
    """구역별 공법 = 구역 색 칩 + 공법 이모지. combo = {구역: 공법 코드}."""
    return "".join(zchip(z, f"{ZMAP[z].name.split(' · ')[0]} {M_ICON[m]} {M_SHORT[m]}") for z, m in combo.items() if z in ZMAP)


def eq_icons(text: str) -> str:
    """'세척 5기 · 굴착 7조 …' 앞에 장비 이모지를 붙인다."""
    out = []
    for seg in str(text).split(" · "):
        ic = next((v for k, v in EQ_ICON.items() if seg.startswith(k)), "")
        out.append(f"{ic} {_hx.escape(seg)}".strip())
    return " · ".join(out)


def mcell(value: str, unit: str, label: str, tone: str = "") -> str:
    """수치 칸: 큰 숫자 + 단위, 아래 이름. tone = ok(초록)·warn(빨강)."""
    return f'<div class="met {tone}"><b>{value}<small>{unit}</small></b><span>{label}</span></div>'


def bar_table(df: pd.DataFrame, bars: dict, fmt: dict | None = None, raw: tuple = (), na: str = "–") -> str:
    """막대가 든 표: bars = {열: 'low'|'high'|''}. 그 열의 칸 뒤에 막대를 깔고, 'low'면 가장 작은 값,
    'high'면 가장 큰 값을 초록으로 표시한다. 막대 길이: ''는 0부터 값 크기, 'low'·'high'는 후보끼리 비교라 가장 작은 값
    ~ 가장 큰 값을 12~100%로 (값이 비슷해도 차이가 보이게, 숫자는 그대로 적는다). raw = HTML을 그대로 넣을 열."""
    fmt = fmt or {}
    stat = {}
    for c, b in bars.items():
        v = pd.to_numeric(df[c], errors="coerce").to_numpy(float)
        f = v[np.isfinite(v)]
        stat[c] = (float(np.abs(f).max()) if len(f) else 0.0,
                   (float(f.min()) if b == "low" else float(f.max())) if len(f) > 1 and b else None,
                   (float(f.min()), float(f.max())) if len(f) > 1 and b else None)
    head = "".join(f"<th>{_hx.escape(str(c))}</th>" for c in df.columns)
    body = []
    for _, r in df.iterrows():
        tds = []
        for c in df.columns:
            v = r[c]
            if c in bars:
                x = pd.to_numeric(v, errors="coerce")
                if pd.isna(x) or not np.isfinite(x):
                    tds.append(f'<td class="bc"><div class="cb"><span>{na}</span></div></td>')
                    continue
                mx, best, rng_ = stat[c]
                best_cls = " best" if best is not None and x == best else ""
                if rng_ is not None and rng_[1] > rng_[0]:
                    w = 12 + 88 * (x - rng_[0]) / (rng_[1] - rng_[0])
                else:
                    w = abs(x) / mx * 100 if mx > 0 else 0
                tds.append(f'<td class="bc"><div class="cb{best_cls}"><i style="width:{w:.0f}%">'
                           f'</i><span>{fmt.get(c, "{:,.0f}").format(x)}</span></div></td>')
            elif c in raw:
                tds.append(f"<td>{v}</td>")
            else:
                tds.append(f"<td>{'' if not isinstance(v, str) and pd.isna(v) else _hx.escape(str(v))}</td>")
        body.append("<tr>" + "".join(tds) + "</tr>")
    return f'<div class="dtab bt"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def cand_cards(rec: dict, zones_: list) -> str:
    """하루 단위로 다시 계산한 후보 (cand_table과 같은 값)를 카드로: 순위(★ = 추천), 구역 색 칩 + 공법 이모지, 장비, 수치 6개."""
    d = rec["dyn"]
    zc = [z.zone_id for z in zones_ if z.volume_m3 > 0]
    tgt = rec.get("target", float("nan"))
    out = []
    for _, r in d.iterrows():
        rk = int(r["2단계 순위"])
        cost, p80, ot, off, co2 = (float(r[k]) for k in ("최종 원가(억)", "최종 P80", "최종 기한 준수", "내보내는 흙", "_co2"))
        mets = "".join([
            mcell(f"{cost:,.0f}" if np.isfinite(cost) else "미정", "억" if np.isfinite(cost) else "", "드는 돈"),
            mcell(f"{p80:,.0f}" if np.isfinite(p80) else "상한 초과", "개월" if np.isfinite(p80) else "", "끝나는 시점",
                "warn" if not np.isfinite(p80) or p80 > deadline else "ok"),
            mcell(f"{ot:.0%}", "", "기한 안 준공", ("ok" if ot >= tgt else "warn") if np.isfinite(tgt) else ""),
            mcell(f"{float(r['달성 확률(1단계)']):.0%}", "", "기준 달성"),
            mcell(f"{off:.0%}" if np.isfinite(off) else "–", "", "내보내는 흙"),
            mcell(f"{co2 / 1e4:,.1f}" if np.isfinite(co2) else "–", "만 t" if np.isfinite(co2) else "", "탄소"),
        ])
        out.append(f'<div class="cand{" on" if rk == 1 else ""}"><div class="rk">{"★" if rk == 1 else rk}</div>'
                   f'<div><div>{plan_chips({z: r[z] for z in zc})}</div><div class="eq">{eq_icons(r["최종 장비"])}</div></div>'
                   f'<div class="mets">{mets}</div></div>')
    return '<div class="cands">' + "".join(out) + "</div>"


def _fleet_text(plan: dict, used: set) -> str:
    """3단계 장비 계획 (쓰는 공법의 장비만)."""
    out = []
    if "D" in used:
        out.append(f"세척 {int(plan['wash'])}기" + (" 2교대" if int(plan["shift"]) >= 2 else ""))
    if used & {"D", "F"} or "B" in used:
        out += [f"굴착 {int(plan['exc'])}조", f"반출 {int(plan['haul'])}조"]
    if "B" in used:
        out.append(f"안정화 {int(plan['stab'])}조")
    out.append(f"되메움 {int(plan['backfill'])}조")
    return " · ".join(out)


def recommend(mode: str, dkey: tuple) -> dict:
    """① 최적 공정 추천 (모드 하나): 1단계 배정 전부 → 상위 3개 하루 단위 재계산(2단계) → 장비 계획 최적화(3단계).

    위쪽 추천과 '다른 방법과 비교' 카드가 같은 값을 쓰도록 한 곳에서 계산한다. 단계마다 캐시된 함수
    (decision_table·dyn_summary·opt_run)를 쓰므로 같은 조건으로 다시 부르면 바로 나온다.
    반환: win(2단계 1등 배정), dyn(2단계 표), plan(3단계 장비 계획 값), mcell(목표 충족), target, front, n_evaluated, used_min.
    """
    opts_items, depth_m, src = dkey[0], dkey[1], dkey[2]
    O = dict(opts_items)
    zs = zones_for(src, depth_m, int(O.get("EXCL_COVER", 0)))
    zcols = [z.zone_id for z in zs if z.volume_m3 > 0]
    P = ps.load_params()
    df1 = decision_table(*dkey, dc.MODES[mode]["fastest"], 600, DC_VER)
    dfast = None
    if not dc.MODES[mode]["fastest"]:          # 거르기의 기한 판정은 장비 상한 기준 (장비 수는 2·3단계에서 다시 정함)
        dfast = decision_table(*dkey, True, 600, DC_VER)
        df1 = dc.with_fastest_feasibility(df1, dfast)
        dfast = dfast.set_index("배정")
    ranked, used_min = dc.choose(df1, mode)
    rows = []
    for _, r in ranked[ranked["feasible"]].head(TOP_K).iterrows():
        combo_r = {z: r[z] for z in zcols}
        o2 = {**O, **{k: int(r[k]) for k in dc.UNIT_KEYS.values()}}
        sup = dc.support_crews(zs, combo_r, mp, o2, P, r["months_p90"])   # 날씨·보정 반영 (lib/sizing.py)
        dy = dyn_summary(tuple(sorted(combo_r.items())), tuple(sorted(o2.items())), src, depth_m, 150,
                         tuple(sorted(sup.items())))
        if dy is None:
            continue
        rows.append({"배정": r["배정"], "장비(1단계)": _plan_text(r, zcols) + f" · 굴착 {sup['EXC_UNITS']}조 · 되메움 "
                                                                         f"{sup['BACKFILL_UNITS']}조",
                     "정적 원가(억)": r["cost_p50"] / 1e8, "동적 원가(억)": dy["cost_p50"] / 1e8,
                     "정적 공기 P90": r["months_p90"],
                     "동적 공기 P90": dy["months_p90"] if np.isfinite(dy["months_p90"]) else np.inf,
                     "동적 기한 준수": dy["on_time"], "달성 확률(1단계)": r["success"],
                     "_vol": r["volume_m3"], "_policy": r["policy_score"], **combo_r,
                     **{k: int(r[k]) for k in dc.UNIT_KEYS.values()}, **sup})
    dyn = pd.DataFrame(rows)
    target = max(used_min, 0.5)
    # 2·3단계: 후보마다 장비 계획을 최적화한 '최종 계획'으로 비교한다. 1단계 장비 그대로 기한을 판정하면, 장비를 늘리면
    # 기한을 맞추는 배정(예: 구역 3 세척)이 미리 떨어진다 (2026-12-07 수정). 장비를 늘리는 걸음은 lib/optimize.py와 같다.
    finals = []
    for _, d in dyn.iterrows():
        start = {"wash": int(d["WASH_UNITS"]), "shift": int(O.get("WASH_SHIFTS", 1)), "exc": int(d["EXC_UNITS"]),
                 "haul": int(d["DISP_UNITS"]), "backfill": int(d["BACKFILL_UNITS"]), "stab": int(d["STAB_UNITS"])}
        bid = d["동적 원가(억)"] if np.isfinite(d["동적 원가(억)"]) else d["정적 원가(억)"]     # 지체상금 계산용 계약금액
        args = (tuple(sorted({z: d[z] for z in zcols}.items())), "zone_asc", tuple(sorted(P.items())),
                opts_items, src, depth_m, tuple(sorted(start.items())), float(bid) * 1.1 * 1e8, target, 40, 150, OPT_STEPS)
        runs = [(args, opt_run(*args))]
        if dfast is not None and d["배정"] in dfast.index:
            # 출발점 두 곳 (2026-12-07): 최소 장비에서만 하나씩 늘리면, 한 대씩으로는 넘지 못하는 지점(예: 안정화 실패 회차가 만드는
            # 꼬리)에서 멈춘다. 장비 상한 표의 장비에서도 출발해 두 결과의 앞면을 합친 뒤 고른다.
            f_ = dfast.loc[d["배정"]]
            of = {**O, **{k: int(f_[k]) for k in dc.UNIT_KEYS.values()}}
            supf = dc.support_crews(zs, {z: d[z] for z in zcols}, mp, of, P, f_["months_p90"])
            start2 = {"wash": int(f_["WASH_UNITS"]), "shift": int(O.get("WASH_SHIFTS", 1)), "exc": int(supf["EXC_UNITS"]),
                      "haul": int(f_["DISP_UNITS"]), "backfill": int(supf["BACKFILL_UNITS"]), "stab": int(f_["STAB_UNITS"])}
            if start2 != start:
                args2 = args[:6] + (tuple(sorted(start2.items())),) + args[7:]
                runs.append((args2, opt_run(*args2)))
        front = (pd.concat([o["front"] for _, o in runs], ignore_index=True)
                 .drop_duplicates(subset=list(opt_mod.KEYS)).sort_values("cost_p50").reset_index(drop=True))
        plan, met = dc.pick_plan(front, mode, target)
        src_args = next((a for a, o in runs if ((o["front"][list(opt_mod.KEYS)] == pd.Series({k: plan[k] for k in opt_mod.KEYS}))
                                                  .all(axis=1)).any()), runs[0][0])
        finals.append({"plan": plan, "met": met, "front": front, "n_evaluated": sum(o["n_evaluated"] for _, o in runs),
                       "args": src_args})
    dyn["최종 원가(억)"] = [f["plan"]["cost_p50"] / 1e8 for f in finals]
    dyn["최종 P80"] = [f["plan"]["months_p80"] for f in finals]
    dyn["최종 기한 준수"] = [f["plan"]["on_time"] for f in finals]
    dyn["_co2"] = [f["plan"]["co2_p50"] for f in finals]
    dyn["내보내는 흙"] = [f["plan"].get("offsite_p50", np.nan) for f in finals]
    dyn["최종 장비"] = [_fleet_text(f["plan"], {d[z] for z in zcols}) for f, (_, d) in zip(finals, dyn.iterrows())]
    dyn["_ok"] = [bool(f["met"]) and np.isfinite(f["plan"]["cost_p50"]) for f in finals]
    dyn["_unit"] = dyn["최종 원가(억)"] * 1e8 / (dyn["_vol"] * dyn["달성 확률(1단계)"].clip(lower=1e-9))
    dyn["_i"] = range(len(dyn))
    sort = {"cost": (["_ok", "_unit"], [False, True]), "time": (["_ok", "최종 P80", "최종 원가(억)"], [False, True, True]),
            "policy": (["_ok", "_policy", "_co2"], [False, False, True])}[mode]
    dyn = dyn.sort_values(by=sort[0], ascending=sort[1]).reset_index(drop=True)
    dyn.insert(0, "2단계 순위", range(1, len(dyn) + 1))
    win = dyn.iloc[0]
    fin = finals[int(win["_i"])]
    return {"win": win, "dyn": dyn, "plan": fin["plan"], "met": fin["met"], "target": target, "front": fin["front"],
            "n_evaluated": sum(f["n_evaluated"] for f in finals), "used_min": used_min, "ranked": ranked,
            "opt_args": fin["args"]}


def plan_opts(eq: dict) -> tuple[dict, dict]:
    """장비 계획 → (일반 계수, 공정 계수 덮어쓰기: 굴착·되메움 조)."""
    o = {**PLAN_OPTS, "WASH_UNITS": int(eq["wash"]), "WASH_SHIFTS": int(eq["shift"]), "DISP_UNITS": int(eq["haul"]),
         "STAB_UNITS": int(eq["stab"])}
    return o, {"EXC_UNITS": int(eq["exc"]), "BACKFILL_UNITS": int(eq["backfill"])}


def rec_plan(combo: dict | None = None) -> dict | None:
    """②~⑦의 기본 계획 = ① 최적 공정의 추천(지금 고른 기준). 다른 공법 조합을 고르면 그 조합의 장비도 같은 방법(3단계)으로
    최적화한다. 반환: mode, combo, eq(장비 계획), plan(평가값), front, opt_args, is_rec."""
    mode = st.session_state.get("plan_mode", "cost")
    with st.spinner("① 추천 공정과 장비 계획을 계산하는 중… (처음 한 번, 1~3분)"):
        R = recommend(mode, PLAN_DKEY)
    zc = [z.zone_id for z in ACTIVE]
    rc = {z: R["win"][z] for z in zc}
    if combo is None or {z: combo.get(z) for z in zc} == rc:
        combo, plan, front, args = rc, R["plan"], R["front"], R["opt_args"]
    else:
        combo = {z: combo[z] for z in zc}
        rs = sizing.as_inputs(combo_rec(combo, PLAN_OPTS))                # 출발점 = 빠른 어림의 추천 장비
        start = {"wash": rs["wash"], "shift": int(PLAN_OPTS.get("WASH_SHIFTS", 1)), "exc": rs["exc"], "haul": rs["haul"],
                 "backfill": rs["backfill"], "stab": rs["stab"]}
        bid = float(np.nanmedian(est.simulate(zones, combo, mp, costs, general, PLAN_OPTS, n=500)["cost"])) * 1.1
        args = (tuple(sorted(combo.items())), "zone_asc", tuple(sorted(ps.load_params().items())),
                tuple(sorted(PLAN_OPTS.items())), conc_src, depth, tuple(sorted(start.items())), bid, dc.MIN_SUCCESS,
                40, 150, OPT_STEPS)
        with st.spinner("이 공법 조합의 장비 계획을 맞추는 중… (처음 한 번, 1분 안팎)"):
            out = opt_run(*args)
        if not out:
            return None
        plan, front = dc.pick_plan(out["front"], mode, dc.MIN_SUCCESS)[0], out["front"]
    eq = {k: int(plan[k]) for k in opt_mod.KEYS}
    return {"mode": mode, "combo": combo, "eq": eq, "plan": plan, "front": front, "opt_args": args, "is_rec": combo == rc}


@st.cache_resource(show_spinner="하루 단위 공정을 계산하는 중…", max_entries=6)
def process_run(combo_items: tuple, order: str, p_items: tuple, opts_items: tuple, n: int, src: str, depth_m: float):
    """공정 시뮬레이션 (lib/process_sim.py). 결과가 커서 복사 없이 보관한다(cache_resource, 읽기만 함)."""
    o = dict(opts_items)
    zs = zones_for(src, depth_m, int(dict(opts_items).get("EXCL_COVER", 0)))
    u = ps.build_units(zs, dict(combo_items), lats, lons, STD_AS, depth_m, o["SOIL_BD"], plume.stack_janghang(), order,
                       elev=elev, wind_to=WIND_TO)
    if u.n == 0:
        return None
    res = ps.simulate(u, o, mp, costs, general, dict(p_items), ps.load_weather(), n_runs=n, basis=o["COST_BASIS"])
    res["areas"] = ps.area_curves(res)
    res["q"] = {k: ps.daily_quantiles(res, k) for k in ("stock", "queue", "vpile", "cost")}
    return res


@st.cache_resource(show_spinner="굴착 순서마다 공정을 계산하는 중… (10초 안팎)", max_entries=4)
def order_compare(combo_items: tuple, p_items: tuple, opts_items: tuple, src: str, depth_m: float, n: int = 100):
    """⑥ 화면: 굴착 순서마다 같은 난수로 공정 시뮬레이션을 돌려 지표를 비교한다 (lib/process_plan.order_metrics)."""
    o, p = dict(opts_items), dict(p_items)
    zs = zones_for(src, depth_m, int(o.get("EXCL_COVER", 0)))
    org = plume.stack_janghang()
    base_u = ps.build_units(zs, dict(combo_items), lats, lons, STD_AS, depth_m, o["SOIL_BD"], org, "zone_asc",
                            elev=elev, wind_to=WIND_TO)
    if base_u.n == 0:
        return None
    down = pplan.downstream_pairs(base_u, elev, CELL_M)
    wind = pplan.wind_pairs(base_u, org, plume.load_rose("janghang"))
    rows, paths = [], {}
    for k in ps.ORDERS:
        u = ps.build_units(zs, dict(combo_items), lats, lons, STD_AS, depth_m, o["SOIL_BD"], org, k, elev=elev,
                           wind_to=WIND_TO)
        r = ps.simulate(u, o, mp, costs, general, p, ps.load_weather(), n_runs=n, basis=o["COST_BASIS"])
        rows.append({"order": k, **pplan.order_metrics(r, org, down, wind, STD_AS)})
        paths[k] = pplan.path_lonlat(u)
    return pd.DataFrame(rows), paths


@st.cache_data(show_spinner="장비를 하나 더 둔 계획을 계산하는 중…", max_entries=32)
def stage_whatif(combo_items: tuple, order: str, p_items: tuple, opts_items: tuple, src: str, depth_m: float,
                 change: str, bid_won: float, n: int = 100) -> dict:
    """⑥ 화면: 지금 계획(change='')과 장비 하나만 늘린 계획을 같은 난수로 계산 (lib/optimize.evaluate).
    change = 'wash'·'exc'·'haul'·'backfill'·'stab' (+1) 또는 'shift' (2교대)."""
    o, p = dict(opts_items), dict(p_items)
    zs = zones_for(src, depth_m, int(o.get("EXCL_COVER", 0)))
    u = ps.build_units(zs, dict(combo_items), lats, lons, STD_AS, depth_m, o["SOIL_BD"], plume.stack_janghang(), order,
                       elev=elev, wind_to=WIND_TO)
    plan = {"wash": int(o["WASH_UNITS"]), "shift": int(o.get("WASH_SHIFTS", 1)), "exc": int(p["EXC_UNITS"]),
            "haul": int(o["DISP_UNITS"]), "backfill": int(p["BACKFILL_UNITS"]), "stab": int(o["STAB_UNITS"])}
    if change == "shift":
        plan["shift"] = 2
    elif change:
        plan[change] += 1
    return opt_mod.evaluate(plan, u, o, p, mp, costs, general, ps.load_weather(), n, bid_won, fleet_mod.load_params(),
                            en_mod.load_params(), en_mod.load_tariff())


@st.cache_data
def construction_steps() -> pd.DataFrame:
    return pd.read_csv(est.DATA / "construction_steps.csv").fillna("")


@st.cache_data
def source_titles() -> dict:
    s = pd.read_csv(Path(__file__).resolve().parent / "verify" / "sources.csv")
    return {r.source_id: f"{r.publisher} ({r.published_on}). {r.title}" for r in s.itertuples()}


PAGE_KEYS = ["home", "sim", "method", "combo", "cost", "caution", "result", "evidence"]
PAGES = ["① 정화 대상·최적 공정", "② 상세 시뮬레이션", "③ 공법별 기준 달성", "④ 조합 비교", "⑤ 원가·공기·입찰가",
         "⑥ 공정 중 주의사항", "⑦ 정화 결과", "⑧ 근거·가정"]
assert len(PAGES) == N_PAGES       # 화면 번호는 사이드바 위에서 먼저 정했다 (PG)
NAV = ["정화 대상·최적 공정", "상세 시뮬레이션","공법 효과", "조합 비교", "원가·입찰", "공정 중 주의사항", "정화 결과", "근거"]
NAV_ICON = [":material/target:", ":material/calendar_month:", ":material/science:", ":material/account_tree:",
            ":material/payments:", ":material/warning:", ":material/eco:", ":material/verified_user:"]


def go_page(i: int):
    """☰ 목록에서 화면을 고르면: 화면 번호를 바꾸고 주소(?page=)도 맞춘다 (새로고침·공유해도 같은 화면)."""
    st.session_state["page_i"] = i
    st.query_params["page"] = str(i)


page_i = st.session_state["page_i"]
page = PAGES[page_i]
# 메뉴: 왼쪽에 지금 화면 이름, 오른쪽 ☰. 목록은 늘 그려 두고 CSS로 숨겼다가 ☰에 마우스를 올리면(또는 눌러 초점이 가면)
# 부드럽게 펼친다 (lib/ui.py의 .st-key-navpanel). 열림 상태를 session_state에 두지 않아 '한 번만 열리는' 문제가 없다
st.markdown('<div class="apptitle"><div class="at1">장항제련소 오염토 정화 의사결정 대시보드</div>'
            '<div class="at2">오염 지도에서 정화 대상을 정하고, 공법·장비·굴착 순서를 바꿔 가며 공기·원가·위험을 '
            '하루 단위로 계산해 비교합니다</div></div>', unsafe_allow_html=True)
_nl, _nr = st.columns([1, 0.09], vertical_alignment="center")
_nl.markdown(f'<div class="navcur"><span class="nn">{page[0]}</span>{NAV[page_i]}</div>', unsafe_allow_html=True)
with _nr:
    st.button("", key="nav_toggle", icon=":material/menu:", use_container_width=True)
    with st.container(key="navpanel"):
        for _i, _name in enumerate(NAV):
            st.button(f"{PAGES[_i][0]}  {_name}", key=f"nav_{_i}", icon=NAV_ICON[_i], on_click=go_page, args=(_i,),
                      type="primary" if _i == page_i else "secondary", use_container_width=True)
# ---------------- 머리 (① 한 화면 대시보드에서는 숨김) ----------------
if page not in (PAGES[0], PAGES[6]):
    # 한 화면에 들어가게, 큰 배너 대신 한 줄짜리 머리 띠를 쓴다
    st.markdown(
        "<style>.block-container{padding-bottom:0}.rows{gap:7px}.row{padding:9px 13px}"
        ".stPlotlyChart{margin-top:-4px}div[data-testid='stDataFrame']{font-size:12.5px}"
        ".q{font-size:1.1rem;margin:4px 0 2px}.lead{font-size:.84rem;margin-bottom:7px}"
        "div[data-testid='stExpander']{margin-bottom:5px}"
        "div[data-testid='stVerticalBlock']{gap:.45rem}.tip{padding:8px 12px;font-size:.82rem;margin:4px 0}"
        "h3,h4{margin-bottom:.2rem}</style>"
        '<div class="strip">'
        f'<span class="s1">장항 정화 견적·입찰 검토</span>'
        f'<span class="s2"><b>{total_a:,.0f}</b> ha</span>'
        f'<span class="s2"><b>{total_v / 1e4:,.0f}</b>만 m³</span>'
        f'<span class="s2">우려기준 <b>{STD_AS:g}</b> mg/kg</span>'
        f'<span class="s2">기한 <b>{deadline}</b>개월</span>'
        f'<span class="s3">{MAP_NOTE} · 깊이 {depth:.2f} m</span></div>', unsafe_allow_html=True)
base_layers = [maps.terrain(texture, 0), raster.dim(lats, lons)]

# ---------------- 합친 화면의 본문 (함수로 두고 아래 화면에서 부른다) ----------------
def render_runoff():
    """유출수 경로 (공정 중 주의사항 화면의 탭)."""
    st.markdown(ui.heading("공사 중 이 지점에서 물이 새면 어디로 갈까? (제안서 부가 자료)",
                            "지도를 클릭하면 실제 지형(DEM)을 따라 가장 가파른 아래쪽으로 물길을 잇습니다. 다른 업체와 "
                            "차별화할 2차 오염 대비책 자료입니다."), unsafe_allow_html=True)

    @st.cache_resource
    def drainage():
        filled = hydro.fill(elev)
        d = hydro.flow_dir(filled, CELL_M)
        return d, hydro.accumulation(filled, d)

    d8, acc = drainage()
    ratio = conc / STD_AS
    sel = (st.session_state.get("runoff_map2") or {}).get("selection", {}).get("objects", {})
    picked = (sel.get("cells") or [None])[0]
    if picked:
        si, sj = int(picked["i"]), int(picked["j"])
    else:
        idx = np.argwhere(ZMAP["Z3"].mask)
        si, sj = (idx[len(idx) // 2] if len(idx) else (len(lats) // 2, len(lons) // 2))
    rep = hydro.path_report(hydro.trace(int(si), int(sj), d8, elev), lats, lons, elev, ratio, CELL_M)
    df = field.cells(lats, lons, ratio, lambda v: [0, 0, 0, 1], stride=3)
    df["label"] = [f"여기서 유출 시작 · 기준 대비 {v:.1f}배" for v in df["v"]]
    streams = [{"pos": [float(lons[j]), float(lats[i])]} for i in range(0, len(lats), 2) for j in range(0, len(lons), 2)
               if land[i, j] and acc[i, j] > 300]
    layers = list(base_layers) + [
        pdk.Layer("ScatterplotLayer", id="streams", data=streams, get_position="pos", get_radius=6,
                  radius_min_pixels=1, get_fill_color=[125, 211, 252, 150]),
        pdk.Layer("ScatterplotLayer", id="cells", data=df, get_position="pos", get_radius=CELL_M * 1.6,
                  get_fill_color=[0, 0, 0, 1], pickable=True),          # 클릭용 투명 점 (보이지 않지만 선택된다)
        pdk.Layer("PathLayer", id="runoff-glow", data=[{"path": rep["coords"]}], get_path="path",
                  get_color=[34, 211, 238, 90], width_min_pixels=16, cap_rounded=True, joint_rounded=True),
        pdk.Layer("PathLayer", id="runoff", data=[{"path": rep["coords"], "label": "예상 유출 경로"}], get_path="path",
                  get_color=[165, 243, 252, 255], width_min_pixels=5, cap_rounded=True, joint_rounded=True,
                  pickable=True),
        pdk.Layer("ScatterplotLayer", id="ends",
                  data=[{"pos": rep["coords"][0], "c": [250, 204, 21], "label": "유출 시작"},
                        {"pos": rep["end_lonlat"], "c": [34, 211, 238], "label": f"도착: {rep['end']}"}],
                  get_position="pos", get_fill_color="c", get_radius=14, radius_min_pixels=8, stroked=True,
                  get_line_color=[2, 6, 23], line_width_min_pixels=2, pickable=True)] + maps.landmarks()
    left, right = st.columns([4, 1.3])
    with left:
        start_lon, start_lat = rep["coords"][0]
        view = {**maps.VIEW_2D, "latitude": start_lat, "longitude": start_lon, "zoom": 15.3}   # 유출 시작점을 가운데에
        st.pydeck_chart(maps.deck(layers, view), on_select="rerun", selection_mode="single-object",
                        key="runoff_map2", height=440)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
    with right:
        st.markdown(ui.cards([("흐르는 거리", f"{rep['length_m']:,.0f}", "m", ""),
                              ("기준 초과 토양을 지나는 길이", f"{rep['exceed_m']:,.0f}", "m", ""),
                              ("도착", rep["end"].split("(")[0], "", rep["end"])], cols=1), unsafe_allow_html=True)
    cap("지형: AWS Terrain Tiles(SRTM 기반, 약 30 m 원해상도를 10 m로 재표본). 웅덩이를 메운 뒤 물길을 잇는 방식이라 "
               "실제로 물이 고이는 습지·저지대는 그대로 지나간다고 계산되는 한계가 있습니다(코드 리뷰 지적 사항).")



def render_recycle():
    """금속 재순환 (정화 결과 화면의 탭)."""
    import html as _html
    from lib import recycle as rc_mod

    def _tip(text: str) -> str:
        return f' title="{_html.escape(text, quote=True)}"'

    st.markdown("<style>.rows{gap:4px}.row{padding:5px 12px}.row .ic{width:30px;height:30px;min-width:30px;font-size:15px}"
                ".row .tt{font-size:14px}.row .ds{font-size:11.5px}.row .vl{font-size:15px}"
                ".row.kv{padding:6px 0}.kvbox{padding:2px 14px}.block-container{padding-bottom:0}"
                ".stPlotlyChart{margin-top:-6px}</style>"
                '<div class="t-eyebrow">흙 속 금속 재순환</div>'
                '<div class="t-title" style="font-size:21px;margin:2px 0 6px">흙 속 금속을 되찾으면 얼마가 될까요?</div>',
                unsafe_allow_html=True)
    MODE_KEYS = list(dc.MODES)
    labels = [dc.MODES[k]["label"] + " 공정" for k in MODE_KEYS]
    c1, c2 = st.columns([2.4, 1.6], vertical_alignment="center")
    with c1:
        pick = option_menu(None, labels, icons=["", "", ""], orientation="horizontal", key="rec_mode",
                           styles={"container": {"padding": "5px", "background-color": "#f9fafb", "border-radius": "8px", "border": "1px solid #e5e7eb"},
                                   "icon": {"display": "none"},
                                   "nav-link": {"font-size": "14px", "font-weight": "700", "padding": "8px 0", "color": "#6b7280",
                                                "border-radius": "6px", "--hover-color": "#f3f4f6"},
                                   "nav-link-selected": {"background": "#ffffff", "color": "#3b82f6", "box-shadow": "0 1px 2px rgba(0,0,0,.08)"}})
    rmode = MODE_KEYS[labels.index(pick)]
    rdkey = PLAN_DKEY
    with st.spinner("추천 공정을 계산하는 중… (처음 한 번, 1~3분)"):
        rtop = recommend(rmode, rdkey)["win"]          # ① 최적 공정의 최종 추천과 같은 배정 (1단계 1등이 아님)
    rcombo = {z.zone_id: rtop[z.zone_id] for z in ACTIVE}
    SHORTM = {"D": "🧪 세척", "F": "🚛 반출", "B": "🧱 안정화", "C": "🌿 고사리"}
    c2.markdown('<div class="t-meta" style="text-align:right">' + " · ".join(
        f"{ZMAP[z].name.split(' · ')[0]} {SHORTM[m]}" for z, m in rcombo.items()) + "</div>", unsafe_allow_html=True)

    rres = rc_mod.simulate(zones, rcombo, mp, OPTS, D["FX_KRW_PER_USD"], deadline / 12, n=2000)
    rsum = rc_mod.summary(rres)
    plan = rc_mod.best_plan(rsum)
    sell_txt = "·".join(plan["sell"]) if plan["sell"] else "없어요"
    if plan["sell"]:
        lo = rsum[rsum["name"].isin(plan["sell"])]["value_lo_eok"].sum()
        hi = rsum[rsum["name"].isin(plan["sell"])]["value_hi_eok"].sum()
        head = (f'<b>{sell_txt}</b>을 되찾으면 약 <b>{plan["total_eok"]:,.0f}억 원</b>어치예요 '
                f'<span style="font-size:14px;color:#6b7280">({lo:,.0f}~{hi:,.0f}억)</span>')
    else:
        head = "이 공정에서는 팔 만큼 되찾을 금속이 없어요"
    hold = (f'{"·".join(plan["hold"])}는 팔아도 남지 않아서 안전하게 묶어 두는 게 좋아요' if plan["hold"]
            else "되찾은 금속은 모두 팔 값어치가 있어요")
    st.markdown(f'<div class="t-sub" style="font-size:17px;margin-bottom:4px">{head}</div>'
                f'<div class="t-meta" style="margin-bottom:8px">{hold}</div>', unsafe_allow_html=True)

    zt = rc_mod.zone_table(rres, D["FX_KRW_PER_USD"])
    best_z = zt.iloc[0]
    dense = zt.sort_values("value_per_m3", ascending=False).iloc[0]
    if dense["value_per_m3"] > 0:
        st.markdown(f'<div class="t-meta" style="margin-bottom:8px">가장 높은 곳은 <b style="color:#3b82f6">'
                    f'{dense["name"].split(" · ")[0]}</b> · 흙 1 m³당 약 {dense["value_per_m3"]:,.0f}원</div>',
                    unsafe_allow_html=True)

    ICONM = {"As": "☠️", "Cu": "🟠", "Pb": "⚫", "Zn": "⚪", "Cd": "🟡"}
    EST = {"Cu", "Pb", "Zn"}            # 회수율에 근거 자료가 없어 추정 범위로 계산하는 금속
    cards = "".join(
        f'<div class="row"{_tip(r.verdict + f" · 시장가 {r.price_usd_kg:,.2f} $/kg (USGS 2026) · 회수량 {r.rec_lo_t:,.1f}~{r.rec_hi_t:,.1f} t" + (" · 세척수 회수율 50~90%는 근거 자료가 없어 추정한 범위예요" if r.metal in EST else ""))}>'
        f'<div class="ic">{ICONM[r.metal]}</div><div class="tx">'
        f'<div class="tt">{r.name}{" <span style='font-size:10.5px;color:#F59F00;font-weight:700'>추정</span>" if r.metal in EST and r.recovered_t > 0 else ""}</div>'
        f'<div class="ds">흙 속 {r.in_ground_t:,.0f} t · 되찾기 {r.recovered_t:,.1f} t</div></div>'
        f'<div class="vl {"ok" if r.value_eok > r.cost_eok and r.recovered_t > 0 else "warn" if r.recovered_t > 0 else ""}">'
        f'{r.value_eok:,.1f}억<div style="font-size:11px;color:#6b7280;font-weight:500;text-align:right">'
        f'{r.value_lo_eok:,.1f}~{r.value_hi_eok:,.1f}</div></div></div>' for r in rsum.itertuples())
    left, mid, right = st.columns([1, 1, 1.15], gap="medium")
    with left:
        st.markdown(f'<div class="sec-h">금속별</div><div class="rows">{cards}</div>', unsafe_allow_html=True)
        zrows = "".join(
            f'<div class="row"{_tip(ZMAP[r.zone_id].name + " · " + SHORTM[r.method] + f" · 면적 {r.area_ha:,.0f} ha · 흙 {r.volume_m3 / 1e4:,.1f}만 m³ · 되찾는 금속 {r.recovered_t:,.1f} t")}>'
            f'<div class="ic" style="background:{ZCOLOR[r.zone_id]}2e">{SHORTM[r.method].split()[0]}</div>'
            f'<div class="tx"><div class="tt">{r.name.split(" · ")[0]} · {SHORTM[r.method].split()[1]}</div>'
            f'<div class="ds">흙 1 m³당 {r.value_per_m3:,.0f}원</div></div>'
            f'<div class="vl {"ok" if r.value_eok > 0 else ""}">{r.value_eok:,.1f}억</div></div>' for r in zt.itertuples())
    with mid:
        st.markdown(f'<div class="sec-h">구역별</div><div class="rows">{zrows}</div>', unsafe_allow_html=True)
        st.markdown('<div class="kvbox" style="margin-top:10px">' + "".join([
            f'<div class="row kv"{_tip("세척 후 기준을 맞춘 흙. 장항 현장도 되메움에 다시 썼어요(Kim et al. 2012)")}><div class="tx"><div class="tt">다시 쓰는 흙</div></div>'
            f'<div class="vl">{np.median(rres["reuse_t"]) / 1e4:,.0f}만 t</div></div>',
            f'<div class="row kv"{_tip("세척수의 비소를 잡는 철수산화물 흡착제(재사용 4회 기준). 실험실 최대 흡착량을 써서 실제로는 더 필요할 수 있어요")}><div class="tx"><div class="tt">흡착제</div></div>'
            f'<div class="vl">{np.median(rres["media_t"]):,.0f} t</div></div>',
            f'<div class="row kv"{_tip("탈착 농축액에서 침전시킨 비소 광물. 물에 잘 녹지 않아 안정적으로 보관·처분할 수 있어요(Qi et al. 2019)")}><div class="tx"><div class="tt">스코로다이트 (비소 묶음)</div></div>'
            f'<div class="vl">{np.median(rres["scorodite_t"]):,.0f} t</div></div>',
        ]) + "</div>", unsafe_allow_html=True)
    with right:
        metal = st.radio("어떤 금속의 흐름을 볼까요", list(rc_mod.METALS), format_func=rc_mod.METALS.get, horizontal=True,
                         key="rec_metal", label_visibility="collapsed")
        f = {k: float(np.median(v)) / 1000 for k, v in rres["flow"][metal].items()}
        nodes = ["흙 속", "세척", "반출", "안정화", "고사리", "세척수", "정화토에 남음", "되찾음", "처분", "부지 밖", "부지 안 고정",
                 "고사리에 모임", "흙에 남음"]
        idx = {n_: i for i, n_ in enumerate(nodes)}
        links = [("흙 속", "세척", f["D_water"] + f["D_soil"]), ("흙 속", "반출", f["F_out"]), ("흙 속", "안정화", f["B_fixed"]),
                 ("흙 속", "고사리", f["C_plant"] + f["C_left"]), ("세척", "세척수", f["D_water"]),
                 ("세척", "정화토에 남음", f["D_soil"]), ("세척수", "되찾음", f["D_rec"]), ("세척수", "처분", f["D_loss"]),
                 ("반출", "부지 밖", f["F_out"]), ("안정화", "부지 안 고정", f["B_fixed"]),
                 ("고사리", "고사리에 모임", f["C_plant"]), ("고사리", "흙에 남음", f["C_left"])]
        links = [l_ for l_ in links if l_[2] > 1e-6]
        good = {"되찾음"}
        fig = go.Figure(go.Sankey(
            arrangement="snap",
            node=dict(label=nodes, pad=14, thickness=14, line=dict(width=0),
                      color=["#6b7280", "#60a5fa", "#f472b6", "#6b7280", "#3b82f6", "#a78bfa", "#d1d5db", "#3b82f6", "#fb7185",
                             "#f472b6", "#6b7280", "#3b82f6", "#d1d5db"]),
            link=dict(source=[idx[a] for a, b, v in links], target=[idx[b] for a, b, v in links], value=[v for a, b, v in links],
                      color=["rgba(59,130,246,.45)" if b in good else "rgba(154,165,184,.42)" for a, b, v in links],
                      hovertemplate="%{source.label} → %{target.label}<br>%{value:,.1f} t<extra></extra>")))
        fig.update_layout(height=210, margin=dict(l=2, r=2, t=2, b=2), font=dict(size=11, color="#333333"),
                          paper_bgcolor="rgba(0,0,0,0)")
        st.markdown(f'<div class="sec-h">{rc_mod.METALS[metal]}은 어디로 갈까요 <span style="font-weight:500">(중앙값, 톤)</span></div>',
                    unsafe_allow_html=True)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    cap("가격 USGS 2026 · 농도 양경 외 2014 · 세척 제거율 Cho 외 2020. 값어치는 순금속 시장가 기준 상한이에요. "
        "구리·납·아연 회수율과 흡착제 밀도는 추정값이에요(근거 자료 없음).")



def render_health():
    """건강 영향 (정화 결과 화면의 탭)."""
    import html as _html

    from lib import health as hl, organ3d

    def _tip(text: str) -> str:
        return f' title="{_html.escape(text, quote=True)}"'

    HP = hl.load()
    h1, h2, h3 = st.columns([1.5, 1.6, 0.7], vertical_alignment="center")
    h1.markdown('<div class="t-eyebrow">노출 수준 비교</div>'
                '<div class="t-title" style="font-size:21px;margin:2px 0 0">정화하면 주민 노출은 얼마나 줄까요?</div>'
                '<div class="t-meta">건강 상태 판정이 아니라 노출량 비교예요</div>', unsafe_allow_html=True)
    c1, c2 = h2, h3
    with c1:
        bchoice = option_menu(None, ["한국 지침", "미국 EPA 2025"], icons=["", ""], orientation="horizontal", key="hl_basis",
                              styles={"container": {"padding": "5px", "background-color": "#f9fafb", "border-radius": "8px", "border": "1px solid #e5e7eb"},
                                      "icon": {"display": "none"},
                                      "nav-link": {"font-size": "14px", "font-weight": "700", "padding": "7px 0",
                                                   "color": "#6b7280", "border-radius": "6px", "--hover-color": "#f3f4f6"},
                                      "nav-link-selected": {"background": "#ffffff", "color": "#3b82f6", "box-shadow": "0 1px 2px rgba(0,0,0,.08)"}})
    basis = "KR" if bchoice == "한국 지침" else "EPA"
    who = c2.radio("누구 기준", ["어린이", "성인"], horizontal=True, key="hl_who", label_visibility="collapsed")
    child = who == "어린이"

    conc_before = float(np.mean([z.mean_conc for z in ACTIVE])) if ACTIVE else 0.0
    tbl = hl.table(conc_before, STD_AS * 0.43, HP, basis, child)     # 복원 후 = 위해성 기반 정화목표 수준 (양경 외 2014)
    before, after = tbl.iloc[0], tbl.iloc[-1]
    drop = (1 - after["하루 노출량 (mg/kg-day)"] / before["하루 노출량 (mg/kg-day)"]) * 100
    hq_ok = after["비발암 지수 (HQ)"] < 1
    st.markdown(f'<div class="t-sub" style="font-size:19px;color:#333333">정화하면 {who} 노출량이 '
                f'<b style="color:#3b82f6">약 {drop:.0f}% 줄어요</b></div>', unsafe_allow_html=True)

    left, right = st.columns([1, 2.1], gap="medium")
    with left:
        rows = "".join(
            f'<div class="row"{_tip(f"토양 비소 {r[chr(39)+chr(39)] if False else r[1]:,.1f} mg/kg · 하루 노출량 {r[2]:.2g} mg/kg-day")}>'
            f'<div class="ic">{["🏚️", "🚜", "🌳"][i]}</div><div class="tx"><div class="tt">{r[0]}</div>'
            f'<div class="ds">토양 비소 {r[1]:,.1f} mg/kg</div></div>'
            f'<div class="vl {"ok" if r[3] < 1 else "warn"}">{r[3]:.2f}</div></div>'
            for i, r in enumerate(tbl.itertuples(index=False)))
        st.markdown(f'<div class="sec-h">비발암 지수 (1 미만이면 기준 이내)</div>'
                    f'<div class="rows">{rows}</div>', unsafe_allow_html=True)
        st.markdown('<div class="kvbox" style="margin-top:10px">' + "".join([
            f'<div class="row kv"{_tip("평생 동안 이 노출이 이어진다고 봤을 때의 초과발암위해도. 한국 지침의 허용 범위는 100만분의 1에서 10만분의 1이에요")}>'
            f'<div class="tx"><div class="tt">복원 후 발암 위해도</div></div>'
            f'<div class="vl">{after["발암 위해도"]:.1e}</div></div>',
            f'<div class="row kv"{_tip("토양에서 먹는 비소만 소변으로 나온다고 본 거친 환산이에요. 실제 소변 비소는 해조류·어패류에서 오는 양이 훨씬 많아요")}>'
            f'<div class="tx"><div class="tt">소변 비소 환산 (복원 후)</div></div>'
            f'<div class="vl">{after["소변 비소 환산 (µg/L)"]:.2f} µg/L</div></div>',
            f'<div class="row kv"{_tip("2009년 주민건강영향조사. 노출군 572명(4 km 이내)과 대조군 413명")}>'
            f'<div class="tx"><div class="tt">장항 주민 실측 소변 비소</div></div>'
            f'<div class="vl">{HP["URINE_JH"]:g} µg/L</div></div>',
        ]) + "</div>", unsafe_allow_html=True)
    organs = []
    for r in hl.organs().itertuples(index=False):
        d = {k: (None if pd.isna(v) else v) for k, v in r._asdict().items()}
        if d["conc_low_um"]:
            k = hl.um_to_ugl(d["conc_low_um"]) / HP["URINE_JH"]
            d["ratio"] = f"{k:,.0f}" if k >= 10 else f"{k:.1f}"
        else:
            d["ratio"] = None
        organs.append(d)
    with right:
        components.html(organ3d.html(organs, HP["URINE_JH"], 366), height=374)

    cap(f"환경부 토양 위해성평가 지침(2025-11-05)의 식으로 계산했어요. 기준은 "
        f"{'한국 지침값' if basis == 'KR' else '미국 EPA IRIS 2025 갱신값'}이고, 두 기준은 비발암 5배·발암 21배 차이가 나요. "
        "오가노이드 실험 농도는 사람 혈중 농도보다 훨씬 높아 자릿수를 가늠하는 용도예요.")



def render_caution():
    """공정 중 주의사항: 공정 계획 분석을 '사업자가 챙길 점' 중심으로 (유출수는 탭으로)."""
    BD = OPTS["SOIL_BD"]
    S = pplan.STAGES
    _ids = [z.zone_id for z in ACTIVE]
    _pa = st.session_state.get("proc_args")
    if _pa and sorted(_pa["combo"]) == sorted(_ids):           # ②에서 계산한 계획이 있으면 그대로 읽는다
        combo, order, pv, n_runs = dict(_pa["combo"]), _pa["order"], dict(_pa["pv"]), int(_pa["n"])
        O6 = dict(_pa.get("opts") or PLAN_OPTS)
        plan_src = "② 상세 시뮬레이션에서 마지막으로 계산한 계획"
    else:                                                     # 없으면 ②의 기본값과 같은 계획
        _rp = rec_plan()                                      # 없으면 ① 추천 계획 (②의 기본값과 같음)
        combo = dict(_rp["combo"])
        O6, _pover = plan_opts(_rp["eq"])
        pv = {**P_DEF, **_pover}
        order, n_runs = "zone_asc", 150
        plan_src = "① 추천 계획 (②에서 공법·순서·장비를 바꾸면 이 화면도 따라 바뀜)"
    st.markdown(ui.heading("공정 중 주의사항",
                           "② 상세 시뮬레이션과 같은 계획을 하루 단위로 계산한 결과에서, 사업자가 공사 중에 특히 챙겨야 할 점을 골라 "
                           "보여줘요. 유출수 경로와 굴착 순서별 재오염 노출도 함께 봅니다."), unsafe_allow_html=True)
    res = process_run(tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(O6.items())),
                      n_runs, conc_src, depth)
    if res is None:
        note("처리할 구역이 없습니다")
        st.stop()
    units = res["units"]
    mo = res["months"]
    unfinished = float(np.isnan(mo).mean())
    p80 = ps.pq(mo, .8)
    on_time = ps.on_time_share(res)
    kpi = pplan.stage_kpis(res, BD)
    gt = pplan.gantt(res)
    crit = pplan.criticality(res)
    bn = pplan.bottleneck(kpi)
    crit_key = max(crit["share"], key=crit["share"].get) if crit["share"] else None
    zshort = {z.zone_id: z.name.split(" · ")[0] for z in zones}
    fleet_txt = (f"세척 {O6['WASH_UNITS']}기{'·2교대' if O6.get('WASH_SHIFTS', 1) >= 2 else ''} · 굴착 "
                 f"{int(pv['EXC_UNITS'])}조 · 반출 {O6['DISP_UNITS']}조 · 되메움 {int(pv['BACKFILL_UNITS'])}조"
                 + (f" · 안정화 {O6['STAB_UNITS']}조" if (units.method == "B").any() else ""))
    cap(show=" · ".join(f"{zshort[z]} {m}" for z, m in combo.items()) + f" · {ps.ORDER_SHORT[order]} · {fleet_txt}",
        text=f"{plan_src}. 공법: " + ", ".join(f"{zshort[z]} {METHOD_NAMES[m]}" for z, m in combo.items())
        + f". 굴착 순서: {ps.ORDERS[order]}. 반복 {res['runs']}회.")
    wip = kpi.dropna(subset=["앞 대기 최대 (m³)"])
    wip_row = wip.loc[wip["앞 대기 최대 (m³)"].idxmax()] if len(wip) else None
    bn_row = kpi.set_index("key").loc[bn] if bn else None
    st.markdown(ui.cards([
        ("준공 P50", ps.fmt_q(ps.pq(mo, .5)), "개월" if np.isfinite(ps.pq(mo, .5)) else "",
         (f"P80 {p80:,.1f}개월 · " if np.isfinite(p80) else "") + f"기한 {deadline}개월 안 {on_time:.0%}"),
        ("가동률이 가장 높은 공정", S[bn] if bn else "—", "", f"가동률 {bn_row['가동률']:.0%} · 흙을 옮기는 공정 중" if bn else ""),
        ("마지막에 끝난 상류 공정", S[crit_key] if crit_key else "—", "",
         f"반복의 {crit['share'][crit_key]:.0%}에서 가장 늦게 끝남" if crit_key else ""),
        ("가장 많이 쌓이는 곳", f"{wip_row['앞 대기 최대 (m³)']:,.0f}" if wip_row is not None else "—", "m³",
         f"{wip_row['앞 대기']} 최대 (중앙값)" if wip_row is not None else ""),
    ]), unsafe_allow_html=True)

    tW, tN, tC, tD, tA, tB = st.tabs(["⚠️ 꼭 챙길 점", "💧 유출수 경로", "단계별 점검", "굴착 순서·재오염", "흐름·병목",
                                      "공정표"])
    with tW:
        # 계산 결과에서 고른 주의사항 (새 수치·가정 없이, 이미 계산한 값만 비교해 문장을 고른다)
        _k = kpi.set_index("key")
        _rain = float(np.median(res["counts"]["rain"]))
        _work = float(np.median(np.maximum(res["counts"]["work"], 1)))
        _haul_peak = float(np.median(np.diff(res["curves"]["H"], axis=1, prepend=0.0).max(axis=1)))
        items = []
        if bn:
            _w = _k.loc[bn]
            items.append(("🏗️", f"{S[bn]}이 가장 바빠요 (가동률 {_w['가동률']:.0%})",
                          (f"{_w['앞 대기']}에 최대 {_w['앞 대기 최대 (m³)']:,.0f} m³가 쌓여요. " if np.isfinite(_w["앞 대기 최대 (m³)"]) else "")
                          + "이 공간을 먼저 확보하고, '단계별 점검'에서 장비를 하나 더 두는 효과를 확인하세요.", "warn"))
        items.append(("⏱️", f"기한 {deadline}개월 안에 끝날 확률 {on_time:.0%}",
                      (f"마지막에 끝나는 상류 공정은 주로 {S[crit_key]}이에요. " if crit_key else "")
                      + ("기한 여유가 있어요." if on_time >= 0.8 else "이 공정 능력을 먼저 보강하거나 기한 협의가 필요해요."),
                      "info" if on_time >= 0.8 else "warn"))
        items.append(("🌧️", f"비로 굴착·운반을 멈추는 날 약 {_rain:,.0f}일 (작업일의 {_rain / _work:.0%})",
                      "장마철 전에 굴착 물량을 확보하고, 야적장·적치장에 덮개와 배수로를 준비하세요.", "info"))
        if "verify" in _k.index and np.isfinite(_k.loc["verify", "앞 대기 최대 (m³)"]):
            items.append(("🧪", f"검증 결과를 기다리는 처리토가 최대 {_k.loc['verify', '앞 대기 최대 (m³)']:,.0f} m³",
                          f"결과까지 {res['caps']['verify_days']}일(가정) 동안 둘 처리토 적치장을 원료 야적장과 따로 두세요.", "info"))
        if _haul_peak > 0:
            items.append(("🚛", f"반출이 가장 많은 날 약 {_haul_peak:,.0f} t (15 t 트럭 약 {_haul_peak / 15:,.0f}대)",
                          "반출처리시설이 하루에 받아 줄 수 있는 양을 계약 전에 확인하세요 (근거 자료 미확인).", "warn"))
        if res["unresolved"].any() or (res.get("remix_ton", np.zeros(1)) > 0).any():
            items.append(("🧱", f"안정화 재처리·실패가 생길 수 있어요 (실패 미해결 회차 {res['unresolved'].mean():.0%})",
                          "처리성 시험으로 배합을 먼저 정하고, 실패 블록을 굴착·반출로 바꿀 장비를 남겨 두세요.", "warn"))
        if (units.method == "C").any():
            items.append(("🌿", "식물정화 구역은 기준까지 수십 년 걸려요",
                          "준공과 별도로 장기 사후관리(해마다 다시 심기·수확·처분) 계약이 필요해요. 그 비용은 아직 원가에 없어요.", "warn"))
        if res.get("unpriced"):
            items.append(("💰", "원가에 아직 안 들어간 비용이 있어요", " · ".join(res["unpriced"]) + ". 입찰가에 따로 반영하세요.", "info"))
        items.append(("💧", "파는 곳의 빗물·먼지가 정화한 땅으로 가지 않게",
                      "'굴착 순서·재오염'에서 바람 위쪽·높은 곳부터 파는 순서를 비교하고, '유출수 경로'에서 물길을 확인하세요.", "info"))
        st.markdown('<div class="rows">' + "".join(
            f'<div class="row"><div class="ic">{ic}</div><div class="tx"><div class="tt">{tt}</div>'
            f'<div class="ds">{ds}</div></div><div class="vl {tone}">{"!" if tone == "warn" else ""}</div></div>'
            for ic, tt, ds, tone in items) + "</div>", unsafe_allow_html=True)
    with tN:
        render_runoff()
    with tA:
        mf = pplan.mass_flow(res)
        lab = ["굴착 · 세척 공법 흙", "굴착 · 반출 공법 흙", "세척 플랜트", "조립분 합격", "세립분·슬러지", "기준 초과 조립분",
               "검증 → 되메움", "반출 → 외부 처리", "제자리 안정화", "합격 → 복토·정지"]
        links = [(0, 2, mf["wash_in"]), (2, 3, mf["coarse_ok"]), (2, 4, mf["fines"]), (2, 5, mf["coarse_fail"]),
                 (3, 6, mf["coarse_ok"]), (4, 7, mf["fines"]), (5, 7, mf["coarse_fail"]), (1, 7, mf["disp_direct"]),
                 (8, 9, mf["stab"] - mf["switched"]), (8, 7, mf["switched"])]
        links = [lk for lk in links if lk[2] > 1]
        bad = {4, 5, 7}
        fig = go.Figure(go.Sankey(
            arrangement="snap", valueformat=",.1f", valuesuffix="만 t",
            textfont=dict(size=12, color="#333333"),
            node=dict(label=lab, pad=14, thickness=14, line=dict(width=0),
                      color=["#93c5fd", "#fca5a5", "#3b82f6", "#16a34a", "#f59e0b", "#f59e0b", "#16a34a", "#ef4444",
                             "#93c5fd", "#16a34a"]),
            link=dict(source=[a for a, _, _ in links], target=[b for _, b, _ in links],
                      value=[v / 1e4 for _, _, v in links],
                      color=["rgba(239,68,68,.25)" if b in bad else "rgba(59,130,246,.18)" for _, b, _ in links])))
        fig.update_layout(height=300, margin=dict(l=4, r=4, t=26, b=4),
                          title=dict(text="흙의 흐름 (만 t, 반출량이 중앙값인 회차)", font=dict(size=13)))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        flow = []
        for d in kpi.to_dict("records"):
            u_ = d["가동률"]
            bar = (f'<div class="bar"><i style="width:{min(u_, 1) * 100:.0f}%"></i></div><div class="m">가동률 {u_:.0%}</div>'
                   if np.isfinite(u_) else '<div class="m">&nbsp;</div>')
            w_ = d["앞 대기 최대 (m³)"]
            flow.append(f'<div class="fl{" bn" if d["key"] == bn else ""}"><div class="n">{d["공정"]}'
                        f'{" · 병목" if d["key"] == bn else ""}</div><div class="m">하루 {d["하루 능력"]}</div>{bar}'
                        f'<div class="m">{"앞 대기 최대 " + format(w_, ",.0f") + " m³" if np.isfinite(w_) else "&nbsp;"}</div>'
                        "</div>")
        st.markdown("<style>.flow{display:flex;gap:6px;align-items:stretch;flex-wrap:wrap;margin:2px 0 6px}"
                    ".fl{flex:1 1 118px;border:1px solid var(--line);border-radius:8px;padding:8px 10px;background:var(--panel)}"
                    ".fl.bn{border-color:var(--red);box-shadow:0 0 0 2px rgba(239,68,68,.12)}.fl .n{font-weight:700;font-size:.86rem}"
                    ".fl .m{font-size:.74rem;color:var(--sub);margin-top:2px}.fl .bar{height:6px;background:var(--panel2);"
                    "border-radius:3px;margin-top:6px}.fl .bar i{display:block;height:100%;background:var(--accent);"
                    "border-radius:3px}.fl.bn .bar i{background:var(--red)}.arr{align-self:center;color:var(--mute)}</style>"
                    '<div class="flow">' + '<span class="arr">→</span>'.join(flow) + "</div>", unsafe_allow_html=True)
        # 공정 이름에 장비 이모지 + 병목 배지, 수치 칸은 막대 (가동률은 %로)
        ST_ICON = {"exc": "⛏️", "wash": "🧪", "verify": "🔬", "haul": "🚛", "stab": "🧱", "phyto": "🌿", "backfill": "🚜",
                   "plant": "🌱", "estab": "🌳", "prep": "🏗️"}
        tbl = kpi.copy()
        tbl["공정"] = [f'{ST_ICON.get(k_, "")} <b>{_hx.escape(str(n_))}</b>'
                     + (' <span class="tag2 no">병목</span>' if k_ == bn else "") for k_, n_ in zip(kpi["key"], kpi["공정"])]
        tbl["가동률"] = tbl["가동률"] * 100
        tbl = tbl.drop(columns=["key"]).rename(columns={"가동률": "가동률 (%)"})
        num_c = [c for c in tbl.columns if c not in ("공정", "하루 능력", "앞 대기")]
        st.markdown(bar_table(tbl, {c: "" for c in num_c}, raw=("공정",), na=""), unsafe_allow_html=True)
        cap("가동률 = 그 공정이 시작해서 끝날 때까지 실제로 처리한 양 ÷ (하루 능력 × 날씨로 쉬지 않은 작업일). 가장 높은 공정이 "
            "병목이고, 병목 앞에 흙이 쌓이고 뒤 공정은 놉니다(대기열 모형, Ioannou 2023 · Le Boudec & Thiran). 막힘 = 뒤 공정의 "
            "저장 공간이 차서 멈춘 날, 굶음 = 앞에서 흙이 안 와서 논 날, 논 날 = 일할 수 있었는데 처리량이 0인 날. 앞 대기 최대 = "
            "그 공정 앞에 쌓인 흙의 최댓값(회차 중앙값). 흙의 흐름: 세립분·슬러지 비율은 Boskalis 10~20%, 기준 초과 조립분은 "
            "블록 농도 × (1 − 세척률)이 기준을 넘는 흙. 값은 모두 ②과 같은 시뮬레이션에서 나왔어요.")
    with tB:
        g = gt.copy()
        g["dur"] = g["end_p50"] - g["start_p50"]
        fig = go.Figure()
        ok_ = g["end_p50"].notna()
        fig.add_trace(go.Bar(
            y=g.loc[ok_, "공정"], x=g.loc[ok_, "dur"], base=g.loc[ok_, "start_p50"], orientation="h",
            marker_color=["#ef4444" if k == crit_key else ("#f59e0b" if k == bn else "#3b82f6") for k in g.loc[ok_, "key"]],
            error_x=dict(type="data", symmetric=False, array=(g.loc[ok_, "end_p90"] - g.loc[ok_, "end_p50"]).fillna(0),
                         arrayminus=(g.loc[ok_, "end_p50"] - g.loc[ok_, "end_p10"]).fillna(0), color="#6b7280", thickness=1.4),
            customdata=g.loc[ok_, ["start_p50", "end_p10", "end_p50", "end_p90"]].to_numpy(),
            hovertemplate="%{y}<br>시작 %{customdata[0]:.1f}개월 · 끝 P50 %{customdata[2]:.1f}"
                          "<br>끝 P10~P90 %{customdata[1]:.1f}~%{customdata[3]:.1f}개월<extra></extra>"))
        fig.add_vline(x=deadline, line=dict(color="#ef4444", dash="dash"), annotation_text=f"기한 {deadline}개월")
        fig.update_layout(height=max(240, 40 * int(ok_.sum()) + 60), xaxis_title="착공 후 개월 (막대 = 시작~끝 P50, 선 = 끝 P10~P90)",
                          yaxis=dict(autorange="reversed"), showlegend=False, margin=dict(l=10, r=20, t=10, b=40))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        for r in g[~ok_].itertuples(index=False):
            note(f"{r.공정}: 반복의 {r.unfinished:.0%}가 시뮬레이션 상한 안에 못 끝남",
                 "식물정화처럼 수십 년 걸리는 공정은 상한(② 화면 설명) 안에 끝나지 않아 막대를 그리지 않았어요.", tone="info")
        if crit["share"]:
            sh = pd.Series({**{S[k]: v for k, v in crit["share"].items()}, "동률": crit["tie"],
                            "상한 안 미완료": crit["unfinished"]}).sort_values()
            fig = go.Figure(go.Bar(x=sh.values, y=sh.index, orientation="h", marker_color="#3b82f6",
                                   text=[f"{v:.0%}" for v in sh.values], textposition="outside"))
            fig.update_layout(height=60 + 30 * len(sh), xaxis=dict(range=[0, 1.15], tickformat=".0%",
                                                                   title="반복 중 이 공정이 가장 늦게 끝난 비율"),
                              margin=dict(l=10, r=10, t=30, b=40),
                              title=dict(text="마지막에 끝난 상류 공정 (반복 중 비율, 동률·미완료는 따로)", font=dict(size=13)))
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap(f"공정표의 시작·끝은 ② 시뮬레이션의 누적 처리 곡선에서 그 공정이 처음 일한 날과 마지막 흙을 처리한 날이에요. 빨간 막대 = "
            f"마지막에 끝난 상류 공정, 주황 = 가동률이 가장 높은 공정. 비율: 반복마다 되메움 앞 공정 중 가장 늦게 끝난 공정을 세어 비율로 "
            f"냈어요(확률적 공정표에서 쓰는 몬테카를로 임계도)."
            + (f" 그 공정이 끝난 뒤 마지막 되메움까지 {crit['tail_days']:.0f}일(중앙값)." if np.isfinite(crit["tail_days"]) else "")
            + " "
            "공사기간 = 준비 + 비작업일 + 작업일 + 정리기간(국토부 공사기간 산정기준 제4조). 정리기간은 넣지 않았어요.")
    with tC:
        keys = list(gt["key"])
        sk = st.radio("공정", keys, format_func=S.get, horizontal=True, key="plan_stage", label_visibility="collapsed")
        grow = gt.set_index("key").loc[sk]
        krow = kpi.set_index("key").loc[sk] if sk in set(kpi["key"]) else None
        fmt_m = lambda v: f"{v:,.1f}" if np.isfinite(v) else "상한 초과"
        cards = [("기간 (P50)", f"{grow['start_p50']:,.1f} → {fmt_m(grow['end_p50'])}", "개월",
                  f"끝 P10~P90 {fmt_m(grow['end_p10'])}~{fmt_m(grow['end_p90'])}개월")]
        if krow is not None:
            cards.append(("하루 능력", krow["하루 능력"], "", ""))
            if np.isfinite(krow["가동률"]):
                cards.append(("가동률", f"{krow['가동률']:.0%}", "", f"일한 날 {krow['일한 날']:,.0f} · 논 날 {krow['논 날']:,.0f}"))
            if np.isfinite(krow["앞 대기 최대 (m³)"]):
                cards.append(("앞 대기 최대", f"{krow['앞 대기 최대 (m³)']:,.0f}", "m³", krow["앞 대기"]))
        st.markdown(ui.cards(cards, cols=len(cards)), unsafe_allow_html=True)
        # 판단 포인트: 계산값만 비교해 문장을 고른다 (문턱값을 새로 두지 않는다)
        pts = []
        if sk == bn:
            pts.append(f"가동률 {krow['가동률']:.0%}로 흙을 옮기는 공정 중 가장 높아요. 능력을 늘리면 앞에 "
                       "쌓인 흙이 줄고 뒤 공정의 논 날이 줄어요.")
        if crit["share"].get(sk, 0) > 0:
            pts.append(f"반복의 {crit['share'][sk]:.0%}에서 이 공정이 가장 늦게 끝나 준공을 정해요.")
        if krow is not None and "막힘" in krow and np.isfinite(krow.get("막힘", np.nan)):
            blk, stv = krow.get("막힘", 0), krow.get("굶음", np.nan)
            if np.isfinite(stv):
                pts.append(f"뒤 공정이 차서 멈춘 날 {blk:,.0f}일, 앞에서 흙이 안 와서 논 날 {stv:,.0f}일 → "
                           + ("뒤 공정(반출·검증 적치)이 더 급해요." if blk > stv else "앞 공정(굴착)이 더 급해요."
                              if stv > blk else "앞뒤가 비슷해요."))
            elif blk > 0:
                pts.append(f"야적장·반출 대기장이 차서 굴착이 {blk:,.0f}일 멈췄어요 → 뒤 공정(세척·반출)을 먼저 늘려야 해요.")
        for t_ in pts:
            st.markdown(f'<div class="note info">ⓘ {t_}</div>', unsafe_allow_html=True)
        LEVER = {"exc": ["exc"], "wash": ["wash", "shift"], "haul": ["haul"], "stab": ["stab"], "backfill": ["backfill"]}
        LV_TXT = {"exc": "굴착 +1조", "wash": "세척 플랜트 +1기", "shift": "세척 2교대", "haul": "반출 +1조",
                  "stab": "안정화 +1조", "backfill": "되메움 +1조"}
        levers = [lv for lv in LEVER.get(sk, [])
                  if not (lv == "shift" and O6.get("WASH_SHIFTS", 1) >= 2)
                  and not (lv == "wash" and O6["WASH_UNITS"] >= sizing.plant_max(mp))]
        a_, b_ = st.columns([1.15, 1])
        with a_:
            st.markdown("**장비를 하나 더 두면**")
            if levers:
                static = est.simulate(zones, combo, mp, costs, general, OPTS, n=1000)
                bid_won = round(float(np.median(static["cost"])) / 1e8 * 1.1) * 1e8
                args = (tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(O6.items())), conc_src,
                        depth)
                base = stage_whatif(*args, "", bid_won)
                LV_ICON = {"exc": "⛏️", "wash": "🧪", "shift": "🌙", "haul": "🚛", "stab": "🧱", "backfill": "🚜"}
                rows = []
                for lv in levers:
                    alt = stage_whatif(*args, lv, bid_won)
                    dm = base["months_p80"] - alt["months_p80"]
                    dc = (alt["cost_p50"] - alt["penalty_p50"]) - (base["cost_p50"] - base["penalty_p50"])
                    dot = alt["on_time"] - base["on_time"]
                    dco2 = alt["co2_p50"] - base["co2_p50"]
                    fast = np.isfinite(dm) and dm > 0.05
                    # 바뀐 값만 크게: 줄면 초록 ▼, 늘면 빨강 ▲ (공기·비용·탄소는 줄수록, 기한 안 준공은 오를수록 좋다)
                    rows.append(
                        f'<div class="cand" style="grid-template-columns:36px minmax(0,1fr);row-gap:8px">'
                        f'<div class="rk" style="font-size:17px">{LV_ICON[lv]}</div><div><b>{LV_TXT[lv]}</b>'
                        f'<div class="eq">{"1개월 당기는 데 " + (f"{dc / 1e8 / dm:,.1f}억" if dc > 0 else "추가 비용 없음") if fast else "당겨지지 않음"}</div></div>'
                        '<div class="mets" style="grid-column:1 / -1;grid-template-columns:repeat(4,minmax(0,1fr))">'
                        + mcell(f"{'▼' if dm > 0.05 else '▲' if dm < -0.05 else ''}{abs(dm):.1f}" if np.isfinite(dm) else fmt_m(alt["months_p80"]),
                              "개월", f"준공 P80 → {fmt_m(alt['months_p80'])}개월",
                              "ok" if np.isfinite(dm) and dm > 0.05 else "warn" if np.isfinite(dm) and dm < -0.05 else "")
                        + mcell(f"{dot * 100:+.0f}", "%p", f"기한 안 준공 → {alt['on_time']:.0%}",
                              "ok" if dot > 0.005 else "warn" if dot < -0.005 else "")
                        + mcell(f"{dc / 1e8:+,.1f}", "억", "비용 (지체상금 제외)", "warn" if dc > 0 else "ok" if dc < 0 else "")
                        + mcell(f"{dco2:+,.0f}", "t", "탄소", "warn" if dco2 > 0.5 else "ok" if dco2 < -0.5 else "")
                        + "</div></div>")
                st.markdown('<div class="cands">' + "".join(rows) + "</div>", unsafe_allow_html=True)
                cap(f"지금 계획(P80 {fmt_m(base['months_p80'])}개월, 기한 안 {base['on_time']:.0%})과 장비 하나만 다른 계획을 "
                    "같은 난수(같은 날씨 연도·효율·단가)로 100회씩 계산해 차이만 봤어요(공통 난수, Glasserman & Yao 1992). '1개월 "
                    "당기는 데'는 공기를 줄이는 비용 기울기(Siemens 1971 CPM 공기-비용 절충)예요. 비용 = 처리 원가 + 계획 차액(공기 "
                    "차이 간접비 + 장비 유휴비, 집행기준 제73조). 장비를 늘리는 비용은 유휴비로만 나타나고, 세척 플랜트 임대료·간접노무 "
                    "인원은 근거가 약한 가정이에요(② 장비 계획 최적화와 같은 계산).")
            else:
                note("이 공정은 장비 수로 바꾸는 계산이 없어요",
                     "검증 기간·식재·관리기간 경과은 장비 수가 아니라 기간(가정)이나 계절로 정해져요. ② 화면 공정 계획에서 바꿀 수 있어요.",
                     tone="info")
        with b_:
            cl = pplan.control_lines(res, sk, BD)
            st.markdown("**관리 기준선 (공사 중 실적과 비교)**")
            if cl is not None and cl.attrs["total"] > 0:
                last = int(cl.index[cl["p10"] >= cl.attrs["total"] * 0.999].min()) if (cl["p10"] >= cl.attrs["total"] * 0.999).any() else len(cl) - 1
                c2 = cl.iloc[:last + 2]
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=c2["month"], y=c2["p90"] / 1e4, line=dict(width=0), showlegend=False, hoverinfo="skip"))
                fig.add_trace(go.Scatter(x=c2["month"], y=c2["p10"] / 1e4, fill="tonexty", line=dict(color="#ef4444", width=1.5, dash="dot"),
                                         fillcolor="rgba(59,130,246,.12)", name="경보선 (P10)"))
                fig.add_trace(go.Scatter(x=c2["month"], y=c2["p50"] / 1e4, line=dict(color="#3b82f6", width=3), name="계획 (P50)"))
                fig.update_layout(height=230, xaxis_title="착공 후 개월", yaxis_title="누적 처리 (만 m³)",
                                  legend=dict(orientation="h", y=-0.35), margin=dict(l=10, r=10, t=6, b=10))
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
                step = max(1, int(np.ceil(len(c2) / 8)))
                chk = c2.iloc[step::step]
                st.markdown(bar_table(pd.DataFrame({"개월": [f"{int(m_)}개월" for m_ in chk["month"]],
                                                    "경보선 P10 (m³)": chk["p10"].round(-2).to_numpy(),
                                                    "계획 P50 (m³)": chk["p50"].round(-2).to_numpy(),
                                                    "전체 대비 (P50, %)": (chk["pct_p50"] * 100).to_numpy()}),
                                      {"경보선 P10 (m³)": "", "계획 P50 (m³)": "", "전체 대비 (P50, %)": ""}),
                            unsafe_allow_html=True)
                cap("공사가 시작되면 매달 실제 누적 처리량을 이 표와 비교해요. 실적이 경보선(P10, 반복 10번 중 9번은 이보다 많이 처리) "
                    "아래면 계획의 나쁜 쪽 10%에 든 것이라 장비·순서를 다시 계산할 때예요. P10을 경보선으로 쓰는 것은 이 화면의 "
                    "약속(가정)이에요.")
            elif cl is not None:
                note("다 끝난 회차가 없어 전체 물량을 정할 수 없어요",
                     "반출·안정화 혼합 총량은 불합격·재처리에 따라 달라 끝난 회차의 값으로 정하는데, 계산 상한 안에 끝난 회차가 없어요.",
                     tone="info")
            else:
                note("이 공정은 누적 물량 곡선이 없어요", "착수·검증·식물정화·식재·관리기간 경과은 물량 곡선 대신 공정표의 기간으로 봐요.",
                     tone="info")
        st.markdown("**시공 절차·품질관리**")
        steps = construction_steps()
        stp = steps[steps["stage"] == sk]
        titles = source_titles()
        import html as _h
        if len(stp):
            items = []
            for r in stp.itertuples(index=False):
                chips = "".join(f'<span class="src" title="{_h.escape(titles.get(sid, sid), quote=True)}">{_h.escape(sid.replace("SRC-", "").replace("PARAM-", ""))}</span>'
                                for sid in str(r.source_id).split(";") if sid)
                items.append(f'<div class="row kv"><div class="tx"><div class="tt"><span class="kd">{_h.escape(r.kind)}</span>'
                             f'{_h.escape(r.text)}</div></div><div class="vl">{chips or "<span class=src>[미확인]</span>"}</div></div>')
            st.markdown("<style>.kd{display:inline-block;font-size:.7rem;font-weight:700;color:var(--accent-ink);"
                        "background:var(--accent-soft);border-radius:4px;padding:1px 6px;margin-right:6px}"
                        ".src{display:inline-block;font-size:.68rem;color:var(--sub);border:1px solid var(--line);border-radius:4px;"
                        "padding:0 5px;margin-left:3px;cursor:help;white-space:nowrap}.kvbox .row .tt{font-weight:500;font-size:.84rem}</style>"
                        '<div class="kvbox">' + "".join(items) + "</div>", unsafe_allow_html=True)
        if sk == "wash":
            wt = pd.read_csv(est.DATA / "janghang_wash_test.csv")
            # 제거율 3가지 = 막대 (가장 높은 값 초록), 기준 충족 = 배지
            st.markdown(bar_table(pd.DataFrame({
                "토양": [f"<b>{_hx.escape(str(s_))}</b> <span class=zt>{_hx.escape(str(t_))} · pH {p_:g}</span>"
                       for s_, t_, p_ in zip(wt["soil"], wt["texture"], wt["ph"])],
                "처음 비소 (mg/kg)": wt["as_init_mgkg"], "2시간 세척 (%)": wt["eff_2h_pct"],
                "24시간 담근 뒤 1시간 (%)": wt["eff_soak24h_pct"], "1시간 × 3회 (%)": wt["eff_3x1h_pct"],
                "담근 뒤 1지역 기준": [f'<span class="tag2 {"ok" if str(v_) == "예" else "no"}">{"충족" if str(v_) == "예" else "초과"}</span>'
                                 for v_ in wt["meets_region1_after_soak"]]}),
                {"처음 비소 (mg/kg)": "", "2시간 세척 (%)": "high", "24시간 담근 뒤 1시간 (%)": "high", "1시간 × 3회 (%)": "high"},
                fmt={"처음 비소 (mg/kg)": "{:,.1f}", "2시간 세척 (%)": "{:g}", "24시간 담근 뒤 1시간 (%)": "{:g}",
                     "1시간 × 3회 (%)": "{:g}"}, raw=("토양", "담근 뒤 1지역 기준")), unsafe_allow_html=True)
            cap("임진우 외 2014 (지하수토양환경 19(4)), 장항 매입구역 논·밭·임야 흙, 0.5 M 인산암모늄 · pH 6 · 고액비 1:5 실험실 "
                "결과. 비소 제거율이에요. 논 흙만 담근 뒤 세척으로 1지역 기준(25 mg/kg)을 맞췄어요(예상 21.1 mg/kg). 실규모 재현은 "
                "파일럿으로 확인해야 해요(Seo 외 2008 실규모 사례).", show="장항 흙 세척 시험")
        cap("항목마다 오른쪽 표시에 마우스를 올리면 출처가 떠요. [미확인]은 공개 자료에서 찾지 못한 것이에요. 근거 정리: "
            "docs/evidence_audit/process.md")
    with tD:
        oc = order_compare(tuple(sorted(combo.items())), tuple(sorted(pv.items())), tuple(sorted(O6.items())), conc_src, depth)
        if oc is None:
            note("처리할 구역이 없습니다")
        else:
            odf, paths = oc
            rel = lambda s: s / max(s.max(), 1e-9) * 100
            show = pd.DataFrame({
                "굴착 순서": odf["order"].map(ps.ORDER_SHORT) + np.where(odf["order"] == order, " ← 지금", ""),
                "준공 P50": odf["months_p50"].round(1), "준공 P80": odf["months_p80"].round(1),
                "비소가 남아 있는 기간 (가중, 개월)": odf["resid_months"].round(1),
                "가장 높은 구역 정화 (개월)": odf["hi_clean_months"].round(1),
                "장비 이동 (km)": odf["move_km"].round(0), "떨어진 곳으로 옮김 (회)": odf["jumps"],
                "물길 재오염 노출": rel(odf["water"]).round(0), "바람 재오염 노출": rel(odf["wind"]).round(0),
                "원가 P50 (억)": (odf["cost_p50"] / 1e8).round(0)})
            crit_cols = ["준공 P80", "비소가 남아 있는 기간 (가중, 개월)", "장비 이동 (km)", "물길 재오염 노출", "바람 재오염 노출"]
            v = show[crit_cols].to_numpy(float)
            v = np.where(np.isnan(v), np.inf, v)
            front = [not any((v[j] <= v[i]).all() and (v[j] < v[i]).any() for j in range(len(v)) if j != i) for i in range(len(v))]
            # 순서 이름 옆에 '지금'·'모든 지표에서 지지 않음' 배지, 수치 칸은 막대(짧을수록 좋음, 가장 좋은 값 초록)
            show["굴착 순서"] = [
                f"<b>{_hx.escape(ps.ORDER_SHORT[o_])}</b><br>" + ('<span class="tag2 now">지금</span>' if o_ == order else "")
                + ('<span class="tag2 ok">✓ 모든 지표에서 지지 않음</span>' if f else "")
                for o_, f in zip(odf["order"], front)]
            fmt = {c: "{:,.1f}" for c in ["준공 P50", "준공 P80", "비소가 남아 있는 기간 (가중, 개월)", "가장 높은 구역 정화 (개월)"]}
            st.markdown(bar_table(show, {c: "low" for c in show.columns if c != "굴착 순서"}, fmt=fmt, raw=("굴착 순서",),
                                  na="상한 초과"), unsafe_allow_html=True)
            if odf["months_p80"].notna().any():
                best = odf.loc[odf["months_p80"].idxmin()]
                cur_ = odf.set_index("order").loc[order]
                gap = cur_["months_p80"] - best["months_p80"]
                msg = [f"준공 P80이 가장 짧은 순서는 '{ps.ORDER_SHORT[best['order']]}' ({best['months_p80']:.1f}개월"
                       + (", 지금 계획)" if best["order"] == order else
                          f", 지금보다 {gap:.1f}개월 짧음)" if np.isfinite(gap) else ", 지금 계획은 상한 초과)")]
            else:
                msg = ["어느 순서도 시뮬레이션 상한 안에 준공하지 못해요 (대개 식물정화 구역 때문). 순서는 비소 잔류·이동·노출로 비교하세요."]
            msg.append(f"원가 차이는 {(odf['cost_p50'].max() - odf['cost_p50'].min()) / 1e8:,.0f}억 원 안쪽이에요. 순서는 원가보다 "
                       "공기·노출·이동을 바꿔요.")
            for t_ in msg:
                st.markdown(f'<div class="note info">ⓘ {t_}</div>', unsafe_allow_html=True)
            c1, c2 = st.columns([3, 1.3])
            with c2:
                vk = st.radio("지도에 그릴 순서", list(ps.ORDERS), format_func=ps.ORDER_SHORT.get,
                              index=list(ps.ORDERS).index(order), key="plan_order_view")
                st.markdown(maps.legend_html([("처음 판 곳", [30, 64, 175]), ("나중에 판 곳", [147, 197, 253])]),
                            unsafe_allow_html=True)
                cap(f"선 = 굴착 장비가 블록을 파는 순서. 주풍(바람이 불어 가는 합성 방향) {pplan.wind_to_deg():.0f}° "
                    "(장항 ERA5 1976~1985 바람장미).", show="선 색이 진할수록 먼저")
            with c1:
                pts = paths[vk]
                n_ = max(len(pts) - 1, 1)
                seg = [{"s": pts[i], "t": pts[i + 1],
                        "c": [int(30 + (147 - 30) * i / n_), int(64 + (197 - 64) * i / n_), int(175 + (253 - 175) * i / n_), 170]}
                       for i in range(len(pts) - 1)]
                layers = list(base_layers) + [
                    pdk.Layer("LineLayer", id="dig-path", data=seg, get_source_position="s", get_target_position="t",
                              get_color="c", get_width=1, width_min_pixels=1),
                    pdk.Layer("ScatterplotLayer", id="dig-ends",
                              data=[{"pos": pts[0], "c": [30, 64, 175], "label": "처음 파는 블록"},
                                    {"pos": pts[-1], "c": [147, 197, 253], "label": "마지막 블록"}] if pts else [],
                              get_position="pos", get_fill_color="c", get_radius=18, radius_min_pixels=6, stroked=True,
                              get_line_color=[255, 255, 255], line_width_min_pixels=2, pickable=True)] + maps.landmarks()
                st.pydeck_chart(maps.deck(layers, maps.VIEW_2D), height=420)
                st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
            cap("순서마다 같은 난수로 100회 계산했어요. 비소가 남아 있는 기간 = 블록마다 (평균 농도 − 기준) × 흙 무게로 가중한 정화 완료 "
                "시점의 평균(작을수록 비소를 빨리 걷어냄, 식물정화 블록 제외). 장비 이동 = 굴착 장비가 다음 블록으로 옮긴 거리의 합, "
                "떨어진 곳 = 붙어 있지 않은 블록(75 m 넘게)으로 옮긴 횟수. 물길 재오염 노출 = 블록을 파는 동안 그 블록에서 빗물이 "
                "흘러 내려가는 길(지형 D8 흐름 방향, O'Callaghan & Mark 1984 · Barnes 2014)에 이미 정화가 끝난 블록이 있었던 날수의 "
                "합. 바람 재오염 노출 = 100 m 안(가정)의 이미 정화가 끝난 블록 × 그쪽으로 바람이 불어 가는 상대 빈도의 합. 두 노출 "
                "지표는 가장 큰 순서를 100으로 둔 상대값이고, 재오염이 실제로 얼마나 일어나는지는 근거가 없어 비용으로 바꾸지 "
                "않았어요. '모든 지표에서 지지 않음' = 준공 P80·비소 남은 기간·이동·두 노출 지표 모두에서 이 순서보다 나은 다른 "
                "순서가 없음(파레토). 이 순서를 쓰려면 ② 공정 계획의 '굴착 순서'를 바꾸세요.")



# ---------------- ① 발주 조건·최적 공정 (지도·오염 지표 → 적용 공정 → 최적 공정) ----------------
if page == PAGES[0]:
    import html as _html
    from lib import actuals as act_mod
    from verify import registry as vreg

    def tip(text: str) -> str:
        """마우스를 올리면 뜨는 설명 (긴 글은 화면에 쓰지 않고 여기로)."""
        return f' title="{_html.escape(text, quote=True)}"'

    def info(text: str) -> str:
        return f'<i class="i"{tip(text)}>i</i>'

    st.markdown(ui.heading("정화 대상", "발주 구역과 정화할 흙의 양이에요. 지도와 깊이는 왼쪽에서 바꿀 수 있어요. "
                           "물량은 추정 지도의 중앙값으로 정한 고정 물량이라, 지도 불확실성은 공기·원가·성공 확률에 들어가지 않아요."),
                unsafe_allow_html=True)
    classes = np.zeros(conc.shape, int)
    for k, z in enumerate(zones, start=1):
        classes[z.mask] = k
    left, right = st.columns([3.2, 1.6])
    with left:
        layers = list(base_layers) + [raster.bitmap(raster.class_image_url(classes, ZONE_RGB), lats, lons, "zones")] \
            + maps.landmarks()
        if conc_src == "sources":
            layers.append(pdk.Layer("PolygonLayer", id="facilities", data=facility_polygons(), get_polygon="polygon",
                                    filled=True, get_fill_color="fill", get_line_color=[251, 191, 36],
                                    line_width_min_pixels=2, stroked=True, pickable=True))
        st.pydeck_chart(maps.deck(layers, maps.VIEW_2D), height=420)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
        if conc_src == "sources" and not sources_status()["identified"]:
            _ss = sources_status()
            note("시설별 기여는 이 실측으로 구분되지 않아요",
                 f"시설별 배출원 지도를 맞추면 배경 {_ss['bg']:.1f} mg/kg이 실측 지점 기여의 {_ss['bg_share']:.1%}를 차지하고 "
                 "시설 세기는 하한에 붙어요. 지도 모양은 배경 + 숲 회귀에 가깝고, 시설별 오염원 해석에는 쓸 수 없어요.", tone="info")
    with right:
        _a = sum(z.area_ha for z in zones)
        _mean = sum(z.mean_conc * z.area_ha for z in zones) / max(_a, 1e-9)
        _max = max((float(z.conc_mgkg.max()) for z in zones if len(z.conc_mgkg)), default=float("nan"))
        st.markdown('<div class="sec-h">오염 지표</div>' + ui.cards([
            ("기준 초과 면적", f"{total_a:,.0f}", "ha", ""),
            ("정화할 흙", f"{total_v / 1e4:,.1f}", "만 m³", ""),
            ("평균 농도", f"{_mean:,.0f}", "mg/kg", ""),
            ("가장 높은 곳", f"{_max:,.0f}", "mg/kg", ""),
        ], cols=2), unsafe_allow_html=True)
        # 제목 아래 16px: Streamlit 글 상자의 아래 여백(−16px)을 메워야 옆 토글과 세로 가운데가 맞는다
        _zh, _zt = st.columns([1, 1.1], vertical_alignment="center")
        _zh.markdown('<div class="sec-h" style="margin:0 0 16px">구역 (농도 단계)</div>', unsafe_allow_html=True)
        with _zt:      # 구역마다 흙 양 또는 면적과 전체 대비 비율 (세그먼트 토글, lib/ui.py의 st-key-seg_)
            zview = st.radio("구역 보기", ["흙 양", "면적"], horizontal=True, key="seg_zone", label_visibility="collapsed")
        zrow = "".join(
            f'<div class="row"><div class="ic" style="background:rgba{ZONE_RGB[k] + (0.22,)}">'
            f'<span style="color:rgb{ZONE_RGB[k]};font-size:20px">●</span></div>'
            f'<div class="tx"><div class="tt">{z.name.split(" · ")[1]}</div>'
            + (f'<div class="ds">{z.volume_m3 / 1e4:,.1f}만 m³ · 전체의 {z.volume_m3 / max(total_v, 1e-9):.0%}</div>'
               if zview == "흙 양" else
               f'<div class="ds">{z.area_ha:,.0f} ha · 전체의 {z.area_ha / max(total_a, 1e-9):.0%}</div>')
            + '</div></div>'
            for k, z in enumerate(zones, start=1))
        st.markdown(f'<div class="rows">{zrow}</div>', unsafe_allow_html=True)

    # ---- 최적 공정 찾기: 제목 → 적용 공정 4개(고정 설명) → 모드 선택·계산 ----
    METHOD_BOX = [("🧪", "토양세척", "흙을 파서 플랜트에서 씻어 비소를 떼어 내고, 깨끗해진 흙은 되메워요", ""),
                  ("🚛", "반출처리", "흙을 파서 부지 밖 허가시설로 보내요",
                   "토양환경보전법: 부지 내 정화가 원칙이며 반출은 특정 사유가 인정될 때만 가능"),
                  ("🧱", "안정화", "흙을 파지 않고 철 기반 개량제를 섞어, 몸에 흡수되는 비소를 줄여요", ""),
                  ("🌿", "식물정화 (고사리)", "비소를 빨아들이는 고사리를 해마다 심고 거둬 흙에서 비소를 빼내요", "")]
    boxes = "".join(f'<div class="pbox"><div class="ph"><div class="em">{em}</div><div class="nm">{nm}</div></div>'
                    f'<div class="ds">{ds}</div>'
                    + (f'<div class="ds law">{law}</div>' if law else "")
                    + '</div>' for em, nm, ds, law in METHOD_BOX)
    st.markdown('<div style="height:40px"></div>' + ui.heading("최적 공정 찾기", "이 부지에 쓸 수 있는 공법 네 가지 중에서 "
                "구역마다 무엇을 쓸지, 비용·기간·정책 기준으로 골라 드려요.")
                + '<style>.pbox .ds.law{color:#dc2626 !important;margin-top:6px;font-weight:600;font-size:.72rem !important;line-height:1.4}</style>'
                + f'<div class="pgrid" style="margin-bottom:22px">{boxes}</div>', unsafe_allow_html=True)
    st.markdown("<style>.block-container{padding-bottom:8rem}.rows{gap:7px}.row{padding:9px 13px}"
                ".row .ic{width:34px;height:34px;min-width:34px;font-size:17px}.row .tt{font-size:14.5px}"
                ".kpi{padding:10px 14px}.kpi .kv{font-size:1.45rem}.verdict{padding:13px 18px;margin-bottom:9px}"
                ".verdict .vt{font-size:1.25rem}.mc{padding:10px 14px}.stPlotlyChart{margin-top:-4px}</style>",
                unsafe_allow_html=True)
    MODE_KEYS = list(dc.MODES)
    labels = [dc.MODES[k]["label"] for k in MODE_KEYS]
    COPY = {"cost": ("💰", "돈을 가장 아끼는 방법", "기준을 맞춘 흙 1 m³당 드는 돈이 가장 적은 공정을 골라요"),
            "time": ("⏱️", "가장 빨리 끝내는 방법", "장비를 넉넉히 써서 가장 빨리 끝나는 공정을 골라요"),
            "policy": ("🌿", "흙을 덜 내보내는 방법", "부지 밖으로 나가는 흙은 줄이고 자연적인 방법을 늘린 공정을 골라요")}
    h1, h2, h3 = st.columns([1.6, 2.4, 0.9], vertical_alignment="center")
    h1.markdown(f'<div class="t-eyebrow">장항제련소 비소 정화{info("비용·기간·정책 중 하나를 고르면, 구역 × 공법 배정을 모두 계산하고(1단계) 상위 공정을 하루 단위 공정 시뮬레이션으로 다시 확인한 뒤(2단계) 장비 계획까지 최적화해(3단계) 공정 하나를 추천합니다. 발주 조건(농도 지도·깊이·기한·위해성 승인·단가 기준)은 왼쪽 사이드바 값을 씁니다.")}</div>'
                f'<div class="t-meta">정화할 흙 {total_v / 1e4:,.0f}만 m³ · 기한 {deadline}개월</div>', unsafe_allow_html=True)
    with h2:
        q_run = st.query_params.get("run")          # ?run=cost|time|policy 이면 그 모드로 바로 실행 (발표·공유용)
        picked = option_menu(None, labels, icons=["", "", ""], orientation="horizontal", key="mode3",
                             default_index=MODE_KEYS.index(q_run) if q_run in MODE_KEYS else 0,
                             styles={"container": {"padding": "5px", "background-color": "#f9fafb", "border-radius": "8px", "border": "1px solid #e5e7eb"},
                                     "icon": {"display": "none"},
                                     "nav-link": {"font-size": "15px", "font-weight": "700", "padding": "8px 0",
                                                  "color": "#6b7280", "border-radius": "6px", "--hover-color": "#f3f4f6"},
                                     "nav-link-selected": {"background": "#ffffff", "color": "#3b82f6", "box-shadow": "0 1px 2px rgba(0,0,0,.08)"}})
    mode = MODE_KEYS[labels.index(picked)]
    M = dc.MODES[mode]
    zcols = [z.zone_id for z in ACTIVE]
    dkey = PLAN_DKEY
    run_key = (mode, dkey)
    if h3.button("계산하기", type="primary", use_container_width=True,
                 help=f"{M['label']}: {M['goal']}. 장비 계획은 {M['stage3']}. 1~3분 걸려요."):
        st.session_state["auto_key"] = run_key
    if q_run == mode and "auto_key" not in st.session_state:
        st.session_state["auto_key"] = run_key
    if st.session_state.get("auto_key") != run_key:
        rows_html = "".join(
            f'<div class="row{" on" if k == mode else ""}"{tip(dc.MODES[k]["goal"] + " · 장비 계획: " + dc.MODES[k]["stage3"])}>'
            f'<div class="ic">{COPY[k][0]}</div><div class="tx"><div class="tt">{dc.MODES[k]["label"]}</div>'
            f'<div class="ds">{COPY[k][2]}</div></div><div class="vl">{"✓" if k == mode else ""}</div></div>'
            for k in MODE_KEYS)
        st.markdown(f'<div class="t-title" style="margin-top:28px">어떤 걸 가장 중요하게 볼까요?</div>'
                    f'<div class="t-sub">고르면 {len(PLAN_METHODS) ** len(zcols)}가지 방법을 모두 계산해서 가장 좋은 하나를 골라 드려요'
                    f'{info(f"자동 조건(가정): 기준·기한 달성 확률 {dc.MIN_SUCCESS:.0%} 이상, 공법은 {PLAN_METHODS_TXT}, 세척 플랜트는 한 현장 동시 가동 문헌 사례 최대 {sizing.plant_max(mp)}기(런던 2010)까지, 굴착·반출·되메움·안정화 조 수는 근거 있는 상한이 없어 기한에 맞춰 계산(입력 최댓값 {dc.MAX_UNITS}조), 정책 점수 가중치 같음. 맞추는 배정이 없으면 가장 높은 달성 확률까지 낮춰 고르고 알려 줍니다.")}</div>'
                    f'<div class="rows" style="max-width:720px">{rows_html}</div>',
                    unsafe_allow_html=True)
        st.stop()

    with st.spinner("시뮬레이션 중… 1단계 배정 전부 → 2단계 공정 시뮬레이션 → 3단계 장비 계획 (1~3분)"):
        REC = recommend(mode, dkey)
    st.session_state["plan_mode"] = mode                 # ②~⑦이 이 기준의 추천 계획을 기본으로 쓴다
    ranked, used_min, dyn, win, target = REC["ranked"], REC["used_min"], REC["dyn"], REC["win"], REC["target"]
    front, plan, met = REC["front"], REC["plan"], REC["met"]

    ICON = {"D": "🧪", "F": "🚛", "B": "🧱", "C": "🌿"}
    SHORTM = {"D": "토양세척", "F": "반출처리", "B": "안정화", "C": "고사리"}
    MTIP = {"D": "흙을 파서 플랜트에서 씻어 비소를 떼어 낸 뒤 되메운다. 씻어도 기준을 넘는 흙은 반출.",
            "F": "흙을 파서 부지 밖 정화시설로 보낸다. 토양환경보전법상 반출 사유(시행규칙 제19조)가 인정될 때만 쓸 수 있다.",
            "B": "흙을 파지 않고 개량제를 섞어 몸에 흡수되는 비소를 줄인다. 총농도는 그대로라 위해성평가 승인이 필요.",
            "C": "비소를 빨아들이는 고사리를 해마다 심고 거둔다. 기준까지 수십~수천 년이라 단독으로는 못 쓴다."}
    on_time_ok = plan["on_time"] >= target
    p80 = plan["months_p80"]
    p80_txt = f"{p80:,.0f}개월" if np.isfinite(p80) else "상한 초과"
    cost_txt = f"{plan['cost_p50'] / 1e8:,.0f}억 원" if np.isfinite(plan["cost_p50"]) else "원가 미정"
    off = ranked.set_index("배정").loc[win["배정"]]
    warn_txt = []
    relaxed = bool(ranked["deadline_relaxed"].iloc[0]) if "deadline_relaxed" in ranked else False
    if relaxed:
        warn_txt.append(f"기한 {deadline}개월 안에 정화 기준까지 맞추는 공법 배정이 없어요(쓸 수 있는 공법: {PLAN_METHODS_TXT}). "
                        "기준은 맞추고 기한을 넘기는 배정 중에서 골랐어요.")
    if used_min < dc.MIN_SUCCESS:
        warn_txt.append(f"달성 확률 {dc.MIN_SUCCESS:.0%}를 맞추는 배정이 없어 가장 높은 확률({used_min:.0%}) 배정 중에서 골랐습니다.")
    if not met:
        warn_txt.append(f"하루 단위 계산(날씨·야적장·반출 용량)으로는 세척 플랜트를 문헌 사례 최대 {sizing.plant_max(mp)}기까지, "
                        f"나머지 장비를 {opt_mod.MAX_UNITS}조까지 늘려도 기한 안 준공 확률 {target:.0%}를 못 맞춥니다. "
                        "도쿄 도요스는 플랜트를 24시간 가동했습니다(도쿄도 2012).")
    pill = (f'<span class="pill ok"{tip("하루 단위 공정 시뮬레이션에서 기한 안에 끝난 비율이 목표 이상")}>✓ 기한 안에 끝날 확률 '
            f'{plan["on_time"]:.0%}</span>' if on_time_ok else
            f'<span class="pill warn"{tip(" ".join(warn_txt) or "기한 안 준공 확률이 목표보다 낮음")}>! 기한 안에 끝날 확률 '
            f'{plan["on_time"]:.0%}</span>')

    if relaxed:
        note(f"기한 {deadline}개월 안에는 정화 기준까지 맞출 수 없어요 · 기준은 맞추고 기한을 넘기는 공정을 보여 드려요",
             f"반출처리는 법정 반출 사유(토양환경보전법 시행규칙 제19조)가 없어 빼고, 안정화는 위해성 기반 목표 승인이 없으면 총농도 기준을 "
             f"못 맞춘 것으로 봐요. 쓸 수 있는 공법({PLAN_METHODS_TXT})으로는 세척 플랜트를 문헌 사례 최대 {sizing.plant_max(mp)}기까지 "
             "써도 기한 안에 끝나지 않아요. 사이드바의 '반출정화 사유 인정'·'위해성 기반 목표 승인'이나 준공 기한을 바꾸면 결과가 달라져요.")
    left, right = st.columns([1.15, 1], gap="large")
    with left:
        if on_time_ok:
            sub = f'<div class="t-sub ok">기한 {deadline}개월 안에 끝날 확률은 {plan["on_time"]:.0%}예요</div>'
        else:
            sub = (f'<div class="t-sub warn"{tip(" ".join(warn_txt))}>기한 {deadline}개월을 넘길 수 있어요 · '
                   f'기한 안에 끝날 확률 {plan["on_time"]:.0%}</div>')
        st.markdown(f'<div class="t-eyebrow blue">{COPY[mode][1]}{info(M["goal"] + ". 장비 계획은 " + M["stage3"] + f". 계산한 후보 중 추천이에요(공법 배정 {len(ranked)}개 전부 → 상위 3개 하루 단위 재계산 → 장비 계획 {REC['n_evaluated']}개). 전역 최적을 보장하지는 않아요.")}</div>'
                    f'<div class="t-title"><b>{p80_txt}</b>, <b>{cost_txt}</b>이면<br>끝낼 수 있어요</div>{sub}',
                    unsafe_allow_html=True)
        vol_by = {z.zone_id: z.volume_m3 for z in ACTIVE}
        zrows = "".join(
            f'<div class="row"{tip(ZMAP[z].name + " · " + MTIP[win[z]])}><div class="ic" style="background:{ZCOLOR[z]}2e">{ICON[win[z]]}</div>'
            f'<div class="tx"><div class="tt">{ZMAP[z].name.split(" · ")[0]}은 {SHORTM[win[z]]}</div>'
            f'<div class="ds">{_re_zone.sub("기준의 ", ZMAP[z].name.split(" · ")[1], count=1)} · {vol_by[z] / 1e4:,.1f}만 m³</div></div></div>'
            for z in zcols)
        # 추천 공정: 구역별 공법 ↔ 장비 (세그먼트 토글). 장비는 3단계 장비 계획 최적화가 고른 수
        _used = {win[z] for z in zcols}
        _eq = [("🧪", "세척 플랜트", f"{int(plan['wash'])}기", f"{int(plan['shift'])}교대")] if "D" in _used else []
        if _used & {"D", "F", "B"}:
            _eq += [("⛏️", "굴착", f"{int(plan['exc'])}조", ""), ("🚛", "반출", f"{int(plan['haul'])}조", "")]
        if "B" in _used:
            _eq.append(("🧱", "안정화", f"{int(plan['stab'])}조", ""))
        _eq.append(("🚜", "되메움", f"{int(plan['backfill'])}조", ""))
        _eq_tip = tip("3단계 장비 계획 최적화(병목 따라가기 + 파레토)가 고른 장비 수")
        eqrows = "".join(f'<div class="row"{_eq_tip}><div class="ic">{ic}</div><div class="tx"><div class="tt">{nm}</div>'
                         + (f'<div class="ds">{ds}</div>' if ds else "") + f'</div><div class="vl">{n}</div></div>'
                         for ic, nm, n, ds in _eq)
        _ph, _pt = st.columns([1, 1.2], vertical_alignment="center")
        _ph.markdown('<div class="sec-h" style="margin:0 0 16px">추천 공정</div>', unsafe_allow_html=True)
        with _pt:
            pview = st.radio("추천 공정 보기", ["구역별 공법", "장비"], horizontal=True, key="seg_plan",
                             label_visibility="collapsed")
        st.markdown(f'<div class="rows">{zrows if pview == "구역별 공법" else eqrows}</div>', unsafe_allow_html=True)
    with right:
        def kv(label, value, why, tone=""):
            return (f'<div class="row kv"{tip(why)}><div class="tx"><div class="tt">{label}</div></div>'
                    f'<div class="vl {tone}">{value}</div></div>')
        st.markdown('<div class="sec-h">한눈에 보기</div><div class="kvbox">' + "".join([
            kv("끝나는 시점", f"{p80:,.0f}개월" if np.isfinite(p80) else "—",
               f"10번 중 8번은 이 안에 끝나요 (하루 단위 공정 시뮬레이션 150회). 기한 {deadline}개월, 기한 안 준공 {plan['on_time']:.0%}.",
               "ok" if on_time_ok else "warn"),
            kv("드는 돈", f"{plan['cost_p50'] / 1e8:,.0f}억 원" if np.isfinite(plan["cost_p50"]) else "미정",
               f"중앙값. 처리 원가 {plan['direct_p50'] / 1e8:,.0f}억 + 계획 간 차액(장비 유휴비, 공기 차이 간접비는 미산정, "
               f"집행기준 제73조) {plan['extra_p50'] / 1e8:,.0f}억 + 지체상금 {plan['penalty_p50'] / 1e8:,.0f}억. 처리 원가의 단가는 "
               "관리비·이윤이 든 총사업비 단가라 일반관리비를 다시 더하지 않고, 차액에만 일반관리비(제76조)를 붙여요. 단가는 사이드바 기준."),
            kv("기한 안에 끝날 확률", f"{plan['on_time']:.0%}",
               "이 계획(공법·장비)을 하루 단위로 150회 계산해 모든 블록이 기한 안에 끝난 비율. 안정화 구역의 '기준 달성'은 "
               "위해성평가 승인(사이드바)이라는 가정에 달려 있어요",
               "ok" if on_time_ok else "warn"),
            kv("흙 1 m³당 드는 돈", f"{plan['cost_p50'] / total_v / 1e4:,.0f}만 원" if np.isfinite(plan["cost_p50"]) else "미정",
               "이 계획의 총비용 중앙값 ÷ 정화할 흙"),
            kv("밖으로 내보내는 흙", f"{plan.get('offsite_p50', float('nan')):.0%}",
               "부지 밖으로 나가는 흙의 비율 (반출 구역 + 세척 후에도 기준을 넘어 반출하는 흙)"),
            kv("탄소 배출", f"{plan['co2_p50'] / 1e4:,.1f}만 톤",
               "전력(세척 플랜트) + 경유(굴착·운반·되메움) 탄소 중앙값. 배출계수는 근거 화면"),
        ]) + "</div>", unsafe_allow_html=True)
    t1, t4, t5 = st.tabs(["다른 방법과 비교", "다시 계산한 후보", "장비 계획"])
    BOX = 210
    with t1:
        # 카드 = 모드마다 위쪽과 같은 1~3단계 최종 계획 (recommend). 지표도 위쪽과 같다: 준공 P80·총비용 중앙값·기한 안 준공 확률
        with st.spinner("다른 기준의 추천 공정도 같은 방법으로 계산하는 중… (처음 한 번, 1~3분)"):
            recs = {k: REC if k == mode else recommend(k, dkey) for k in MODE_KEYS}
        cards_html = []
        for k in MODE_KEYS:
            pk, wk = recs[k]["plan"], recs[k]["win"]
            offk = pk.get("offsite_p50", float("nan"))
            m_txt = f'{pk["months_p80"]:,.0f}개월' if np.isfinite(pk["months_p80"]) else "상한 초과"
            c_txt = f'{pk["cost_p50"] / 1e8:,.0f}억' if np.isfinite(pk["cost_p50"]) else "미정"
            cards_html.append(
                f'<div class="mc{" on" if k == mode else ""}"{tip(dc.MODES[k]["goal"] + " · " + " / ".join(ZMAP[z].name.split(" · ")[0] + " " + SHORTM[wk[z]] for z in zcols))}>'
                f'<div class="mt">{dc.MODES[k]["label"]} <span style="font-size:1.2rem">{" ".join(ICON[wk[z]] for z in zcols)}</span></div>'
                f'<div class="mrow"><span>드는 돈</span><b>{c_txt}</b></div>'
                f'<div class="mrow"><span>끝나는 시점</span><b>{m_txt}</b></div>'
                f'<div class="mrow"><span>기한 안 준공 · 내보내는 흙</span><b>{pk["on_time"]:.0%} · {offk:.0%}</b></div>'
                f'</div>')
        st.markdown(f'<div class="mgrid">{"".join(cards_html)}</div>', unsafe_allow_html=True)
    with t4:
        with st.container(height=BOX - 40, border=False):
            st.markdown(cand_cards(REC, zones), unsafe_allow_html=True)
        cap(f"구역 × 공법 {len(PLAN_METHODS) ** len(zcols)}가지를 물량 ÷ 속도로 빠르게 걸러 상위 {TOP_K}개만 하루 단위로 다시 계산하고 장비 계획까지 "
            "맞춘 값입니다. 1위가 위 추천과 같습니다.")
    with t5:
        # 파레토 앞면의 장비 계획들: 장비는 이모지 칩, 수치는 칸. ★ = 위 추천 장비 계획
        _keys = ("wash", "shift", "exc", "haul", "backfill", "stab")
        _fr = []
        for _, r in front.iterrows():
            is_rec = all(int(r[k]) == int(plan[k]) for k in _keys)
            eq = (([f"🧪 세척 {int(r['wash'])}기"] + (["🌙 2교대"] if int(r["shift"]) >= 2 else [])) if "D" in _used else [])
            eq += ([f"⛏️ 굴착 {int(r['exc'])}조", f"🚛 반출 {int(r['haul'])}조"] if _used & {"D", "F", "B"} else [])
            eq += ([f"🧱 안정화 {int(r['stab'])}조"] if "B" in _used else []) + [f"🚜 되메움 {int(r['backfill'])}조"]
            m80, cst = float(r["months_p80"]), float(r["cost_p50"])
            _fr.append(
                f'<div class="cand{" on" if is_rec else ""}"><div class="rk">{"★" if is_rec else "·"}</div>'
                f'<div>{"".join(f"<span class=zchip>{e}</span>" for e in eq)}</div><div class="mets" '
                f'style="grid-template-columns:repeat(4,minmax(0,1fr))">'
                + mcell(f"{cst / 1e8:,.0f}" if np.isfinite(cst) else "미정", "억" if np.isfinite(cst) else "", "총비용")
                + mcell(f"{m80:,.1f}" if np.isfinite(m80) else "상한 초과", "개월" if np.isfinite(m80) else "", "끝나는 시점",
                      "warn" if not np.isfinite(m80) or m80 > deadline else "ok")
                + mcell(f"{float(r['on_time']):.0%}", "", "기한 안 준공", "ok" if float(r["on_time"]) >= target else "warn")
                + mcell(f"{float(r['co2_p50']) / 1e4:,.1f}", "만 t", "탄소") + "</div></div>")
        with st.container(height=BOX - 40, border=False):
            st.markdown('<div class="cands">' + "".join(_fr) + "</div>", unsafe_allow_html=True)
# ---------------- ③ 공법별 기준 달성 ----------------
elif page == PAGES[2]:
    st.markdown(ui.heading("구역마다 어떤 공법이 통할까?",
                            "공법이 그 구역 흙에 기술적으로 얼마나 듣는지만 봐요 (비용·기간은 ① 화면). 세척은 씻은 뒤 되메울 수 "
                            "있는 흙이 얼마인지, 고사리는 기준까지 몇 년 걸리는지, 반출·안정화는 어떻게 기준을 맞추는지를 보여줘요."),
                unsafe_allow_html=True)
    rng = np.random.default_rng(7)
    e = eff.draws(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], n_mc, rng)
    r = eff.draws(mp.loc["PHYTO_RM", "low"], mp.loc["PHYTO_RM", "high"], n_mc, rng)
    w_f = eff.draws(mp.loc["WASH_FINES", "low"], mp.loc["WASH_FINES", "high"], n_mc, rng) / 100   # 세립분·슬러지 비율
    w_mid = float(mp.loc["WASH_FINES", ["low", "high"]].mean()) / 100
    yrs_by_zone = {}
    zcols_html = []
    wash_good, wash_bad, ph_good, b_tags = [], [], [], []
    for z in ACTIVE:
        fail = eff.wash_reject_fraction(z.conc_mgkg, STD_AS, e, w_f)
        sub = z.conc_mgkg[:: max(1, len(z.conc_mgkg) // 1500)]
        yrs = eff.phyto_years(sub, STD_AS, r, D["SOIL_BD"], depth).max(axis=1)
        yrs_by_zone[z.zone_id] = yrs
        keep, ph_ok = 1 - float(np.median(fail)), float((yrs * 12 <= deadline).mean())
        b_ok = risk_ok and float(np.max(z.conc_mgkg)) <= D["AS_COUNTER_STD"]
        c = ZCOLOR[z.zone_id]
        nm, ds = (z.name.split(" · ") + [""])[:2]
        (wash_good if keep >= 0.5 else wash_bad).append(nm)
        if ph_ok >= 0.5:
            ph_good.append(nm)
        if risk_ok:
            b_tags.append(f'<span class="tag2 {"ok" if b_ok else "no"}">{_hx.escape(nm)} '
                          + ("위해성 기반 목표로 인정" if b_ok else f"대책기준({D['AS_COUNTER_STD']:g}) 초과 칸이 있어 불가")
                          + "</span>")
        # 구역 = ①과 같은 색 띠 + 판정 한 줄, 공법 = 이모지 줄. 세척은 되메움(초록)·반출(빨강) 비율 막대
        verdict = (f'<span class="tag2 ok">🧪 씻으면 대부분 되메움</span>' if keep >= 0.5
                   else f'<span class="tag2 no">🧪 씻어도 절반 넘게 반출</span>')
        zcols_html.append(
            f'<div class="zcol" style="border-top:4px solid {c}"><div class="zh" style="background:{c}14">'
            f'<div class="zn">{nm}</div><div class="zd">{ds} · {z.volume_m3 / 1e4:,.1f}만 m³</div>'
            f'<div style="margin-top:6px">{verdict}</div></div>'
            f'<div class="mline"><div class="mi">🧪</div><div class="mb"><div class="mt">토양세척</div>'
            f'<div class="mv">{keep:.0%}<small>씻어서 되메움</small></div>'
            f'<div class="split"><i style="width:{keep * 100:.0f}%;background:#4ade80"></i>'
            f'<i style="width:{(1 - keep) * 100:.0f}%;background:#fca5a5"></i></div>'
            f'<div class="t-meta">그래도 반출되는 흙 {np.quantile(fail, .1):.0%} ~ {np.quantile(fail, .9):.0%} (10~90%)</div></div></div>'
            f'<div class="mline"><div class="mi">🌿</div><div class="mb"><div class="mt">고사리 식물정화</div>'
            f'<div class="mv">{np.median(yrs):,.0f}년<small>기준까지</small></div>'
            f'<span class="tag2 {"ok" if ph_ok >= 0.5 else "no"}">{deadline}개월 안 달성 {ph_ok:.0%}</span></div></div></div>')

    def _zjoin(names):
        """['구역 1', '구역 2'] → '구역 1·2'"""
        if names and all(n.startswith("구역 ") for n in names):
            return "구역 " + "·".join(n[3:] for n in names)
        return " · ".join(names)

    # 이 화면의 결론 한 줄 (위 카드 값에서 만든 문장)
    lead = []
    if wash_good:
        lead.append(f"<b>{_zjoin(wash_good)}</b>는 씻으면 대부분 되메울 수 있어요")
    if wash_bad:
        lead.append(f"<b>{_zjoin(wash_bad)}</b>는 씻어도 절반 넘게 반출돼요")
    lead.append("고사리는 어느 구역도 기한 안에 끝나지 않아요" if not ph_good
                else f"고사리는 <b>{_zjoin(ph_good)}</b>만 기한 안에 끝날 가능성이 높아요")
    st.markdown('<div style="font-size:15.5px;font-weight:600;color:var(--ink);margin:0 0 10px">'
                + " · ".join(lead) + "</div>", unsafe_allow_html=True)
    st.markdown(f'<div class="zmx" style="grid-template-columns:repeat({len(zcols_html)},minmax(0,1fr))">'
                + "".join(zcols_html) + "</div>", unsafe_allow_html=True)
    # 반출·안정화는 구역과 상관없이 같은 조건이라 카드 밖 공통 줄 하나로
    b_full = ("안정화(B)는 생물학적접근성 비소를 29~86% 낮추지만(장항 토양 실험, 철 기반) 총농도는 "
              "그대로입니다. 정화기준은 우려기준이며(토양환경보전법 시행령 제10조), 위해성평가 결과를 정화 수준에 반영하려면 "
              "사전검증과 사후관리가 필요합니다(법 제15조의5, 위해성평가 지침). 장항 송림숲은 이 절차를 거쳐 12만 8,263 m³에 "
              "안정화·복토·식생을 적용했습니다(한국환경공단 2017). 석탄재+탄산칼슘 같은 알칼리 개량제는 장항 토양에서 "
              "오히려 +138~+375% 늘린 사례가 있습니다(안진성 외 2017).")
    b_tag_html = " ".join(b_tags) if risk_ok else '<span class="tag2 no">위해성평가 승인이 있어야 기준 달성</span>'
    st.markdown(
        '<div class="zmx" style="grid-template-columns:repeat(2,minmax(0,1fr))">'
        '<div class="zcol"><div class="mline"><div class="mi">🚛</div><div class="mb"><div class="mt">반출처리 · 모든 구역</div>'
        '<div class="mv">전량 부지 밖 처리</div><span class="tag2 ' + ("ok" if offsite_ok else "no") + '">'
        + ("반출 사유 인정" if offsite_ok else "법정 반출 사유 필요") + '</span></div></div></div>'
        f'<div class="zcol" title="{_hx.escape(b_full, quote=True)}"><div class="mline"><div class="mi">🧱</div>'
        '<div class="mb"><div class="mt">안정화 · 모든 구역 <span class="ii">ⓘ</span></div>'
        f'<div class="mv">총농도는 그대로</div>{b_tag_html}</div></div></div></div>', unsafe_allow_html=True)
    cap("세척: 조립분 비소 제거율(문헌 범위) × 칸 농도로 칸마다 기준 통과 여부를 보고, 세립분·슬러지(투입의 "
        f"{mp.loc['WASH_FINES', 'low']:g}~{mp.loc['WASH_FINES', 'high']:g}%)는 늘 반출로 센다. 고사리: 제거량(kg/ha·년) 범위로 "
        "구역에서 가장 높은 칸이 기준에 닿는 햇수. 효율 범위 안 어디든 같은 가능성으로 본 균등분포는 가정. 장비 수와 공기는 ①·② 화면.")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        e_lo, e_hi = float(mp.loc["WASH_EFF", "low"]), float(mp.loc["WASH_EFF", "high"])
        grid = np.linspace(min(e_lo, 55.0), max(e_hi, 80.0), 80)      # 참고 띠(약 60%)까지 선이 닿게 넓혀 그린다
        n_act = len(ACTIVE)
        for i, z in enumerate(ACTIVE):
            color = ZCOLOR[z.zone_id]
            # 값이 같은 구역(예: 구역 1·2 모두 85%)은 선이 겹쳐 앞 구역이 가려진다 → 앞 구역일수록 굵게 깔아 테두리처럼 보이게
            fig.add_trace(go.Scatter(x=grid, y=1 - eff.wash_reject_fraction(z.conc_mgkg, STD_AS, grid, w_mid),
                                     name=z.name, mode="lines", line=dict(color=color, width=3 + 2.5 * (n_act - 1 - i))))
        fig.add_vrect(x0=e_lo, x1=e_hi, fillcolor="rgba(107,114,128,.10)", line_width=0,
                      annotation_text="계산에 쓴 범위", annotation_position="top left")
        fig.add_vrect(x0=58, x1=62, fillcolor="rgba(45,212,191,.15)", line_width=0,
                      annotation_text="장항 현장 플랜트 약 60%", annotation_position="top left")
        # 축 제목을 쓰면 좁은 칸에서 눈금·범례와 겹쳐 글자가 깨진다. 제목 한 줄에 뜻을 담는다
        fig.update_layout(height=190, margin=dict(l=46, r=12, t=40, b=46),
                          title=dict(text="조립분 비소 제거율(%)별 투입 흙 중 되메움 가능 비율", font=dict(size=14)),
                          xaxis_title=None, yaxis_title=None,
                          legend=dict(orientation="h", yanchor="top", y=-0.14, x=0, font=dict(size=11)),
                          yaxis=dict(tickformat=".0%", range=[0, 1.2], tickvals=[0, .5, 1]))   # 100% 위 여백 = 띠 이름표 자리
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap("입도 분리 물질수지: 세립분·슬러지는 반출(투입의 "
            f"{mp.loc['WASH_FINES', 'low']:g}~{mp.loc['WASH_FINES', 'high']:g}%, Boskalis 상용 플랜트 매립 비율 · 그림은 중앙값 "
            f"{w_mid:.0%}), 남은 조립분은 산 세척 뒤 칸 농도 × (1 − 제거율)이 기준 이하면 되메움(조립분 농도 = 칸 농도, 가정). "
            f"계산에 쓴 범위 {e_lo:g}~{e_hi:g}%: 장항 매입구역 실적 '기준 미달 폐기물 20%대'(대한경제 2016)에 맞춘 실효 제거율 "
            "(실험실 1회 세척 30.1~70.5%, Cho et al. 2020보다 높음) · "
            "현장 약 60%: Kim et al.(2012) 장항 현장 플랜트 실트질토 조립분 인산 세척. 구역별 입도분포는 [미확인].")
    with c2:
        fig = go.Figure()
        for z in ACTIVE:
            color = ZCOLOR[z.zone_id]
            fig.add_trace(go.Box(x=yrs_by_zone[z.zone_id], name=z.name.split(" · ")[0], marker_color=color,
                                 boxpoints=False))
        fig.add_vline(x=deadline / 12, line=dict(color="#6b7280", dash="dash"))
        # 로그 축에서 annotation의 x는 log10 값이라 add_vline(annotation_text=…)은 엉뚱한 곳(10^3년)에 글자를 둔다
        fig.add_annotation(x=np.log10(deadline / 12), xref="x", y=1, yref="paper", text=f"기한 {deadline / 12:.1f}년",
                           showarrow=False, xanchor="left", yanchor="bottom", font=dict(size=11, color="#6b7280"))
        fig.update_layout(height=190, margin=dict(l=46, r=12, t=40, b=36),
                          title=dict(text="고사리 식물정화로 기준에 닿는 햇수 (년 · 로그 눈금)", font=dict(size=14)),
                          xaxis_title=None, xaxis_type="log", showlegend=False,
                          xaxis=dict(tickvals=[1, 3, 10, 30, 100, 300, 1000, 3000]))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap("제거량 0.35~5 kg/ha·년: Kohda et al.(2022, 일본 8년 현장) ~ Matzen et al.(2022, 미국 4년 현장), 초록만 "
                   "확인. 해마다 같은 양을 빼낸다고 가정. 한국 노지 월동 생존율 10% 미만(오훈근 외 2007)이라 해마다 다시 "
                   "심어야 하며 그 비용은 빠져 있음.")

# ---------------- ④ 조합 비교 ----------------
elif page == PAGES[3]:
    # ① 최적 공정과 같은 계산(recommend): 빠른 어림으로 거른 상위 후보만 하루 단위로 다시 계산 → 1위 = ① 추천·비교 카드 (동적 값만)
    st.markdown(ui.heading("추천 후보 비교",
                            f"구역 × 공법 {len(PLAN_METHODS) ** len(ACTIVE)}가지를 빠르게 걸러, 기준(비용·기간·정책)마다 상위 {TOP_K}개만 하루 단위로 "
                            "다시 계산하고 장비까지 맞췄어요. ★ 표시가 ① 화면의 추천과 같은 공정이에요."),
                unsafe_allow_html=True)
    dkey4 = PLAN_DKEY
    with st.spinner("후보 공정을 하루 단위로 계산하는 중… (처음 한 번, 1~3분)"):
        recs4 = {k: recommend(k, dkey4) for k in dc.MODES}
    MODE_COLOR = {"cost": "#3b82f6", "time": "#f59e0b", "policy": "#10b981"}
    fig = go.Figure()
    for k, R in recs4.items():
        d = R["dyn"]
        ok = np.isfinite(d["최종 원가(억)"]) & np.isfinite(d["최종 P80"])
        tb = cand_table(R, zones)
        fig.add_trace(go.Scatter(x=d.loc[ok, "최종 원가(억)"], y=d.loc[ok, "최종 P80"], mode="markers",
                                 name=dc.MODES[k]["label"],
                                 marker=dict(size=[18 if i == 1 else 10 for i in d.loc[ok, "2단계 순위"]],
                                             symbol=["star" if i == 1 else "circle" for i in d.loc[ok, "2단계 순위"]],
                                             color=MODE_COLOR[k], line=dict(color="#ffffff", width=1)),
                                 text=tb.loc[ok, "공정"], hovertemplate="%{text}<br>%{x:,.0f}억 · %{y:,.0f}개월<extra></extra>"))
    fig.add_hline(y=deadline, line=dict(color="#fb7185", dash="dash"), annotation_text=f"기한 {deadline}개월",
                  annotation_position="top left")
    fig.update_layout(height=250, margin=dict(l=48, r=12, t=38, b=34),
                      title=dict(text="가로: 드는 돈(억 원) · 세로: 끝나는 시점(개월, 10번 중 8번) · ★ 기준별 추천", font=dict(size=13)),
                      xaxis_title=None, yaxis_title=None, legend=dict(orientation="h", y=1.18, x=0.55))
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    for k, R in recs4.items():
        st.markdown(f'<div class="sec-h"><span style="color:{MODE_COLOR[k]}">●</span> {dc.MODES[k]["label"]}</div>'
                    + cand_cards(R, zones), unsafe_allow_html=True)
    cap(f"1단계는 물량 ÷ 속도로 {len(PLAN_METHODS) ** len(ACTIVE)}가지를 빠르게 어림해 기준마다 상위 {TOP_K}개를 고르고, 2·3단계는 그 후보만 하루 단위 "
        "상세 시뮬레이션(장항 30년 일강수, 공휴일, 야적장·대기장 용량, 장비 공유, 검증 대기)으로 장비 계획을 최적화해 다시 계산한다. "
        "드는 돈 = 처리 원가 + 장비 유휴비 + 지체상금 중앙값, 끝나는 시점 = P80. 같은 공정이라도 기준마다 장비 계획이 달라 값이 다를 수 있다.")
    st.session_state["best_combo"] = {z: recs4["cost"]["win"][z] for z in ZMAP if z in recs4["cost"]["win"]}   # ⑤ 기본 공법

# ---------------- ⑤ 원가·공기·입찰가 ----------------
elif page == PAGES[4]:
    st.markdown('<div class="sec-h">구역별 공법</div>', unsafe_allow_html=True)
    _rp0 = rec_plan()                                       # 기본 공법 = ① 추천 계획
    default = (_rp0 or {}).get("combo") or {z.zone_id: "D" for z in ACTIVE}
    cols = st.columns(len(ACTIVE) + 1)
    combo = {}
    opts_m = list(eff.METHODS)
    for col, z in zip(cols, ACTIVE):
        combo[z.zone_id] = col.selectbox(z.name.split(" · ")[0], opts_m, index=opts_m.index(default.get(z.zone_id, "D")),
                                         format_func=lambda m: METHOD_NAMES[m], key=f"m_{z.zone_id}")
    # 하루 단위 상세 시뮬레이션 150회, 장비 = 그 공법 조합의 장비 계획 (① 추천 조합이면 ①과 같은 계획·같은 숫자)
    if "F" in combo.values() and not offsite_ok:
        note("반출처리는 법정 반출 사유가 있어야 써요",
             "토양환경보전법 제15조의3③·시행규칙 제19조: 오염토양은 그 부지에서 정화하는 것이 원칙입니다. 사이드바 '반출정화 사유 "
             "인정'이 꺼져 있어 반출처리 구역은 '기준 달성'으로 보지 않습니다. 비교용 계산이에요.")
    rp5 = rec_plan(combo)
    o5, pover5 = plan_opts(rp5["eq"]) if rp5 else (PLAN_OPTS, {})
    st.markdown(f'<div class="t-meta" style="margin:2px 0 6px">'
                + (f'① {dc.MODES[rp5["mode"]]["label"]} 추천 계획이에요 · ' if rp5 and rp5["is_rec"] else "고른 공법 조합의 장비 계획이에요 · ")
                + (_fleet_text(rp5["eq"], set(combo.values())) if rp5 else "") + "</div>", unsafe_allow_html=True)
    dy = dyn_summary(tuple(sorted(combo.items())), tuple(sorted(o5.items())), conc_src, depth, 150,
                     tuple(sorted(pover5.items())))
    if dy is None:
        note("계산할 블록이 없어요", "고른 공법으로 정화할 흙이 없습니다. 구역별 공법을 바꿔 보세요.")
        st.stop()
    use_cost, use_late = dy["cost"], dy["late_months"]
    # ①의 '드는 돈'과 같은 정의: 처리 원가 + 장비 유휴비 + 지체상금(계약금액 = 처리 원가 중앙값 × 1.1)
    _bid0 = float(rp5["opt_args"][7]) if rp5 else         (dy["cost_p50"] if np.isfinite(dy["cost_p50"]) else float(np.nanmedian(dy["cost"]))) * 1.1      # ①과 같은 계약금액
    total5 = dy["cost"] + dy["extra"] + bidm.penalty(_bid0, use_late, OPTS["DELAY_RATE_PER_DAY"], OPTS["DELAY_CAP"])
    total5_mid = ps.pq(total5, .5)
    bid_ref = bidm.bid_for_loss(loss_target, use_cost, use_late, OPTS["DELAY_RATE_PER_DAY"], OPTS["DELAY_CAP"])
    mo_ok, p90_ok = np.isfinite(dy["months_p50"]), np.isfinite(dy["months_p90"])
    st.markdown(ui.cards([
        ("드는 돈 (중앙값)", ps.fmt_q(total5_mid / 1e8, "", "{:,.0f}", "미정"), "억",
         f"처리 원가 {ps.fmt_q(dy['cost_p50'] / 1e8, '', '{:,.0f}', '미정')}억 + 장비 유휴비 + 지체상금"),
        ("끝나는 시점 (10번 중 8번)", f"{dy['months_p80']:,.0f}" if np.isfinite(dy["months_p80"]) else "상한 초과",
         "개월" if np.isfinite(dy["months_p80"]) else "",
         (f"중앙값 {dy['months_p50']:,.1f}개월" if mo_ok else "중앙값: 상한 초과") + f" · 기한 {deadline}개월"),
        ("기한 안 준공 확률", f"{dy['on_time']:.0%}", "", f"하루 단위 계산 {dy['runs']}회"),
        (f"손실 확률 {loss_target:.0%}가 되는 입찰가", f"{bid_ref / 1e8:,.0f}" if np.isfinite(bid_ref) else "정할 수 없음",
         "억" if np.isfinite(bid_ref) else "",
         "참고선 · 지체상금 포함" + (f" · 원가 미정 회차 {np.isnan(use_cost).mean():.0%}" if np.isnan(use_cost).any() else "")),
    ]), unsafe_allow_html=True)
    if dy["unfinished"] > 0:
        note(f"{pct_txt(dy['unfinished'])}의 회차가 상한 안에 못 끝남",
             f"{pct_txt(dy['unfinished'])}의 회차가 시뮬레이션 상한 안에 끝나지 않아 지체상금을 상한(계약금액의 30%)까지 "
             "매겼습니다.")

    tA, tB = st.tabs(["원가·공정 분포", "입찰가별 손실 확률"])
    with tA:
        c1, c2 = st.columns([1.25, 1])
        with c1:
            refs = cost_refs()
            fig = go.Figure(go.Histogram(x=use_cost / 1e8, nbinsx=50, marker_color="#3b82f6", opacity=.85,
                                         name="원가 분포"))
            ref_rows = []
            for rr, color in zip(refs.itertuples(), ["#F59F00", "#a78bfa", "#f472b6", "#60a5fa", "#94a3b8", "#cbd5e1", "#10b981"]):
                unit = rr.unit_krw_per_m3 if pd.notna(rr.unit_krw_per_m3) else \
                    rr.amount_100m_krw * 1e8 / (rr.soil_m3 + (0 if pd.isna(rr.waste_m3) else rr.waste_m3))
                amount = unit * total_v / 1e8          # 사례 단가는 사업비·계약·설계 단가라 관리비를 다시 곱하지 않는다
                fig.add_trace(go.Scatter(x=[amount, amount], y=[0, 1], mode="lines", yaxis="y2", name=rr.label,
                                         line=dict(color=color, dash="dot", width=2),
                                         hovertemplate=f"{rr.label}<br>{unit:,.0f}원/m³ → {amount:,.0f}억<extra></extra>"))
                ref_rows.append({"국내 사례": f'<span style="color:{color}">●</span> {_hx.escape(str(rr.label))}',
                                 "원/m³": unit,
                                 "이번 물량 환산(억)": amount})
            fig.update_layout(height=158, margin=dict(l=46, r=12, t=38, b=34),
                              title=dict(text="원가 분포(가로 억 원 · 세로 반복 횟수)와 국내 사례 단가 환산액",
                                         font=dict(size=14)),
                              xaxis_title=None, yaxis_title=None, showlegend=False,
                              yaxis2=dict(overlaying="y", range=[0, 1], visible=False))
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
            with st.expander("국내 사례 단가로 환산한 금액"):
                # 점 색 = 위 그래프의 점선 색. 막대 = 이번 물량 환산액 크기
                st.markdown(bar_table(pd.DataFrame(ref_rows), {"원/m³": "", "이번 물량 환산(억)": ""}, raw=("국내 사례",)),
                            unsafe_allow_html=True)
            cap("점선 = 국내 사례의 원/m³ × 이번 물량 (사례 단가는 사업비·계약·설계 단가라 일반관리비를 다시 곱하지 않음). "
                "용산은 폐기물 포함 수주액 ÷ (오염토+폐기물), 장항은 "
                       "2012 계획 추정(약 2,000억 ÷ 94.3만 m³), 나머지는 국내 유류 부지 설계 단가(이재영 외 2016). 오염물질·연도가 "
                       "달라 참고용.")
        with c2:
            mo_d = np.asarray(dy["months"], float)
            fig = go.Figure(go.Histogram(x=mo_d[np.isfinite(mo_d)], nbinsx=40, marker_color="#a78bfa", opacity=.85))
            fig.add_vline(x=deadline, line=dict(color="#f87171", dash="dash"), annotation_text="기한",
                          annotation_position="top right", annotation_font=dict(size=11, color="#f87171"))
            fig.update_layout(height=158, margin=dict(l=12, r=14, t=38, b=34), showlegend=False,
                              title=dict(text="준공 시점 분포 (가로 착공 후 개월 · 세로 반복 횟수)", font=dict(size=14)),
                              xaxis_title=None, yaxis_title=None)
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
            cap("되메움·정지까지 끝난 때 기준. 참고: 장항 비매입구역 실적은 3개 공구가 20만 6,172 m³를 37개월에 정화했습니다"
                "(환경부·한국환경공단 보도자료).")

    with tB:
        st.markdown('<div class="q" style="font-size:1.05rem">입찰가를 바꾸면 손실 확률은?</div>', unsafe_allow_html=True)
        _fc = np.asarray(use_cost, float)[np.isfinite(use_cost)]
        lo_b, hi_b = float(np.quantile(_fc, .02)), float(np.quantile(_fc, .995)) * 1.35
        _start = bid_ref if np.isfinite(bid_ref) else float(np.median(_fc)) * 1.1
        bid_in = st.slider("검토할 입찰가 (억 원)", lo_b / 1e8, hi_b / 1e8, float(np.clip(_start, lo_b, hi_b)) / 1e8,
                           (hi_b - lo_b) / 1e8 / 200, format="%.0f")
        _lr = bidm.loss_range(bid_in * 1e8, use_cost, use_late, OPTS["DELAY_RATE_PER_DAY"], OPTS["DELAY_CAP"])
        p_loss, e_profit = _lr["hi"], _lr["profit_mean"]
        grid = np.linspace(lo_b, hi_b, 120)
        cv = bidm.curve(grid, use_cost, use_late, OPTS["DELAY_RATE_PER_DAY"], OPTS["DELAY_CAP"])
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=[b / 1e8 for b, _, _ in cv], y=[p for _, p, _ in cv], name="손실 확률",
                                 line=dict(color="#f87171", width=3)))
        fig.add_trace(go.Scatter(x=[b / 1e8 for b, _, _ in cv], y=[m / 1e8 for _, _, m in cv], name="기대 이익(억)",
                                 yaxis="y2", line=dict(color="#2dd4bf", width=2, dash="dot")))
        fig.add_vline(x=bid_in, line=dict(color="#4b5563", dash="dash"))
        # 축 제목은 좁은 칸에서 눈금 글자와 겹친다. 범례가 선 이름을 대신한다
        fig.update_layout(height=172, margin=dict(l=48, r=52, t=30, b=26),
                          title=dict(text="가로: 입찰가 (억 원)", font=dict(size=12)),
                          xaxis_title=None, yaxis=dict(title=None, tickformat=".0%"),
                          yaxis2=dict(title=None, overlaying="y", side="right", showgrid=False),
                          legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0.34, font=dict(size=11)))
        # 그래프와 값 칸을 좌우로 둬야 한 화면에 들어간다
        bc1, bc2 = st.columns([2.2, 1], gap="medium")
        with bc1:
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        with bc2:
            import html as _bh

            def _kv(label, value, why):
                t = f' title="{_bh.escape(why, quote=True)}"'
                return (f'<div class="row kv"{t}><div class="tx"><div class="tt">{label}</div></div>'
                        f'<div class="vl">{value}</div></div>')
            st.markdown('<div class="kvbox">' + "".join([
                _kv("손실 확률", f"{_lr['lo']:.0%}" if not _lr["undetermined"] else f"{_lr['lo']:.0%}~{_lr['hi']:.0%}",
                    "손실 = 입찰가 < 원가 + 지체상금. 원가 미정 회차가 있으면 범위(미정을 손실 아님~손실로)"),
                _kv("기대 이익", f"{e_profit / 1e8:,.0f}억" if np.isfinite(e_profit) else "미정",
                    "반복 계산 평균" if np.isfinite(e_profit) else
                    f"원가 미정 회차 {_lr['undetermined']:.0%} · 정해진 회차만 평균 {_lr['profit_mean_known'] / 1e8:,.0f}억"),
                _kv("지체상금", "0.05%/일", "상한 계약금액의 30% · 국가계약법")]) + "</div>",
                unsafe_allow_html=True)
        cap("공기·원가: ② 상세 시뮬레이션 150회(① 추천과 같은 계산, 같은 회차의 준공 시점과 원가를 짝지어 계산). " +
            "지체상금 = 입찰가 × 1천분의 0.5 × 늦은 날수, 상한 100분의 30 (국가계약법 시행규칙 제75조, 시행령 제74조). "
                   "도구는 입찰가를 정하지 않습니다. 경쟁사 가격과 입찰 제도(최저가·적격심사)는 반영하지 않았습니다.")

    # ---------------- ⑥ 공사 중 유출수 (제안서 부가) ----------------
# ---------------- ⑧ 근거·가정 ----------------
elif page == PAGES[7]:
    st.markdown(ui.heading("이 화면의 숫자는 어디서 왔나?",
                            "모든 계수를 출처 확인(sourced)과 가정(assumption)으로 나눴습니다. 자세한 출처·인용·한계는 "
                            "docs/DATA_PROVENANCE.md에 있습니다."), unsafe_allow_html=True)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        ok = gate.run(strict=False) == 0
    n_src = int((mp["status"] == "sourced").sum() + (costs["status"] == "sourced").sum()
                + (general["status"] == "sourced").sum())
    n_all = len(mp) + len(costs) + len(general)
    last = (buf.getvalue().strip().splitlines() or [""])[-1]
    st.markdown(ui.cards([("검증 게이트", "PASS" if ok else "FAIL", "", last.split(":", 1)[-1][:48]),
                          ("출처 확인 계수", f"{n_src}", f"/ {n_all}", "나머지는 가정"),
                          ("가정값", f"{n_all - n_src}", "개", "사이드바에서 바꿀 수 있는 값 포함"),
                          ("다루는 오염물질", "비소", "", "Cd·Pb·Cu는 효율 범위 자료 부족으로 범위 밖")]),
                unsafe_allow_html=True)
    t1, t2, t3, t6, t4, t5, t7, t8, t9 = st.tabs(["공법 효율 범위", "단가", "일반 계수·가정", "공정 시뮬레이션 계수",
                                              "국내 비용 참고", "수치 검증 기록", "깊이·원가·감쇠식 근거", "지도·영상 출처",
                                              "실제 사업과 비교"])
    with t9:
        from verify import registry as vreg
        cmp_ = act_mod.compare(mp, {**D, "standard": STD_AS, "HOURS_PER_DAY": OPTS["HOURS_PER_DAY"]}, zones)
        adv = vreg.latest("adversarial")
        cmp_["검증"] = cmp_["실적 출처"].map(lambda ids: " · ".join(sorted({(adv.get(i.strip()) or {}).get("verdict", "미검증")
                                                                        for i in ids.split("·")})))
        table(cmp_.drop(columns=["실적 출처"]), hide_index=True, use_container_width=True, height=200)
        cap("물량 ÷ 속도 어림 계산을 실제 사업 실적과 비교한 표입니다. 실적은 기사·논문 값(모두 NEEDS_PRIMARY: 2차 출처만 확인). "
            "매입구역 완료 시점은 출처마다 2019~2020으로 다름.")
    with t8:
        import re as _re
        from lib.site3d import OSM_CREDIT, TERRAIN_CREDIT
        _plain = lambda h: _re.sub(r"<[^>]+>", "", h)
        table(pd.DataFrame([{"자료": f"배경 영상 · {name}", "출처·이용 조건": _plain(cr)} for name, (_, cr) in basemaps().items()]
                           + [{"자료": "지형 (고도)", "출처·이용 조건": _plain(TERRAIN_CREDIT)},
                              {"자료": "참고 지물 (굴뚝·도로 등)", "출처·이용 조건": _plain(OSM_CREDIT)},
                              {"자료": "토지피복 (숲·시가지·수면)", "출처·이용 조건":
                                  "© ESA WorldCover project 2021 / Copernicus Sentinel data (CC BY 4.0)"}]))
        cap("지도 화면에는 오른쪽 아래 '© 지도 출처 ⓘ'로 줄여 표시하고, 마우스를 올리면 전체 출처가 뜹니다. 영상·지도 제공처의 "
            "이용 약관이 지도 위 표기를 요구하기 때문에 완전히 지우지 않았어요. 상업적으로 쓸 때는 배경 영상 제공처의 상업 이용 "
            "조건을 따로 확인해야 합니다 [미확인].")
    with t6:
        table(ps.load_table(), hide_index=True, use_container_width=True, height=124)
        st.markdown("**에너지·탄소·전기요금 계수**")
        table(en_mod.load_table(), hide_index=True, use_container_width=True, height=110)
        table(en_mod.load_tariff(), hide_index=True, use_container_width=True, height=96)
        st.markdown("**장비 시간 비용 계수**")
        table(fleet_mod.load_table(), hide_index=True, use_container_width=True, height=110)
        cap("② 화면의 계수. 일강수는 Open-Meteo 과거 기상 API(ERA5 재분석, CC BY 4.0) 장항 1995~2024년 "
            "(data/v2/rain_daily_janghang.csv, scripts/fetch_weather.py).")
    with t1:
        table(mp.reset_index(), hide_index=True, use_container_width=True, height=268)
    with t2:
        table(costs, hide_index=True, use_container_width=True, height=228)
        g = general.set_index("param_id")["value"]
        cap(f"환산: 2006년 달러 × CPI {g['CPI_LATEST']:g} ÷ {g['CPI_2006']:g} (미국 BLS) × {g['FX_KRW_PER_USD']:,.2f}원/달러 "
                   f"(한국은행 2025 평균) = 1달러(2006)당 {g['CPI_LATEST'] / g['CPI_2006'] * g['FX_KRW_PER_USD']:,.0f}원.")
    with t3:
        table(general, hide_index=True, use_container_width=True, height=268)
    with t4:
        table(cost_refs(), hide_index=True, use_container_width=True, height=228)
        cap("이재영 외(2016): 국내 단일기술 정화사례 743건의 m³당 평균 정화비용은 10만 원 이하 41.05%, 10만~50만 원 "
                   "41.72%. 공법별 단가표는 국내 공개 자료에서 찾지 못했습니다.")
    with t5:
        table(claim_board(), hide_index=True, use_container_width=True, height=268)
    with t7:
        with st.expander("정화 깊이 · 원가 차액 · 하루 반출 상한 · 세척 불합격토의 근거"):
            dref = est.depth_references()
            st.markdown("**정화 깊이 = 오염토량 ÷ 오염면적**")
            table(dref[["label", "area_m2", "soil_m3", "depth_m", "source_id"]]
                         .rename(columns={"label": "구분", "area_m2": "오염면적 (m²)", "soil_m3": "오염토량 (m³)",
                                          "depth_m": "토량 ÷ 면적 (m)"})
                         .style.format({"오염면적 (m²)": "{:,.0f}", "오염토량 (m³)": "{:,.0f}", "토량 ÷ 면적 (m)": "{:.2f}"}),
                         hide_index=True, use_container_width=True)
            dr = dref.set_index("ref_id")["depth_m"]
            LAT7, LON7 = np.meshgrid(lats, lons, indexing="ij")
            _, _, r7, _ = plume.polar(LAT7, LON7, *plume.stack_janghang())
            a_all = sum(z.area_ha for z in ACTIVE)
            a_in = sum(float(CELL_HA * (z.mask & (r7 <= 1500)).sum()) for z in ACTIVE)
            share = a_in / a_all if a_all > 0 else float("nan")
            cap(f"기본값은 장항 정화사업 합계({dr['KECO2017_TOTAL']:.2f} m)다. 공식 자료는 굴뚝 반경 약 1.5 km 안을 매입구역, 1.5~4 km를 "
                "비매입구역으로 나눈다(환경부 2012, 한국환경공단 2017). 이 거리로 지금 지도의 정화 구역을 나누면 "
                f"{share:.0%}가 1.5 km 안이라, 매입 {dr['KECO2017_PURCHASE']:.2f} m·비매입 {dr['KECO2017_NONPURCHASE']:.2f} m를 면적 "
                f"가중하면 {share * dr['KECO2017_PURCHASE'] + (1 - share) * dr['KECO2017_NONPURCHASE']:.2f} m로 기본값과 비슷하다. "
                "구역마다 다른 깊이는 새 입력을 만들지 않으려고 쓰지 않았고 사이드바 깊이 하나로 계산한다. 토량 ÷ 면적은 검증 전 단순 비이며, "
                "깊이별 시료로 3차원 체적을 산정한 값이 아니다(지도 감사 M28).")
            st.markdown("**원가와 계획 간 차액**")
            cap("기본 단가는 총사업비 단가다: 장항 정화단가 235,660원/m³ × 128,263 m³ = 302.26억 원 = 기존 공법 사업비(한국환경공단 2017), "
                "FRTR RACER 단가에는 동원 거리와 마크업이 들어 있고, EPA 비용 지침의 단가에도 동원·해체와 업체 마크업이 들어 있다. 그래서 "
                "반입·반출비·현장 관리비·일반관리비를 단가 위에 다시 더하지 않는다(cost.md F1·E9). 계획끼리는 차액만 비교한다: 기한 대비 "
                "공기 차이의 간접노무비(정부 입찰·계약 집행기준 제73조①), 보유장비 유휴비 = (장비가격 × 시간당 장비손료계수) × "
                "(연간표준가동시간 ÷ 365) × 유휴일수 × 1/2(제73조⑤, 계수는 표준품셈 8-3), 둘에 일반관리비율(제76조). 기준 공기를 발주 기한으로 "
                "본 것, 간접노무 인원·임금, 세척 플랜트 임대료는 가정이다. 제73조③의 경비(지급임차료·가설비 등)는 값이 없어 넣지 않았다 [미확인].")
            st.markdown("**하루 반출 상한**")
            cap(f"하루 {P_DEF['HAUL_DAY_CAP_SENS_T']:,.0f} t 상한은 출처를 찾지 못해 기본 계산에서 뺐다(공정 감사 P13·Z04). 하루 반출량은 "
                "반출 장비 능력까지만 본다. 그 상한이 있으면 어떻게 되는지는 사이드바 추천 설명과 ② 화면 '병목' 탭 설명에 코드로 계산해 보인다.")
            st.markdown("**세척 불합격토 = 입도 분획 물질수지**")
            cap(f"반출량 = 세립분·슬러지 질량비({mp.loc['WASH_FINES', 'low']:g}~{mp.loc['WASH_FINES', 'high']:g}%, Boskalis 상용 플랜트 "
                "매립 비율) × 투입 + 조립분 중 산 세척 뒤에도 기준을 넘는 칸(조립분 농도 = 칸 농도, 가정). 장항 사질토 조립분 85% 이상"
                "(Kim 2012)과 EPA 비용 예시 슬러지 20%와 맞는 범위다. 장항 실트질토처럼 세립분이 기준을 맞추는 토성은 이 모형에서 보수적이며, "
                "구역별 입도분포는 [미확인]. 세척토는 처리토 적치장에서 검증 결과(세척 뒤 "
                f"{P_DEF['WASH_VERIFY_DAYS']:g}일, 가정)를 기다린 뒤 되메운다(Kwon 외 2016, 적치토 시료채취). 적치장 용량 "
                f"{P_DEF['TREATED_PILE_CAP_M3']:,.0f} m³는 가정이다. 불합격토 반출 원가: 기준 초과 조립분은 늘 t × 반출 단가로 더한다(장항 사업은 기준까지 "
                "정화한 사업이라 그 비용이 사업비에 없다고 봄). 세립분·슬러지는 장항 단가 기준에서는 단가에 들어 있다고 보고(한국환경공단 "
                "2017 사업비 셈, 계약 세부 내역 [미확인]), FRTR 기준에서는 세척 비용표에 처분 항목이 없어 따로 더한다.")
        with st.expander("비소 지도 거리 감쇠식의 근거"):
            # 출처 목록(제목·연도·링크)은 verify/sources.csv, 부지·식 형태·뒷받침 내용은 verify/sources/src_*.txt 발췌를 줄인 것
            roles = {   # 출처: (짧은 인용, 부지·금속, 식 형태, 뒷받침하는 것)
                "SRC-GLASS2004-TSP": ("Glass 2004", "미국 타코마 ASARCO 구리제련소 · 비소·납", "지수 감쇠 상한 곡선 (바람 구간별)",
                                      "바람 (풍하 쪽이 높음) · 숲 (비교란 숲 토양이 주거지보다 높음)"),
                "SRC-XING2019": ("Xing 외 2019", "중국 지위안 납제련소 농경지 · Cd·Cu·Ni·Pb·Zn (비소 없음)",
                                 "거듭제곱 (총 Pb·DTPA-Cu, 곡선 추정 F 최대)", "식 형태 · 기울기 −1 부근"),
                "SRC-SVENDSEN2007": ("Svendsen 외 2007", "노르웨이 오다 아연제련소 비경작 토양 · Zn·Cd·Pb·Cu·Hg",
                                     "거듭제곱 y = a·x^(−b)", "식 형태 (b 값은 초록에 없음 [미확인])"),
                "SRC-HOCKING1978": ("Hocking 외 1978", "캐나다 옐로나이프 금제련소 · 비소", "역제곱에 가까움",
                                    "식 형태 (비소, 지도보다 가파름. 계수 [미확인])"),
                "SRC-LIU2023": ("Liu 외 2023", "중국 구리제련소 · As·Cd·Cu·Pb·Zn", "지수 감쇠",
                                "식 형태 (지수, 지도와 다름) · 토지피복 (농지·초지·평지가 높음)"),
                "SRC-ZHOU2022": ("Zhou 외 2022", "중국 납·아연 제련소 문헌 통합 · 비소 포함", "식 없음 (2 km 안·밖 비교)",
                                 "숲: Pb는 숲 토양이 높고(수관이 먼지 포집) 비소는 농지가 높음 — 엇갈림"),
                "SRC-DOUAY2009": ("Douay 외 2009", "프랑스 북부 옛 납제련소 · Cd·Pb·Zn (비소 없음)", "—",
                                  "숲: 수목 서식지 표토가 농경지보다 높음 (원인 일부는 잔해·슬래그)"),
                "SRC-MICHOPOULOS2021": ("Michopoulos 2021", "숲 비소 순환 총설", "—",
                                        "숲: 수관통과우·건성침적으로 숲 바닥에 비소 유입 (토양 직접 비교 [미확인])"),
            }
            srcs = pd.read_csv(est.DATA.parent.parent / "verify" / "sources.csv").set_index("source_id")
            lit = pd.DataFrame([{"출처": short, "부지·금속": site, "식 형태": form, "뒷받침하는 것": what,
                                 "연도": str(srcs.loc[sid, "published_on"])[:4], "제목": srcs.loc[sid, "title"],
                                 "원문": srcs.loc[sid, "url"], "source_id": sid}
                                for sid, (short, site, form, what) in roles.items() if sid in srcs.index])
            st.markdown("**문헌 (제련소 주변 토양의 거리·바람·숲)**")
            table(lit, hide_index=True, use_container_width=True,
                         column_config={"원문": st.column_config.LinkColumn("원문"),
                                        "제목": st.column_config.TextColumn("제목", width="medium")})
            fc = pd.read_csv(est.DATA / "decay_form_compare.csv")
            st.markdown("**감쇠식 비교**")
            table(fc[["label", "tacoma_d_aic", "jh_cv_rmse_forest", "auc2012_forest", "median_100m", "median_300m",
                             "median_500m"]]
                         .rename(columns={"label": "식", "tacoma_d_aic": "타코마 ΔAIC (0 = 최선)",
                                          "jh_cv_rmse_forest": "장항 묶음 CV RMSE (log, 숲 반영)",
                                          "auc2012_forest": "2012 오염분포도 AUC (숲 반영)",
                                          "median_100m": "굴뚝 100 m 중앙값 (mg/kg)", "median_300m": "300 m",
                                          "median_500m": "500 m"})
                         .style.format({"타코마 ΔAIC (0 = 최선)": "{:,.0f}", "장항 묶음 CV RMSE (log, 숲 반영)": "{:.3f}",
                                        "2012 오염분포도 AUC (숲 반영)": "{:.3f}", "굴뚝 100 m 중앙값 (mg/kg)": "{:,.0f}",
                                        "300 m": "{:,.0f}", "500 m": "{:,.0f}"}, na_rep="—"),
                         hide_index=True, use_container_width=True)
            pp7 = plume.load_params()
            main = fc[fc["wind"].astype(str) == "True"].set_index("form")
            ok_phys = main[~(main["L_m"] < 0)]                    # 지수 항이 멀수록 커지는(L < 0) 식은 물리적으로 맞지 않음
            best_phys = ok_phys["tacoma_d_aic"].idxmin()
            m100 = main["median_100m"]
            cap(f"결론: 기본 식(오프셋 거듭제곱, 기울기 b = {pp7['DECAY_B']:.2f}, r0 = {pp7['R0_M']:.0f} m)을 그대로 쓴다. 타코마 "
                f"{pp7['N_MEASURED'] + pp7['N_CENSORED']:,.0f}개 구획에서 AIC가 가장 낮은 거듭제곱 × 지수는 지수 항이 멀수록 커지는 "
                f"방향(L < 0)으로 맞춰져 물리적으로 맞지 않고, 나머지 식 중 적합도가 가장 좋은 것은 "
                f"{'기본 식' if best_phys == 'power_offset' else main.loc[best_phys, 'label']}이다. 거듭제곱 형태는 Xing 2019·"
                "Svendsen 2007, 기울기 −1 부근은 Xing 2019가 지지한다. r0는 후보 중 우도로 고른 경험적 근거리 계수이며 문헌 근거는 없다 "
                f"[미확인]. 장항 묶음 교차검증에서는 지수식이 더 낮다({main.loc['exp', 'jh_cv_rmse_forest']:.3f} < 기본 식 "
                f"{main.loc['power_offset', 'jh_cv_rmse_forest']:.3f}) — 지도는 바꾸지 않고 민감도로 본다. 굴뚝 500 m 안은 장항 실측이 "
                f"없고 식에 따라 크게 다르다(100 m에서 {m100.min():,.0f}~{m100.max():,.0f} mg/kg, {m100.max() / m100.min():.1f}배). "
                f"숲 계수 γ = {pp7['JH_GAMMA_FOREST']:.2f}(숲 100%면 ×{np.exp(pp7['JH_GAMMA_FOREST']):.1f})는 장항 실측(양경 외 2014 "
                "매입구역 포함)에 맞춘 값이며, 비소에 대한 숲 효과 문헌은 엇갈린다(Glass 2004·Douay 2009는 숲이 높고, Zhou 2022는 비소만 "
                "보면 농지가 높음). 자세한 내용은 docs/DATA_PROVENANCE.md 3.7절.")
    cap("지도 배경: EOxCloudless(Sentinel-2 2020, 비상업 CC BY-NC-SA 4.0) · 지형: AWS Terrain Tiles · 참고 지물: "
               "OpenStreetMap · 우려기준: 토양환경보전법 시행규칙 별표3. v1 대시보드는 app_v1.py.")

# ---------------- ② 상세 시뮬레이션 ----------------
elif page == PAGES[1]:
    st.markdown("<style>.cards{margin:2px 0 4px}.card{padding:7px 12px}.card .v{font-size:1.15rem}"
                ".card .k{font-size:.72rem;margin-bottom:2px}.card .s{font-size:.68rem;margin-top:2px}"
                ".stTabs [data-baseweb='tab']{padding:6px 0;font-size:12.5px}.cap{-webkit-line-clamp:1}"
                "div[data-testid='stExpander']{margin-bottom:3px}</style>", unsafe_allow_html=True)
    st.markdown('<div class="sec-h">굴착부터 관리기간 경과까지 하루 단위로 따라가 본 결과예요 '
                '<span title="굴착 → 야적 → 세척 → 되메움·반출, 제자리 안정화(혼합 → 양생 → 검증 → 재처리), '
                '식물정화는 해 단위. 장항 30년 일강수(ERA5)와 야적장·반출 용량 한계를 넣어 반복 계산합니다." '
                'style="cursor:help">ⓘ</span></div>', unsafe_allow_html=True)
    PP = ps.load_params()
    KIND = {"clean": "정화 완료", "backfill": "되메움·정지 완료", "plant": "식재 완료", "established": "관리기간 경과",
            "active": "공사 중"}
    rp0 = rec_plan()                                        # 기본 계획 = ① 최적 공정의 추천 (공법 + 장비)
    prev = rp0["combo"] if rp0 else {}
    with st.expander("공정 계획 바꾸기 (가정값)"), st.form("proc_form"):
        cols = st.columns(len(ACTIVE) + 1)
        combo = {}
        for col, z in zip(cols, ACTIVE):
            m0 = prev.get(z.zone_id, "D")
            m0 = m0 if m0 in ps.SUPPORTED else "D"
            combo[z.zone_id] = col.selectbox(z.name, ps.SUPPORTED, index=ps.SUPPORTED.index(m0),
                                             format_func=METHOD_NAMES.get, key=f"p_{z.zone_id}")
        order = cols[-1].selectbox("굴착 순서", list(ps.ORDERS), format_func=ps.ORDERS.get)
        rp = rec_plan(combo) or rp0                          # 이 조합의 장비 계획 (① 추천 조합이면 ①과 같음)
        eq0 = rp["eq"]
        sig = "_".join(f"{k}{v}" for k, v in sorted(combo.items())) + rp["mode"]   # 조합·기준이 바뀌면 장비 기본값도 새로
        st.markdown("**장비 (기본값 = ① 추천 계획)**")
        w1, w2, w3, w4 = st.columns(4)
        wash_n = w1.number_input("세척 플랜트 (기)", 1, sizing.plant_max(mp), eq0["wash"], key=f"pw_{sig}")
        shift_n = w2.selectbox("세척 교대", [1, 2], index=eq0["shift"] - 1, format_func=lambda x: f"{x}교대", key=f"ps_{sig}")
        haul_n = w3.number_input("굴착·반출 (조)", 1, 30, eq0["haul"], key=f"ph_{sig}")
        stab_n = w4.number_input("안정화 (조)", 1, 30, eq0["stab"], key=f"pst_{sig}")
        a, b, c, d = st.columns(4)
        start_month = a.selectbox("착공 월", list(range(1, 13)), index=int(PP["START_MONTH"]) - 1,
                                  format_func=lambda m: f"{m}월")
        exc_units = b.number_input("굴착 장비 조 수", 1, 30, eq0["exc"], key=f"pe_{sig}",
                                   help=f"1조 {PP['EXC_RATE_T_HR']:g} t/hr (출처 없는 가정값). 세척·반출 공법 흙을 모두 판다. "
                                        "기본값은 ① 추천 계획")
        stock_cap = c.number_input("야적장 용량 (m³)", 1000, 500000, int(PP["STOCKPILE_CAP_M3"]), 1000,
                                   help="세척 대기 흙. 차면 세척 공법 흙의 굴착을 멈춘다")
        queue_cap = d.number_input("반출 대기장 용량 (m³)", 500, 200000, int(PP["QUEUE_CAP_M3"]), 500,
                                   help="반출 공법 흙과 세척 불합격토(세립분·슬러지 + 기준 초과 조립분). 차면 반출 공법 흙의 "
                                        "굴착과 세척이 멈춘다")
        b, c, d = st.columns(3)
        rain_mm = b.slider("굴착·운반 중단 일강수 (mm)", 1, 50, int(PP["RAIN_STOP_MM"]),
                           help="이 값 이상 비가 온 날은 굴착·운반을 멈춘다. 세척 플랜트는 계속 돈다(지붕 가정)")
        batch_sd = c.slider("세척률 배치 흔들림 (%p)", 0, 15, int(PP["WASH_BATCH_SD"]),
                            help="회차마다 뽑은 현장 평균 세척률 주위로 날마다 흔들리는 크기(표준편차). 근거 없는 가정")
        n_runs = d.select_slider("반복 횟수", [150, 300, 500], value=150,
                                 help="150회가 ① 추천 계산과 같은 횟수라 숫자가 ①과 똑같이 나온다")
        st.markdown("**안정화(B)**")
        a, b, c, d = st.columns(4)
        cure = a.number_input("양생 기간 (일)", 0, 180, int(PP["STAB_CURE_DAYS"]),
                              help=f"섞은 뒤 시료를 뜰 때까지. 시험 결과까지 {PP['STAB_TEST_DAYS']:g}일이 더 걸린다고 가정")
        target = b.slider("합격선 시나리오 (저감률 %, 가정)", 0, 90, int(PP["STAB_TARGET_RED"]),
                          help="블록의 생물학적접근성 비소 저감률이 이 값 이상이면 합격. 법정 기준이 아니라 위해성평가로 정할 "
                               "목표를 가정한 값. 문헌 저감률 범위는 29~86%")
        stab_sd = c.slider("블록별 저감률 흔들림 (%p)", 0, 30, int(PP["STAB_BATCH_SD"]),
                           help="회차마다 뽑은 현장 평균 저감률 주위로 블록마다 흔들리는 크기(표준편차). 근거 없는 가정")
        retry = d.number_input("재처리 최대 횟수", 0, 5, int(PP["STAB_MAX_RETRY"]),
                               help="불합격 블록을 다시 섞는 횟수 한도(같은 단가). 넘기면 아래 설정에 따라 굴착·반출로 바꾸거나 "
                                    "'다른 공법 필요'로 센다")
        to_disp = st.toggle("한도 넘긴 블록은 굴착·반출로", value=bool(PP["STAB_FAIL_TO_DISP"]),
                            help="재처리 한도를 넘긴 안정화 블록은 세척·반출 공법 흙을 다 처리한 뒤 굴착·반출로 바꾼다 (가정)")
        st.markdown("**식물정화(C)**")
        a, b, c = st.columns(3)
        ps_, pe_ = int(PP["PHYTO_PLANT_START"]), int(PP["PHYTO_PLANT_END"])
        crew = a.number_input("식재 인원 (명)", 1, 5000, int(PP["PHYTO_CREW"]), 1,
                              help=f"1 ha를 고르고 심는 데 {PP['PHYTO_LABOR_MD_HA']:g}인·일 (표준품셈 식재면 고르기 + 초화류 식재 "
                                   f"보통, 5본/m²). 식재 기간({ps_ // 100}/{ps_ % 100}~{pe_ // 100}/{pe_ % 100}) 안에 못 심은 블록은 "
                                   "그해를 건너뛴다")
        prep = crew / PP["PHYTO_LABOR_MD_HA"]
        replant = b.toggle("해마다 다시 심기 (노지 월동 생존율 10% 미만)", value=bool(PP["PHYTO_REPLANT"]),
                           help="끄면 월동 시설이 있다고 보고 한 번 심은 블록은 해마다 한 해 내내 자란다")
        veg_m = c.number_input("관리기간 경과까지 (개월, 식재 후)", 0, 120, int(PP["VEG_ESTABLISH_MONTHS"]),
                               help="이 기간이 지나면 '관리기간 경과'으로 본다. 피복률은 계산하지 않음")
        a, b = st.columns([1, 3])
        bf_units = a.number_input("되메움·다짐 조 수", 1, 30, eq0["backfill"], key=f"pb_{sig}",
                                  help=f"1조 하루 {PP['BACKFILL_M3_DAY']:g} m³ (표준품셈 3-4-7 대형장비). 정화가 끝난 블록이 끝난 "
                                       "순서대로 줄을 선다. 기본값은 ① 추천 계획")
        cold_on = b.toggle("한파 중단", value=bool(PP["COLD_STOP_ON"]),
                           help=f"일최저기온 {PP['COLD_STOP_C']:g}°C 이하인 날 모든 작업 중단 (공동주택 가이드라인 토목 기준)")
        st.form_submit_button("계산", type="primary")
    pv = {**PP, "START_MONTH": start_month, "EXC_UNITS": exc_units, "STOCKPILE_CAP_M3": stock_cap,
          "QUEUE_CAP_M3": queue_cap, "RAIN_STOP_MM": rain_mm, "WASH_BATCH_SD": batch_sd,
          "COLD_STOP_ON": int(cold_on), "STAB_CURE_DAYS": cure, "STAB_TARGET_RED": target, "STAB_BATCH_SD": stab_sd,
          "STAB_MAX_RETRY": retry, "STAB_FAIL_TO_DISP": int(to_disp), "PHYTO_CREW": crew,
          "BACKFILL_UNITS": bf_units,
          "PHYTO_REPLANT": int(replant), "VEG_ESTABLISH_MONTHS": veg_m}
    O2 = {**PLAN_OPTS, "WASH_UNITS": int(wash_n), "WASH_SHIFTS": int(shift_n), "DISP_UNITS": int(haul_n),
          "STAB_UNITS": int(stab_n)}
    eq_now = {"wash": int(wash_n), "shift": int(shift_n), "exc": int(exc_units), "haul": int(haul_n),
              "backfill": int(bf_units), "stab": int(stab_n)}
    pv_default = all(float(pv[k]) == float(PP[k]) for k in PP if k not in ("EXC_UNITS", "BACKFILL_UNITS"))
    same_as_plan = eq_now == eq0 and order == "zone_asc" and pv_default
    if "F" in combo.values() and not offsite_ok:
        note("반출처리는 법정 반출 사유가 있어야 써요",
             "토양환경보전법 제15조의3③·시행규칙 제19조: 오염토양은 그 부지에서 정화하는 것이 원칙입니다. 사이드바 '반출정화 사유 "
             "인정'이 꺼져 있어 비교용 계산이에요.")
    res = process_run(tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(O2.items())),
                      n_runs, conc_src, depth)
    if res is None:
        note("처리할 구역이 없습니다")
        st.stop()
    st.session_state["proc_args"] = {"combo": combo, "order": order, "pv": pv, "n": n_runs, "opts": O2}   # ⑥ 공정 계획이 같은 계획을 읽는다
    units = res["units"]
    mo = res["months"]
    unfinished = float(np.isnan(mo).mean())
    on_time = ps.on_time_share(res)
    cost_mid = ps.pq(res["cost"], .5)                      # 완공 예상원가 중앙값 (미정이면 inf)
    bid0 = float(rp["opt_args"][7]) if same_as_plan else         (cost_mid if np.isfinite(cost_mid) else float(np.median(res["spent_cost"]))) * 1.1   # ①과 같은 계약금액
    tc0 = fleet_mod.time_costs(res, O2, pv, fleet_mod.load_params(), bid_won=bid0)
    total_mid = ps.pq(tc0["total"], .5)                    # ①의 '드는 돈'과 같은 정의: 처리 원가 + 장비 유휴비 + 지체상금
    st.markdown(f'<div class="t-meta" style="margin:2px 0 6px">'
                + (f'① {dc.MODES[rp["mode"]]["label"]} 추천 계획이에요' if same_as_plan and rp["is_rec"] else
                   "직접 바꾼 계획이에요 (① 추천과 다름)") + " · "
                + " · ".join(f"{ZMAP[z].name.split(' · ')[0]} {M_SHORT[combo[z]]}" for z in combo) + " · "
                + _fleet_text(eq_now, set(combo.values())) + "</div>", unsafe_allow_html=True)
    rain_days, work_days = res["counts"]["rain"], res["counts"]["work"]
    unresolved = float(res["unresolved"].mean())
    st.markdown(ui.cards([
        ("끝나는 시점 (10번 중 8번)", ps.fmt_q(ps.pq(mo, .8), "", "{:,.0f}"), "개월" if np.isfinite(ps.pq(mo, .8)) else "",
         f"중앙값 {ps.fmt_q(ps.pq(mo, .5))} · 10~90% {ps.fmt_q(ps.pq(mo, .1))} ~ {ps.fmt_q(ps.pq(mo, .9))}개월 · {start_month}월 착공"
         + (f" · 상한 안 미완료 {unfinished:.0%}" if unfinished else "")
         + (f" (안정화 실패 미해결 {unresolved:.0%})" if unresolved else "")),
        ("기한 안 준공 확률", f"{on_time:.0%}", "", f"기한 {deadline}개월 · 반복 {res['runs']}회 표준오차 ±{np.sqrt(on_time * (1 - on_time) / res['runs']):.0%}p (모형 안의 오차)"),
        ("드는 돈 (중앙값)", ps.fmt_q(total_mid / 1e8, "", "{:,.0f}", "미정"), "억" if np.isfinite(total_mid) else "",
         f"처리 원가 {ps.fmt_q(cost_mid / 1e8, '', '{:,.0f}', '미정')}억 + 장비 유휴비·지체상금"),
        ("비로 굴착·운반·혼합을 멈춘 작업일", f"{np.median(rain_days):,.0f}", "일",
         f"작업일의 {np.median(rain_days / np.maximum(work_days, 1)):.0%} (회차 중앙값)"),
    ]), unsafe_allow_html=True)
    isb = units.method == "B"
    if isb.any():
        a_b = units.area_ha[isb]
        fail_share = res["failed"][:, isb] @ a_b / a_b.sum()
        retried = (res["passes"][:, isb] > 1) @ a_b / a_b.sum()
        st.markdown(ui.cards([
            ("안정화 면적", f"{a_b.sum():,.0f}", "ha", f"블록 {isb.sum():,}개 · 장비 {O2['STAB_UNITS']}조 · 하루 "
             f"{np.median(res['caps']['stab_day']):,.0f} t(중앙값)"),
            ("다시 섞은 면적 (중앙값)", f"{np.median(retried):.0%}", "", f"합격선 저감률 {target}% · 문헌 범위 29~86%"),
            ("재처리 한도를 넘긴 회차", f"{(fail_share > 0).mean():.0%}", "",
             f"그런 회차에서 미달 면적 중앙값 {np.median(fail_share[fail_share > 0]) if (fail_share > 0).any() else 0:.0%} · "
             + ("굴착·반출로 전환" if to_disp else "다른 공법 필요, 준공 계산에서 뺌")),
            ("총농도 기준", "미달" if not O2["RISK_BASED_OK"] else "위해성 목표", "",
             "안정화는 총농도를 줄이지 않음 · 사이드바 '위해성 기반 목표 승인'" + (" 꺼짐" if not O2["RISK_BASED_OK"]
                                                                          else " 켜짐")),
        ]), unsafe_allow_html=True)
        if not O2["RISK_BASED_OK"]:
            note("위해성 승인 꺼짐 · 안정화 구역은 총농도 기준 미달",
                 "사이드바 '위해성 기반 목표 승인'이 꺼져 있습니다. 이 화면은 안정화 블록이 검증 시험을 통과하면 '정화 완료'로 "
                 "그리지만, 총농도는 그대로라 토양오염우려기준으로는 미달입니다(④·⑤ 화면의 기준 달성 확률과 같은 판단).")
    isc = units.method == "C"
    if isc.any():
        a_c = units.area_ha[isc]
        cl_c = res["clean"][:, isc]
        yrs_all = np.where(np.isnan(cl_c).any(axis=1), np.nan, np.max(np.nan_to_num(cl_c), axis=1) / 365.25)
        share = {y: (cl_c <= y * 365.25) @ a_c / a_c.sum() for y in (5, 15, 30, 50, 100)}
        done_p = float(np.isfinite(yrs_all).mean())
        st.markdown(ui.cards([
            ("식물정화 면적", f"{a_c.sum():,.0f}", "ha", f"블록 {isc.sum():,}개 · 식재 {crew:,}명 = 하루 {prep:.2f} ha"),
            ("15년 안에 기준 도달 (중앙값)", f"{np.median(share[15]):.0%}", "",
             f"30년 {np.median(share[30]):.0%} · 50년 {np.median(share[50]):.0%} · 100년 {np.median(share[100]):.0%}"),
            ("모든 블록이 끝나는 해 (중앙값)",
             f"{np.nanmedian(yrs_all):,.0f}" if done_p >= 0.5 else f"{PP['PHYTO_MAX_YEARS']:g}+", "년",
             f"{PP['PHYTO_MAX_YEARS']:g}년 안에 다 끝나는 회차 {done_p:.0%}"),
            ("다시 심은 면적 (누계 중앙값)", f"{np.median(res['replant_ha']):,.0f}", "ha",
             "다시 심는 비용은 단가에 없어 원가에 넣지 않음" if replant else "월동 시설 가정 (다시 심지 않음)"),
        ]), unsafe_allow_html=True)
        note("식물정화는 수십 년 이상 걸리는 블록이 많아요",
             "식물정화는 블록에서 가장 높은 칸이 기준까지 내려가야 끝납니다. 고사리 제거량(0.35~5 kg/ha·년)이 작아 수십 년 "
             "이상 걸리는 블록이 많고, 식재 조가 봄 식재 기간 안에 다 못 심으면 늦게 심은 블록은 그해 덜 자라거나 건너뜁니다. "
             "식물정화 블록이 하나라도 시뮬레이션 상한(15년) 안에 끝나지 않으면 준공 시점은 '상한 초과'로 나옵니다.", tone="info")
    if unfinished > 0:
        note(f"{pct_txt(unfinished)}의 회차가 {PP['MAX_YEARS']:g}년 안에 못 끝남",
             f"{pct_txt(unfinished)}의 회차가 시뮬레이션 상한({PP['MAX_YEARS']:g}년) 안에 끝나지 않았습니다. "
             "장비를 늘리거나 용량 한계를 풀어 보세요" + (" (식물정화 구역이 있으면 대개 그 구역 때문입니다)." if isc.any() else "."))

    st.markdown('<div style="height:46px"></div>', unsafe_allow_html=True)      # 위 지표 상자와 탭 사이 여백 (markdown 아래 −16px 감안)
    t0, t1, t2, t3, t4, t5, t7, t8 = st.tabs(["🎬 3D 타임랩스", "진행 지도", "면적 곡선", "준공 시점 분포", "병목",
                                              "기성(사업비)·지체상금", "에너지·탄소", "장비 계획 최적화"])
    ar = res["areas"]
    max_m = int(ar["month"].iloc[-1])
    with t0:
        d3 = tl3d.build_data(res, float(pv["VEG_ESTABLISH_MONTHS"]), int(pv["PHYTO_HARVEST"]), int(pv["PHYTO_PLANT_START"]),
                             float(pv["BLOCK_M"]))
        components.html(tl3d.html(d3, texture, credit_chip(bm_credit), 450), height=460)
        cap("▶ 재생 · 끌어서 돌리기 · 휠로 확대. 블록 날짜는 공정 시뮬레이션 중앙값이고, 나무 모양·크기는 그림 표현이에요.")
    with t1:
        st.markdown("<style>.st-key-proc_kind div[role=radiogroup]{gap:0 4px}"
                    ".st-key-proc_kind label{white-space:nowrap}</style>", unsafe_allow_html=True)   # 보기 선택은 한 줄로 (좁은 화면에서만 줄바꿈)
        c1, c2 = st.columns([2.6, 1.6])          # 슬라이더 오른쪽 끝 = 아래 지표 상자 오른쪽 끝
        kind = c1.radio("보기", list(KIND), format_func=KIND.get, horizontal=True, key="proc_kind")
        month = c2.slider("착공 후 개월", 0, max_m, min(int(ps.pq(mo, .5) // 2) if np.isfinite(ps.pq(mo, .5)) else 12, max_m),
                          key="proc_month")
        dd = month * ps.DAYS_PER_MONTH_CAL
        if kind == "active":
            prob = (((res["exc_start"] <= dd) & ~(res["backfill"] <= dd))
                    | ((res["phyto_start"] <= dd) & ~(res["clean"] <= dd))).mean(axis=0)
            rgb = {1: (71, 85, 105), 2: (254, 215, 170), 3: (251, 146, 60), 4: (234, 88, 12), 5: (154, 52, 18)}
        else:
            prob = ps.unit_probability(res, kind, month)
            rgb = {1: (71, 85, 105), 2: (204, 251, 241), 3: (94, 234, 212), 4: (20, 184, 166), 5: (15, 118, 110)}
        bins = np.digitize(prob, [1e-9, 0.25, 0.5, 0.75]) + 1        # 0 → 1, (0, .25) → 2, … , ≥ .75 → 5
        grid = np.nan_to_num(ps.paint(units, bins, conc.shape), nan=0).astype(int)
        left, right = st.columns([3.2, 1.4])
        with left:
            layers = list(base_layers) + [raster.bitmap(raster.class_image_url(grid, rgb, alpha=215), lats, lons,
                                                        "proc")] + maps.landmarks()
            st.pydeck_chart(maps.deck(layers, maps.VIEW_2D), height=520)
            st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
            names = ["0% (아직)" if kind != "active" else "0% (공사·식물정화 중 아님)", "0~25%", "25~50%", "50~75%",
                     "75% 이상"]
            st.markdown(maps.legend_html([(f"{KIND[kind]} 확률 {n}", list(rgb[k])) for k, n in enumerate(names, 1)]),
                        unsafe_allow_html=True)
        with right:
            row = ar.iloc[min(month, max_m)]
            st.markdown(ui.cards([
                (f"{month}개월째 정화 완료", f"{row['clean_p50']:,.0f}", "ha",
                 f"10~90%: {row['clean_p10']:,.0f} ~ {row['clean_p90']:,.0f} · 전체 {units.area_ha.sum():,.0f} ha"),
                ("식재 완료", f"{row['planted_p50']:,.0f}", "ha",
                 f"10~90%: {row['planted_p10']:,.0f} ~ {row['planted_p90']:,.0f}"),
                ("공사 중 (파헤친 땅)", f"{row['disturbed_p50']:,.0f}", "ha",
                 f"10~90%: {row['disturbed_p10']:,.0f} ~ {row['disturbed_p90']:,.0f}"),
                ("관리기간 경과", f"{row['established_p50']:,.0f}", "ha",
                 f"식재 후 {veg_m}개월 · 10~90%: {row['established_p10']:,.0f} ~ {row['established_p90']:,.0f}"),
            ] + ([("식물정화 중", f"{row['phyto_p50']:,.0f}", "ha",
                   f"10~90%: {row['phyto_p10']:,.0f} ~ {row['phyto_p90']:,.0f}")] if isc.any() else []),
                cols=1), unsafe_allow_html=True)
        cap(f"블록 = 50 m 칸 안에서 같은 구역인 10 m 칸들 ({units.n:,}개). 색은 {res['runs']}회 반복 중 그 개월째까지 "
            f"'{KIND[kind]}'였던 비율. 정화 완료 = 블록 흙을 모두 파서 씻고, 조립분 합격토는 검증 결과(세척 뒤 "
            f"{PP['WASH_VERIFY_DAYS']:g}일, 가정)가 나오고 불합격토(세립분·슬러지 + 기준 초과 조립분)는 반출까지 끝남 "
            f"(안정화 블록은 섞은 뒤 양생 {cure}일 + 시험 {PP['STAB_TEST_DAYS']:g}일 뒤 합격 판정). "
            f"식물정화 블록은 그 블록의 가장 높은 칸이 기준까지 내려간 해의 수확일. 관리기간 경과 = 식재 후 {veg_m}개월(가정). "
            f"되메움·정지(안정화는 복토·정지, 식물정화는 없음)는 정화가 끝난 순서대로 {bf_units}조 × 하루 "
            f"{PP['BACKFILL_M3_DAY']:g} m³(표준품셈), 식재는 그다음 표준시방서 식재 적기(중부 봄 3/10~5/20·가을 10/1~11/30) "
            f"(조 수·서천 지역 구분은 가정). 굴착 순서: {ps.ORDERS[order]}.")
    with t2:
        fig = go.Figure()
        traces = [("disturbed", "공사 중 (파헤친 땅)", "#fb923c"), ("clean", "정화 완료", "#2dd4bf"),
                  ("planted", "식재 완료", "#4ade80"), ("established", "관리기간 경과", "#a3e635")]
        if isc.any():
            traces.append(("phyto", "식물정화 중", "#c084fc"))
        for key, name, color in traces:
            fig.add_trace(go.Scatter(x=ar["month"], y=ar[f"{key}_p90"], line=dict(width=0), showlegend=False,
                                     hoverinfo="skip"))
            fig.add_trace(go.Scatter(x=ar["month"], y=ar[f"{key}_p10"], fill="tonexty", line=dict(width=0),
                                     fillcolor=color + "33", showlegend=False, hoverinfo="skip"))
            fig.add_trace(go.Scatter(x=ar["month"], y=ar[f"{key}_p50"], name=name, line=dict(color=color, width=3),
                                     hovertemplate="%{x}개월째 %{y:,.0f} ha<extra>" + name + "</extra>"))
        fig.add_vline(x=deadline, line=dict(color="#f87171", dash="dash"), annotation_text=f"기한 {deadline}개월")
        fig.update_layout(height=330, xaxis_title="착공 후 개월", yaxis_title="면적 (ha)",
                          legend=dict(orientation="h", y=-0.2),
                          title=dict(text="착공 후 개월째마다 면적 (선 = 중앙값, 띠 = 10~90%)", font=dict(size=14)))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap(f"공사 중 = 굴착을 시작했지만 되메움이 끝나지 않은 면적. 관리기간 경과은 식재 후 {veg_m}개월(가정)이에요.")
    with t3:
        fig = go.Figure(go.Histogram(x=mo[~np.isnan(mo)], nbinsx=40, marker_color="#a78bfa", opacity=.85,
                                     name="준공 시점"))
        fig.add_vline(x=deadline, line=dict(color="#f87171", dash="dash"), annotation_text=f"기한 {deadline}개월")
        fig.update_layout(height=360, xaxis_title="착공 후 준공까지 (개월, 되메움·정지 완료 기준)",
                          yaxis_title="반복 횟수", showlegend=False)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        q = [ps.pq(mo, x) for x in (.1, .5, .8, .9)]
        _qm = lambda v, lab: mcell(ps.fmt_q(v), "개월" if np.isfinite(v) else "", lab,
                                 "" if not np.isfinite(v) else "ok" if v <= deadline else "warn")
        st.markdown('<div class="cand" style="grid-template-columns:minmax(0,1fr)"><div class="mets">'
                    + _qm(q[0], "P10 · 10번 중 1번") + _qm(q[1], "P50 · 중앙값") + _qm(q[2], "P80 · 10번 중 8번")
                    + _qm(q[3], "P90 · 10번 중 9번")
                    + mcell(f"{on_time:.0%}", "", f"기한 {deadline}개월 안 준공", "ok" if on_time >= 0.8 else "warn")
                    + mcell(f"{unfinished:.0%}", "", "상한 안 미완료", "warn" if unfinished > 0 else "") + "</div></div>",
                    unsafe_allow_html=True)
        cap("P80 = 10번 중 8번은 그 안에 끝나는 기간이에요.")
    with t4:
        bd = O2["SOIL_BD"]
        fig = go.Figure()
        cap_lines = {}                                   # 용량이 같은 저장소는 선·이름표 하나로 (겹쳐서 글자가 깨지지 않게)
        for key, name, color, capv in (("stock", "야적장 (세척 대기)", "#F59F00", stock_cap),
                                       ("queue", "반출 대기장", "#f472b6", queue_cap),
                                       ("vpile", "처리토 적치장 (검증 대기)", "#2dd4bf", PP["TREATED_PILE_CAP_M3"])):
            qd = res["q"][key]
            fig.add_trace(go.Scatter(x=qd["month"], y=qd["p50"] / bd, name=name, line=dict(color=color, width=3)))
            cap_lines.setdefault(float(capv), (color, []))[1].append(name.split(" (")[0])
        for capv, (color, names) in cap_lines.items():
            fig.add_hline(y=capv, line=dict(color=color, dash="dot"),
                          annotation_text=" · ".join(names) + f" 용량 {capv:,.0f} m³")
        fig.update_layout(height=300, xaxis_title="착공 후 개월 (그달 첫날 값)", yaxis_title="쌓인 흙 (m³, 중앙값)",
                          legend=dict(orientation="h", y=-0.25))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cnt = res["counts"]
        bars = {"비로 굴착·운반 중단": cnt["rain"], "야적장이 차서 굴착 대기": cnt["exc_full"],
                "반출 대기장이 차서 세척 멈춤": cnt["plant_blocked"], "처리토 적치장이 차서 세척 멈춤": cnt["pile_full"],
                "야적장이 비어 세척 플랜트 대기": cnt["plant_starved"]}
        fig = go.Figure(go.Bar(x=[float(np.median(v)) for v in bars.values()], y=list(bars), orientation="h",
                               marker_color=["#60a5fa", "#F59F00", "#f472b6", "#2dd4bf", "#6b7280"],
                               text=[f"{np.median(v):,.0f}일" for v in bars.values()], textposition="outside"))
        fig.update_layout(height=290, xaxis_title="작업일 수 (회차 중앙값)", margin=dict(l=10, r=40))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        hday = np.diff(res["curves"]["H"], axis=1, prepend=0.0).max(axis=1)        # 회차마다 가장 많이 반출한 날
        hcap = PP["HAUL_DAY_CAP_SENS_T"]
        cap(f"하루 능력: 굴착 {res['caps']['exc_day']:,.0f} t · 세척 {np.median(res['caps']['wash_day']):,.0f} t(중앙값) · "
            f"반출 {res['caps']['haul_day']:,.0f} t(반출 장비 능력, 하루 반출 상한 없음) · 안정화 혼합 "
            f"{np.median(res['caps']['stab_day']):,.0f} t(중앙값, 굴착 장비와 따로 움직임). 처리토 적치장 용량 "
            f"{PP['TREATED_PILE_CAP_M3']:,.0f} m³·검증 {PP['WASH_VERIFY_DAYS']:g}일은 가정. 비로 멈춘 날은 착수 뒤 준공까지 센 값. "
            "가장 느린 공정 앞에서 흙이 쌓이고, 그 뒤 공정은 놉니다. '야적장이 차서 굴착 대기'가 크면 세척 플랜트가 병목, "
            "'세척 플랜트 대기'가 크면 굴착이 병목입니다. "
            f"민감도: 하루 반출 상한 {hcap:,.0f} t(출처 없는 가정)을 두면 — 이 계획에서 가장 많이 반출한 날은 중앙값 "
            f"{np.median(hday):,.0f} t" + (f"이라 회차의 {(hday > hcap + 1e-6).mean():.0%}가 그 상한에 걸린다."
                                         if (hday > hcap + 1e-6).any() else "이라 상한에 걸리지 않는다."))
    with t5:
        qc = res["q"]["cost"]
        g = 1.0                                     # 총사업비 단가라 일반관리비를 다시 곱하지 않는다 (cost.md E9)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=qc["month"], y=qc["p90"] * g / 1e8, line=dict(width=0), showlegend=False,
                                 hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=qc["month"], y=qc["p10"] * g / 1e8, fill="tonexty", line=dict(width=0),
                                 fillcolor="rgba(45,212,191,.2)", showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=qc["month"], y=qc["p50"] * g / 1e8, name="누적 사업비",
                                 line=dict(color="#2dd4bf", width=3)))
        fig.update_layout(height=300, xaxis_title="착공 후 개월", yaxis_title="누적 사업비 (억 원, 단가 × 처리 물량)",
                          showlegend=False)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cc = res["curves"]["cost"] * g
        yd = np.minimum(np.round(np.arange(0, max_m / 12 + 2) * 365.25).astype(int), cc.shape[1] - 1)
        yearly = np.diff(cc[:, yd], axis=1)
        keep = yearly.max(axis=0) > 0
        _yr = pd.DataFrame({"착공 후": [f"{k + 1}년차" for k in range(yearly.shape[1])],
                            "중앙값(억)": np.median(yearly, axis=0) / 1e8,
                            "10~90% 범위(억)": [f"{a:,.0f} ~ {b:,.0f}" for a, b in
                                              zip(np.quantile(yearly, .1, axis=0) / 1e8, np.quantile(yearly, .9, axis=0) / 1e8)]})[keep]
        st.markdown(bar_table(_yr, {"중앙값(억)": ""}), unsafe_allow_html=True)      # 막대 = 해마다 들어가는 돈 (중앙값)
        st.markdown("**지체상금·손실 확률**")
        bid_eok = st.number_input("계약금액 (억 원)", 1, 1000000, int(round((cost_mid if np.isfinite(cost_mid) else float(np.median(res["spent_cost"]))) / 1e8 * 1.1)),
                                  help="기본값은 완공 예상원가 중앙값 × 1.1 (임의 시작값). ⑤ 화면의 입찰가와 같은 뜻")
        bid_won = bid_eok * 1e8
        tc5 = fleet_mod.time_costs(res, O2, pv, fleet_mod.load_params(), bid_won=bid_won)
        pen = tc5["penalty"]
        idle_ud = sum(tc5["idle_days"][k] for k in fleet_mod.KEYS)              # 공정 때문에 논 작업일 (조·기마다 합)
        profit = bid_won - tc5["total"]
        und = np.isnan(profit)                          # 완공원가를 정할 수 없는 회차 (안정화 실패 처리 등) — 0원으로 치지 않는다
        loss_lo = float((~und & (profit < 0)).mean())    # 분모는 전체 N회
        loss_hi = float(((profit < 0) | und).mean())
        st.markdown(ui.cards([
            ("지체상금 (중앙값)", f"{np.median(pen) / 1e8:,.0f}", "억", f"P90 {np.quantile(pen, .9) / 1e8:,.0f}억 · 하루 "
             f"{O2['DELAY_RATE_PER_DAY'] * 1000:g}/1000, 상한 {O2['DELAY_CAP']:.0%} (국가계약법)"),
            ("계획 차액 (중앙값)", f"{np.median(tc5['extra']) / 1e8:,.1f}", "억",
             f"장비 유휴비 (유휴 작업일 중앙값 {np.median(idle_ud):,.0f}일, 집행기준 제73조⑤) · 공기 차이 간접비는 미산정"),
            ("손실 확률", f"{loss_lo:.0%}" if not und.any() else f"{loss_lo:.0%}~{loss_hi:.0%}", "",
             "계약금액 < 완공원가 + 계획 차액 + 지체상금" + (f" · 원가 미정 회차 {und.mean():.0%} 포함 범위" if und.any() else "")),
            ("기대 이익", f"{profit.mean() / 1e8:,.0f}" if not und.any() else "미정", "억",
             "반복 평균" if not und.any() else f"원가 미정 회차 {und.mean():.0%}"),
        ]), unsafe_allow_html=True)
        cap(f"처리한 날에 단가를 쌓았습니다: 세척 = 씻은 물량(m³) × 세척 단가, 반출 = 내보낸 무게(t) × 반출 단가, 안정화 = "
            f"처음 섞은 물량(m³) × 안정화 단가(재처리는 단가 미정이라 원가에 넣지 않음), 식물정화 = 처음 심은 날 면적 × 면적 단가"
            f"(해마다 다시 심는 비용은 미산정). 상한 안에 못 끝난 회차는 "
            f"지체상금을 상한까지 매겼습니다. 단가 범위와 "
            f"기준은 사이드바·⑤ 화면과 같습니다. 완공 예상원가 중앙값 {ps.fmt_q(ps.pq(res['cost'], .5) / 1e8, '억', '{:,.0f}', '미정')} "
            f"단가가 총사업비 단가라 일반관리비를 다시 곱하지 않았습니다. "
            "누적 사업비 곡선과 총 사업비에는 지체상금·계획 차액이 들어 있지 않고, 위 카드에서 따로 계산합니다(계산 방법은 "
            "'에너지·탄소' 탭 아래 표).")
    with t7:
        en = en_mod.account(res, O2, pv)
        tcost = fleet_mod.time_costs(res, O2, pv, fleet_mod.load_params(), bid_won=bid_won)
        med = lambda a: float(np.median(a))
        st.markdown(ui.cards([
            ("전력 (세척 플랜트)", f"{med(en['mwh']):,.0f}", "MWh",
             f"계약전력 {med(en['contract_kw']):,.0f} kW · 세척 {med(en['months_on']):,.0f}개월"),
            ("경유 (굴착·반출·혼합·되메움)", f"{med(en['diesel_L']) / 1000:,.0f}", "kL",
             f"참고 경유값 {med(en['diesel_krw_ref']) / 1e8:,.0f}억 (단가에 포함되어 원가에 더하지 않음)"),
            ("탄소 배출", f"{med(en['co2_t']):,.0f}", "tCO₂",
             f"전력 {med(en['co2_elec_t']):,.0f} · 경유 {med(en['co2_diesel_t']):,.0f}"),
            ("전기요금", f"{med(en['elec_krw']) / 1e8:,.1f}", "억",
             f"전력량 {med(en['elec_energy_krw']) / 1e8:,.1f} + 기본 {med(en['elec_demand_krw']) / 1e8:,.1f}억 · "
             f"{'2교대' if O2.get('WASH_SHIFTS', 1) >= 2 else '1교대'}"),
        ]), unsafe_allow_html=True)
        mdf = en["monthly"]
        fig = go.Figure()
        fig.add_trace(go.Bar(x=mdf["month"], y=mdf["mwh_p50"], name="전력 (MWh)", marker_color="#F59F00"))
        fig.add_trace(go.Scatter(x=mdf["month"], y=mdf["co2_t_p50"], name="탄소 (tCO₂)", yaxis="y2",
                                 line=dict(color="#f87171", width=2)))
        fig.update_layout(height=320, xaxis_title="착공 후 개월", yaxis_title="전력 (MWh, 중앙값)",
                          yaxis2=dict(title="탄소 (tCO₂)", overlaying="y", side="right", showgrid=False),
                          legend=dict(orientation="h", y=-0.3))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        pr = en["price_per_kwh"]
        st.markdown("**장비 계획에 따른 비용 차액**")
        _kvr = lambda ic, lab, val: (f'<div class="row kv"><div class="ic" style="width:30px;height:30px;min-width:30px;font-size:16px">'
                                     f'{ic}</div><div class="tx"><div class="tt">{lab}</div></div><div class="vl">{val}</div></div>')
        st.markdown('<div class="kvbox">'
                    + _kvr("🏢", "공기 차이 간접비 <span class=zt>제73조①</span>",
                           '<span class="tag2">미산정 · 기준 공기 근거 없음</span>')
                    + _kvr("💤", "장비 유휴비 <span class=zt>공정 때문에 논 작업일 · 제73조⑤</span>",
                           f"{med(tcost['idle']) / 1e8:,.1f}억")
                    + _kvr("⏰", "지체상금 <span class=zt>계약금액은 '기성·지체상금' 탭</span>",
                           f"{med(tcost['penalty']) / 1e8:,.1f}억") + "</div>", unsafe_allow_html=True)
        cap("반입·반출비, 현장 관리비, 일반관리비는 단가(총사업비 ÷ 물량)에 이미 들어 있어 더하지 않는다(장항 235,660원/m³ × "
            "128,263 m³ = 기존 공법 사업비 302억 원, 한국환경공단 2017; FRTR RACER 단가는 마크업 포함). 계획끼리는 차액만 본다: "
            "공기 차이 간접비는 단가의 기준 공기 근거가 없어 넣지 않았다(미산정, 0원이라는 뜻 아님). "
            "보유장비 유휴비 = 장비가격 × 시간당 장비손료계수 × 연간표준가동시간 ÷ 365 × 유휴일 × 1/2(표준품셈 8-3 계수), 세척 "
            "플랜트는 임대료(가정). 비로 쉰 날은 유휴일에서 뺀다. "
            f"전력 = 세척 t × {en_mod.load_params()['WASH_KWH_T']:g} kWh/t(김도형 외 2014, 세척 + 세척수 처리, 15 m³/h급 사례). "
            f"요금 = 한전 산업용(을) 고압A 선택Ⅱ(2026-04-16 시행) 계절·시간대 단가를 운전 시각에 고르게 나눈 값(평균 원/kWh: 여름 "
            f"{pr['summer']:.0f}·봄가을 {pr['spring_fall']:.0f}·겨울 {pr['winter']:.0f}) + 연료비조정·기후환경 14원/kWh(가정), "
            "기본요금은 계약전력(평균 부하) × 8,320원/kW·월. 2교대 시각은 17~01시라 여름·봄·가을 최대부하(15~21시)를 일부 지난다. "
            f"경유 = 표준품셈 장비별 시간당 연료 × 일한 시간 (반출 1조 = 상차 굴착기 + 덤프 15 t {en['per_unit']['trucks_per_crew']}대, "
            "편도 거리는 가정). 탄소 = 경유 2.616 kgCO₂/L(IPCC 2006) + 전력 0.4173 tCO₂eq/MWh(2023 국가 계수). 시간 비용의 "
            "근거와 가정은 ⑧ 화면·docs/DATA_PROVENANCE.md 7.4절.")
    with t8:
      if same_as_plan:
        key = rp["opt_args"]
        target, n_screen = key[8], key[9]
        st.markdown('<div class="t-meta">① 추천과 같은 계획이라 이미 계산한 장비 최적화 결과를 보여 줘요. 위 공정 계획을 바꾸면 '
                    '여기서 다시 최적화할 수 있어요.</div>', unsafe_allow_html=True)
        run_ok = True
      else:
        st.markdown("**장비 수 최적화**")
        with st.form("opt_form"):
            a, b, c = st.columns(3)
            target = a.slider("기한 안 준공 확률 목표", 0.5, 0.95, 0.8, 0.05)
            n_screen = b.select_slider("후보 거르기 반복 수", [30, 40, 60], value=40)
            max_steps = c.slider("최대 걸음 수", 4, 16, 12)
            go_opt = st.form_submit_button("최적화 실행 (1~2분)", type="primary")
        start = {"wash": int(O2["WASH_UNITS"]), "shift": int(O2.get("WASH_SHIFTS", 1)), "exc": int(exc_units),
                 "haul": int(O2["DISP_UNITS"]), "backfill": int(bf_units), "stab": int(O2["STAB_UNITS"])}
        key = (tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(O2.items())), conc_src,
               depth, tuple(sorted(start.items())), bid_won, target, n_screen, 150, max_steps)
        if go_opt:
            st.session_state["opt_key"] = key
        run_ok = st.session_state.get("opt_key") == key
        if not run_ok:
            note("'최적화 실행'을 누르세요",
                 "직접 바꾼 계획(위 공정 계획)에서 출발해 장비를 하나씩 늘려 보며 계산합니다.", tone="info")
      if run_ok:
        if True:
            out = opt_run(*key)
            if not out:
                note("계산할 블록이 없습니다")
            else:
                rec = rp["plan"] if same_as_plan else out["recommended"]     # ① 추천 = 그 기준으로 고른 계획
                has_b = bool((units.method == "B").any())
                fmt_plan = lambda r: (f"세척 {int(r['wash'])}기·{int(r['shift'])}교대 · 굴착 {int(r['exc'])}조 · 반출 "
                                      f"{int(r['haul'])}조 · 되메움 {int(r['backfill'])}조"
                                      + (f" · 안정화 {int(r['stab'])}조" if has_b else ""))
                st.markdown(ui.cards([
                    ("추천 계획", "목표 충족" if out["target_met"] else "가장 빠른 계획", "", fmt_plan(rec)),
                    ("준공 P80", f"{rec['months_p80']:,.1f}" if np.isfinite(rec["months_p80"]) else "상한 초과", "개월",
                     f"기한 안 준공 {rec['on_time']:.0%} (목표 {target:.0%})"),
                    ("총비용 중앙값", f"{rec['cost_p50'] / 1e8:,.0f}", "억",
                     f"처리 원가 {rec['direct_p50'] / 1e8:,.0f} + 계획 차액 {rec['extra_p50'] / 1e8:,.0f} + 지체상금 "
                     f"{rec['penalty_p50'] / 1e8:,.0f}"),
                    ("탄소", f"{rec['co2_p50']:,.0f}", "tCO₂", f"전력 {rec['mwh_p50']:,.0f} MWh"),
                ]), unsafe_allow_html=True)
                if not out["target_met"]:
                    note(f"장비를 늘려도 기한 {deadline}개월 목표({target:.0%})를 못 맞춰요",
                         f"장비를 늘려도 기한 {deadline}개월 안 준공 확률 {target:.0%}를 맞추는 계획이 없습니다. 이 장비 범위"
                         f"(세척 플랜트는 문헌 사례 최대 {sizing.plant_max(mp)}기, 나머지는 조마다 최대 "
                         f"{opt_mod.MAX_UNITS})에서 가장 빠른 계획의 P80은 "
                         f"{rec['months_p80']:,.0f}개월입니다.")
                allp, front, path = out["all"], out["front"], out["path"]
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=allp["cost_p50"] / 1e8, y=allp["months_p80"], mode="markers", name="계산한 계획",
                                         marker=dict(color="#64748b", size=8),
                                         text=[fmt_plan(r) for _, r in allp.iterrows()],
                                         hovertemplate="%{text}<br>총비용 %{x:,.0f}억 · P80 %{y:,.1f}개월<extra></extra>"))
                fig.add_trace(go.Scatter(x=path["cost_p50"] / 1e8, y=path["months_p80"], mode="lines+markers+text",
                                         name="병목 따라가기 경로", line=dict(color="#2dd4bf", width=2),
                                         text=path["step"].astype(str), textposition="top center"))
                fig.add_trace(go.Scatter(x=front["cost_p50"] / 1e8, y=front["months_p80"], mode="markers",
                                         name="파레토 앞면 (150회 재계산)", marker=dict(color="#F59F00", size=13, symbol="star"),
                                         text=[fmt_plan(r) for _, r in front.iterrows()],
                                         hovertemplate="%{text}<br>총비용 %{x:,.0f}억 · P80 %{y:,.1f}개월<extra></extra>"))
                fig.add_hline(y=deadline, line=dict(color="#f87171", dash="dash"), annotation_text=f"기한 {deadline}개월")
                fig.update_layout(height=350, xaxis_title="총비용 중앙값 (억 원, 지체상금 포함)", yaxis_title="준공 P80 (개월)",
                                  legend=dict(orientation="h", y=-0.25))
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
                st.markdown("**걸음마다 늘린 장비 (= 그때의 병목)**")
                # 걸음 = 번호 동그라미, 늘린 장비 = 이모지, 수치 = 칸 (공기는 앞 걸음보다 줄면 초록)
                CH_ICON = {"세척 플랜트": "🧪", "세척 2교대": "🌙", "굴착 조": "⛏️", "반출 조": "🚛", "되메움 조": "🚜",
                           "안정화 조": "🧱", "시작": "🚩"}
                steps_html, prev = [], None
                for _, r in path.iterrows():
                    m80, cst = float(r["months_p80"]), float(r["cost_p50"])
                    tone = "" if prev is None or not (np.isfinite(m80) and np.isfinite(prev)) else "ok" if m80 < prev - 0.05 else ""
                    steps_html.append(
                        f'<div class="cand" style="grid-template-columns:36px minmax(200px,1.2fr) minmax(0,3fr)">'
                        f'<div class="rk">{int(r["step"])}</div><div><b>{CH_ICON.get(r["changed"], "")} {_hx.escape(str(r["changed"]))}'
                        f'{"" if r["changed"] == "시작" else " +1"}</b><div class="eq">{eq_icons(fmt_plan(r).replace("기·", "기 · "))}</div></div>'
                        '<div class="mets" style="grid-template-columns:repeat(5,minmax(0,1fr))">'
                        + mcell(f"{m80:,.1f}" if np.isfinite(m80) else "상한 초과", "개월" if np.isfinite(m80) else "", "준공 P80", tone)
                        + mcell(f"{float(r['on_time']):.0%}", "", "기한 안 준공")
                        + mcell(f"{cst / 1e8:,.0f}" if np.isfinite(cst) else "미정", "억" if np.isfinite(cst) else "", "총비용")
                        + mcell(f"{float(r['extra_p50']) / 1e8:,.0f}", "억", "계획 차액")
                        + mcell(f"{float(r['co2_p50']):,.0f}", "t", "탄소") + "</div></div>")
                    prev = m80
                st.markdown('<div class="cands">' + "".join(steps_html) + "</div>", unsafe_allow_html=True)
                cap(f"계획 {out['n_evaluated']}개를 계산했다(같은 난수로 비교, 후보는 {n_screen}회, 파레토 앞면은 150회). 걸음 규칙: "
                    "지체상금을 뺀 비용 1원당 P80 공기가 가장 많이 주는 장비를 하나 늘린다(지체상금은 상한에 닿으면 계획끼리 차이가 "
                    "없어서 뺀다). 총비용 = 처리 원가(총사업비 단가 × 물량) + 계획 간 차액(장비 "
                    "유휴비 제73조⑤, 일반관리비 제76조) + 지체상금. 단가에 든 반입·현장 관리비는 다시 더하지 않아, 장비를 늘리는 비용은 "
                    "유휴비로만 나타난다. 세척 플랜트 임대료, 간접노무 인원·임금, 반출 거리는 근거가 약한 가정이라 추천 계획이 바뀔 수 있다. "
                    "다른 계획을 쓰려면 위 공정 계획의 장비 수를 바꾸고 '계산'을 누른다.")


# ---------------- ⑧ 공정 중 주의사항 (공정 계획 + 유출수) ----------------
elif page == PAGES[5]:
    render_caution()

# ---------------- ② 정화 결과 (금속 재순환 + 건강 영향) ----------------
elif page == PAGES[6]:
    st.markdown(ui.heading("정화 결과", "정화를 마치면 무엇을 되찾고 무엇이 좋아지는지: 흙에서 되찾는 금속과 주민 건강 영향."),
                unsafe_allow_html=True)
    _tr, _th = st.tabs(["♻️ 금속 재순환", "❤️ 건강 영향"])
    with _tr:
        render_recycle()
    with _th:
        render_health()
