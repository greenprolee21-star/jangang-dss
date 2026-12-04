"""장항 정화 견적·입찰 검토 대시보드 (v2).

사용자: 정화업체·환경 컨설팅사의 견적·설계 담당자.
전제: 정화 물량은 발주처가 정확히 알고 고시한다. 장항에는 실제 발주 문서가 없으므로 시연용 발주 조건을
비소 농도 지도(기본: 타코마 학습 + 장항 실측 맞춤 추정 지도, lib/plume.py)에서 만든다.
공법 효율·단가는 문헌의 최소~최대 범위에서 뽑아 반복 계산한다.
수치는 모두 data/v2/*.csv에서 오고, 출처와 가정 여부는 ⑥ 화면과 docs/DATA_PROVENANCE.md에 정리돼 있다.
v1 대시보드는 app_v1.py로 보존했다 (streamlit run app_v1.py).
"""
import contextlib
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
from lib.site3d import basemaps, credit_html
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
N_PAGES = 11                                                # 아래 PAGES와 같은 수 (사이드바가 화면 번호를 먼저 알아야 해서 여기서 정한다)
try:      # ?page=3 처럼 주소로 화면을 바로 열 수 있다 (발표·공유용). ?page=0 = ① 발주 조건·최적 공정 (기본)
    _start = min(max(int(st.query_params.get("page", 0)), 0), N_PAGES - 1)
except ValueError:
    _start = 0
if "page_i" not in st.session_state:          # 처음 열 때만 주소의 ?page=를 따른다
    st.session_state["page_i"] = _start
if st.session_state["page_i"] == 1:          # 옛 ① 발주 조건 주소(?page=1)는 합친 0번 화면으로
    st.session_state["page_i"] = 0
PG = st.session_state["page_i"]
# 사이드바 묶음마다 그 값을 쓰는 화면 (화면 번호). 발주 조건은 모든 화면이 쓴다
SB_SHIFT = {0, 3, 4, 7, 10}          # 세척 2교대: ①·③은 조합마다 장비를 스스로 정하지만 교대 방식은 이 값을 따른다
SB_FLEET = {4, 7, 10}                # 장비 수: 고른 조합 하나를 계산하는 ④·⑦·⑩
SB_RUNS = {2, 4}                     # 반복 횟수: ②·④의 정적 반복 계산
SB_BID = {4}                         # 허용 손실 확률: ④ 입찰가
SB_MAP = {0, 5, 7, 10}               # 배경 영상: 지도가 있는 화면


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
                           f"{DREF.loc['KECO2017_NONPURCHASE', 'depth_m']:.2f} m(⑥ 화면). 이 안이면 사례와 맞는다. "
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
    risk_ok = st.toggle("위해성 기반 목표 승인", value=bool(D["RISK_BASED_OK"]),
                        help="가정. 켜면 안정화도 '기준 달성'으로 본다. 토양환경보전법 제15조의5는 위해성평가 결과를 정화 범위·"
                             "시기·수준에 반영하도록 허용하며(사전검증·사후관리 조건), 장항 송림숲은 이 절차로 굴착 없이 "
                             f"{JH_ALT_M3:,.0f} m³에 안정화·복토·식생을 적용했다(한국환경공단 2017). 숲 구역을 안정화로 "
                             "본다면 켠 쪽도 사례와 맞는다.")
    basis = st.radio("단가 기준", ["JANGHANG", "FRTR"], horizontal=True,
                     format_func=lambda b: "장항 실적" if b == "JANGHANG" else "FRTR 환산",
                     help="장항 실적: 세척 235,660원/m³(2017년 진행 중 공구), 대안공법(안정화 등) 사업비÷물량. 장항 값이 없는 "
                          "반출·식물정화는 FRTR 환산값을 씁니다. FRTR 환산: 미국 FRTR 비용모델을 물가·환율로 바꾼 값.")
    keep("sb_shift", int(D["WASH_SHIFTS"]) == 2)
    if PG in SB_SHIFT:
        sb_head("운영·장비", "④⑦⑩ 화면" if PG in SB_FLEET else "교대만 · 장비는 조합마다 추천값")
        st.toggle("세척 2교대 (16시간)", key="sb_shift",
                  help="기본은 모든 장비 하루 8시간(근로기준법·표준품셈). 켜면 세척 플랜트만 2교대로 16시간 돌리고, "
                       "굴착·운반·되메움·안정화·식재는 낮 8시간 그대로. 공사기간 산정기준 제11조③의 연속작업(교대근무) "
                       "시나리오. 야간 할증 인건비는 단가에 넣지 않았고, 국내 정화 현장 교대 운영 사례는 확인하지 못함"
                       "[미확인]. 해외 사례: 도쿄 도요스는 세척 플랜트를 24시간 가동(도쿄도 2012). 국내 근거로는 끈 쪽이 맞다.")
    wash_2shift = bool(st.session_state["sb_shift"])
    # 추천 장비 수: ⑦ 화면이 쓰는 조합(⑦ 화면에서 고른 공법 → ③ 상위 조합 → 전 구역 세척 순)과 지금 기한·깊이로 계산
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
            text=f"추천: {sizing.text(REC)} (기한 {deadline}개월, 정적 계산 · 보정 ×{REC['margin']:g}"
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
        sb_head("계산", "②④ 화면" if PG in SB_RUNS and PG not in SB_BID else "④ 입찰가")
        if PG in SB_RUNS:
            st.select_slider("반복 횟수", [500, 1000, 2000, 4000], key="sb_runs",
                             help="효율·단가를 문헌 범위에서 뽑아 반복 계산하는 횟수. 많을수록 분포가 안정되고 느려진다")
        if PG in SB_BID:
            st.select_slider("허용 손실 확률", [0.05, 0.1, 0.2, 0.3], key="sb_loss", format_func=lambda x: f"{x:.0%}",
                             help="입찰가 참고선: 이 확률로 손해를 보는 입찰가를 ④ 화면에 표시한다")
    n_mc, loss_target = int(st.session_state["sb_runs"]), float(st.session_state["sb_loss"])
    bms = basemaps()
    keep("sb_bm", list(bms)[0])
    if PG in SB_MAP:
        sb_head("지도")
        st.selectbox("배경 영상", list(bms), key="sb_bm")
    texture, bm_credit = bms[st.session_state["sb_bm"]]

OPTS = {**D, "standard": STD_AS, "DEPTH_M": depth, "DEADLINE_MONTHS": deadline, "WASH_UNITS": wash_units,
        "WASH_SHIFTS": 2 if wash_2shift else 1,
        "DISP_UNITS": disp_units, "STAB_UNITS": stab_units, "RISK_BASED_OK": int(risk_ok), "COST_BASIS": basis,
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


@st.cache_data(show_spinner="모든 공법 조합을 계산하는 중…")
def comparison(opts_items: tuple, p_items: tuple, depth_m: float, n: int, src: str):
    """③ 조합 비교: 조합마다 그 조합의 추천 장비 수로 계산 (lib/sizing.py). 사이드바 장비 수는 쓰지 않는다."""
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
    """①·③·④ 화면용 동적 계산: ⑦과 같은 시뮬레이터를 공정 계수 기본값(process_params.csv, p_over로 굴착·되메움 조 수 등을
    덮어씀)으로 돌려 준공·원가 분포만 남긴다. fleet_p50 = 계획 간 차액(기한 대비 공기 차이 간접비 + 장비 유휴비, 일반관리비 포함)
    중앙값(lib/fleet.py, ③ 비교용)."""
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
    out["cost_fleet_p50"] = float(np.median(res["cost"] + tc["extra"]))
    return out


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
    """⑩ 화면: 굴착 순서마다 같은 난수로 공정 시뮬레이션을 돌려 지표를 비교한다 (lib/process_plan.order_metrics)."""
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
    """⑩ 화면: 지금 계획(change='')과 장비 하나만 늘린 계획을 같은 난수로 계산 (lib/optimize.evaluate).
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


PAGES = ["① 발주 조건·최적 공정", "(① 발주 조건: 0번 화면으로 합침)", "② 공법별 기준 달성", "③ 조합 비교", "④ 원가·공기·입찰가", "⑤ 공사 중 유출수", "⑥ 근거·가정",
         "⑦ 공정 시뮬레이션", "⑧ 금속 재순환", "⑨ 건강 영향", "⑩ 공정 계획"]
assert len(PAGES) == N_PAGES       # 화면 번호는 사이드바 위에서 먼저 정했다 (PG)
NAV = ["발주 조건·최적 공정", "", "공법 효과", "조합 비교", "원가·입찰", "유출수", "근거", "공정 시뮬", "재순환", "건강",
       "공정 계획"]
NAV_ICON = [":material/target:", ":material/assignment:", ":material/science:", ":material/account_tree:",
            ":material/payments:", ":material/water_drop:", ":material/verified_user:", ":material/calendar_month:",
            ":material/recycling:", ":material/favorite:", ":material/schema:"]


def go_page(i: int):
    """☰ 메뉴에서 화면을 고르면: 화면 번호를 바꾸고 주소(?page=)도 맞춘 뒤(새로고침·공유해도 같은 화면) 목록을 닫는다."""
    st.session_state["page_i"] = i
    st.query_params["page"] = str(i)
    st.session_state["nav_open"] = False


def toggle_nav():
    st.session_state["nav_open"] = not st.session_state.get("nav_open", False)


page_i = st.session_state["page_i"]
page = PAGES[page_i]
# 메뉴: 왼쪽에 지금 화면 이름, 오른쪽 ☰ 버튼. 열림·닫힘은 session_state 하나로만 정한다
# (st.popover는 코드로 닫을 수 없어 한 번 쓰면 다시 안 열리는 문제가 있었다)
_nl, _nr = st.columns([1, 0.09], vertical_alignment="center")
_nl.markdown(f'<div class="navcur"><span class="nn">{page[0]}</span>{NAV[page_i]}</div>', unsafe_allow_html=True)
with _nr:
    _open = st.session_state.get("nav_open", False)
    st.button("", key="nav_toggle", icon=":material/close:" if _open else ":material/menu:", on_click=toggle_nav,
              use_container_width=True, help="화면 목록 닫기" if _open else "화면 목록")
    if _open:
        with st.container(key="navpanel"):          # CSS(.st-key-navpanel)로 버튼 아래에 떠 있는 목록
            st.markdown('<div class="navhead">화면</div>', unsafe_allow_html=True)
            for _i, _name in enumerate(NAV):
                if not _name:                    # 1번(옛 ① 발주 조건)은 0번 화면에 합쳤다
                    continue
                st.button(f"{PAGES[_i][0]}  {_name}", key=f"nav_{_i}", icon=NAV_ICON[_i], on_click=go_page, args=(_i,),
                          type="primary" if _i == page_i else "secondary", use_container_width=True)
# ---------------- 머리 (① 한 화면 대시보드에서는 숨김) ----------------
if page not in (PAGES[0], PAGES[8], PAGES[9]):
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

    st.markdown(ui.heading("발주 조건 · 정화 대상",
                            "장항에는 실제 발주 문서가 없어, 비소 농도 지도에서 기준 초과 칸을 농도 단계별 세 구역으로 나눠 "
                            "시연용 발주 조건을 만들었습니다. 지도는 사이드바에서 고릅니다. 실제 사업에서는 이 표를 발주 문서의 "
                            "구역별 물량·농도로 바꿉니다."), unsafe_allow_html=True)
    classes = np.zeros(conc.shape, int)
    for k, z in enumerate(zones, start=1):
        classes[z.mask] = k
    left, right = st.columns([3.2, 1.6])
    with left:
        if IS_MOCK_MAP:
            pts, pt_color, pt_name = samples.assign(label="가상 시료"), [248, 250, 252], "가상 시료 지점"
        else:
            pts, pt_color, pt_name = measured_points(), [56, 189, 248], "실측 지점 (위치 근사)"
        layers = list(base_layers) + [raster.bitmap(raster.class_image_url(classes, ZONE_RGB), lats, lons, "zones"),
                                      pdk.Layer("ScatterplotLayer", id="samples", data=pts, pickable=not IS_MOCK_MAP,
                                                get_position=["lon", "lat"], get_radius=9 if not IS_MOCK_MAP else 7,
                                                radius_min_pixels=3 if IS_MOCK_MAP else 5,
                                                get_fill_color=pt_color + [235], get_line_color=[2, 6, 23],
                                                stroked=True, line_width_min_pixels=1)] + maps.landmarks()
        fac_legend = []
        if conc_src == "sources":
            layers.append(pdk.Layer("PolygonLayer", id="facilities", data=facility_polygons(), get_polygon="polygon",
                                    filled=True, get_fill_color="fill", get_line_color=[251, 191, 36],
                                    line_width_min_pixels=2, stroked=True, pickable=True))
            fac_legend = [("배출원 후보 (항공사진 판독, ±50 m 이상)", [251, 191, 36])]
        st.pydeck_chart(maps.deck(layers, maps.VIEW_2D), height=560)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
        st.markdown(maps.legend_html([(z.name, list(ZONE_RGB[k])) for k, z in enumerate(zones, start=1)]
                                     + [(pt_name, pt_color)] + fac_legend), unsafe_allow_html=True)
    with right:
        _a = sum(z.area_ha for z in zones)
        _mean = sum(z.mean_conc * z.area_ha for z in zones) / max(_a, 1e-9)
        _max = max((float(z.conc_mgkg.max()) for z in zones if len(z.conc_mgkg)), default=float("nan"))
        st.markdown('<div class="sec-h">오염 지표</div>' + ui.cards([
            ("기준 초과 면적", f"{total_a:,.0f}", "ha", f"우려기준 {STD_AS:g} mg/kg (1지역)"),
            ("정화할 흙", f"{total_v / 1e4:,.1f}", "만 m³", f"깊이 {depth:.2f} m · 약 {total_v * D['SOIL_BD'] / 1e4:,.0f}만 톤"),
            ("평균 농도", f"{_mean:,.0f}", "mg/kg", f"기준의 {_mean / STD_AS:.1f}배 (면적 가중)"),
            ("가장 진한 곳", f"{_max:,.0f}", "mg/kg", f"기준의 {_max / STD_AS:.1f}배"),
        ], cols=2), unsafe_allow_html=True)
        zrow = "".join(
            f'<div class="row"><div class="ic" style="background:rgba{ZONE_RGB[k] + (0.22,)}">'
            f'<span style="color:rgb{ZONE_RGB[k]};font-size:20px">●</span></div>'
            f'<div class="tx"><div class="tt">{z.name.split(" · ")[0]} <span class="zt">{z.name.split(" · ")[1]}</span></div>'
            f'<div class="ds">{z.area_ha:,.0f} ha · {z.volume_m3 / 1e4:,.1f}만 m³ · 평균 {z.mean_conc:,.0f} · '
            f'상위 10% {z.p90_conc:,.0f} mg/kg</div></div></div>'
            for k, z in enumerate(zones, start=1))
        st.markdown(f'<div class="sec-h" style="margin-top:6px">구역 (농도 단계)</div><div class="rows">{zrow}</div>',
                    unsafe_allow_html=True)
        cov_txt = ", ".join(f"{k} {v:.1f} ha" for k, v in COVER_OUT.items())
        cov_note = (("시가지·수면 칸을 물량에서 뺐다" if excl_cover else "물량에 시가지·수면 칸이 들어 있다")
                    + f" (기준 초과 칸 중 {cov_txt}, ESA WorldCover 2021 위성 토지피복). 왼쪽 사이드바에서 바꿀 수 있다. ")
        if IS_MOCK_MAP:
            cap(cov_note + "농도: 가상 시료 80점(굴뚝 거리·북서풍 침적 가정으로 생성, 반경 1.5 km 비소 평균 42.7·최대 169.8 mg/kg인 "
                "실제 표토 조사에 보정)을 로그 정규 크리깅으로 이은 예측 중앙값. 지형 DEM(AWS Terrain Tiles)으로 바다를 뺐다. "
                "구역 경계는 농도 단계로 나눈 것이며 실제 관리 경계가 아니다.")
        else:
            pp = plume.load_params()
            forest_txt = (f"숲 비율(위성 토지피복 © ESA WorldCover project 2021 / Copernicus Sentinel data, CC BY 4.0. "
                          f"숲 100%면 ×{np.exp(pp['JH_GAMMA_FOREST']):.1f})을 더해 "
                          if conc_src == "forest" else "숲 효과 없이 ")
            src_note = ""
            if conc_src == "sources":
                sp_ = src_mod.load_params()
                src_note = (f"농도: 배출원 여러 곳(굴뚝, 공장 핵심부, 원광 하역·야적장)의 기여를 더한 모형. 굴뚝은 타코마에서 배운 "
                    f"거리 감소, 낮은 시설은 거리 척도 {sp_['GROUND_L_M']:.0f} m·감소 지수 {sp_['GROUND_B']:.0f}(후보 15개 중 "
                    "교차검증으로 고름)를 쓰고, 배경·배출원별 세기·숲 계수를 장항 실측 110점에 맞춘 예측 중앙값. 시설 위치는 "
                    "국토지리정보원 국토정보맵 항공사진(1954·1984·1989·2025)에서 굴뚝 기준 방위·거리로 판독한 추정이다. "
                    "아래 '배출원 모형 비교'를 함께 볼 것. 그 아래 설명은 기본 지도(굴뚝 하나) 기준이다. ")
            cap(cov_note + src_note + f"농도: 타코마 ASARCO 구리제련소 실측 {pp['N_MEASURED']:,.0f}개 구획(+굴착 {pp['N_CENSORED']:,.0f}개는 "
                f"하한)으로 맞춘 감소식 — 굴뚝 거리가 2배면 농도 ×{2 ** pp['DECAY_B']:.2f}, 바람이 잦은 쪽이 조금 높음 — 에 "
                f"장항 바람(ERA5)을 넣고, {forest_txt}장항 실측 {pp['JH_N']:.0f}점(우상덕 외 2010 8점, 안진성 외 2017 6점, "
                "양경 외 2014 매입구역 6개 구역 96점)으로 농도 수준을 맞춘 예측 중앙값. 실측 지도가 아니다. "
                "지형 DEM으로 바다를 뺐고, 구역 경계는 농도 단계로 나눈 것이다.")
    if not IS_MOCK_MAP:                          # 지도 근거는 지도·지표 아래 전체 폭으로
            with st.expander("장항 실측과 검증 결과"):
                mp_ = measured_points()
                table(mp_[["point_id", "land_use", "depth_cm", "as_mgkg", "source_id", "lat", "lon"]]
                             .assign(source_id=lambda d: d["source_id"].map(SRC_NAME), as_mgkg=lambda d: d["as_mgkg"].round(1))
                             .rename(columns={"point_id": "지점·구역", "land_use": "토지", "depth_cm": "깊이(cm)",
                                              "as_mgkg": "비소(mg/kg, 구역은 평균)", "source_id": "출처",
                                              "lat": "위도(근사)", "lon": "경도(근사)"}),
                             hide_index=True, use_container_width=True)
                table(pd.DataFrame([
                    {"모형": "수준 + 거리·바람 (숲 미반영)", "전체": pp["CV_JH_RMSE_TREND"], "논문 지점 14점": pp["CV_JH_RMSE_POINTS_TREND"]},
                    {"모형": "+ 숲 비율 (기본 지도)", "전체": pp["CV_JH_RMSE_FOREST"], "논문 지점 14점": pp["CV_JH_RMSE_POINTS_FOREST"]},
                    {"모형": "+ 숲 비율 + 잔차 크리깅 (지도에 안 씀)", "전체": pp["CV_JH_RMSE_FOREST_RK"], "논문 지점 14점": None},
                ]).round(3), hide_index=True, use_container_width=True)
                cap(f"표: 묶음 교차검증 RMSE(log). 논문 지점 하나 또는 양경 2014 구역 하나(16점 통째로)씩 빼고 나머지 "
                    f"{pp['CV_JH_GROUPS']:.0f}-1개 묶음으로 맞춘 뒤 뺀 것을 예측했다. RMSE 0.57이면 대략 1.8배 안팎의 오차. "
                    "숲을 넣으면 오차가 줄고, 실측 잔차를 크리깅으로 번지게 하면 오히려 커져 지도에는 넣지 않았다. "
                    "양경 2014 시료는 구역 안 개별 위치를 몰라 구역 중심에 두었다(값은 Fig.3 막대에서 읽음). "
                    "위치는 논문 지점도를 기준점 4~5개(굴뚝·언덕 정상·해안선·도로 교차)로 맞춰 읽은 근사값(수십 m~100 m 오차).")
            with st.expander("배출원 모형 비교: 굴뚝 하나 vs 공장 시설별 배출원"):
                cmp_ = src_mod.load_compare()
                show = cmp_.assign(bg_mode=lambda d: d["bg_mode"].map({"fit": "맞춤", "fixed_5": "5 고정(민감도)",
                                                                      "fixed_10": "10 고정(민감도)"}).fillna("—"))
                table(show.rename(columns={"label": "모형", "bg_mode": "배경", "cv_rmse_log": "교차검증 RMSE(log)",
                                                  "bg_mgkg": "배경(mg/kg)", "area_gt25_ha": "기준 초과 면적(ha)",
                                                  "q_by_group": "배출원별 세기(맞춤값)", "ground_L_m": "시설 거리 척도(m)",
                                                  "ground_b": "시설 감소 지수"})[
                                 ["모형", "배경", "교차검증 RMSE(log)", "기준 초과 면적(ha)", "배경(mg/kg)",
                                  "배출원별 세기(맞춤값)", "시설 거리 척도(m)", "시설 감소 지수"]],
                             hide_index=True, use_container_width=True)
                cap("모든 모형의 교차검증 오차가 0.51~0.55로 비슷하고, 기준 초과 면적도 370~390 ha로 지금 지도(356 ha)와 "
                    "크게 다르지 않다. 공장 가까이 몰리는 좁은 모양(거리 척도 50~200 m)은 오차가 커서 고르지 않았고, 시설에도 "
                    "넓게 퍼지는 모양(800 m)이 골라졌다. 굴뚝과 원광 야적장은 둘 다 굴뚝 동쪽 700 m 안에 있어 실측으로는 "
                    "구분되지 않는다(배경 값에 따라 세기가 한쪽으로 몰림). 이유: 실측 110점이 모두 굴뚝 북~북동쪽 0.5~2.7 km에 "
                    "있고 그 범위에서 농도가 거의 줄지 않는다(2 km 넘는 곳도 44~192 mg/kg). 공장 500 m 안쪽과 남·서쪽은 실측이 "
                    "없어 그곳의 지도는 모형이 넘겨짚은 값이다. 배경 5·10 고정은 출처 없는 민감도 값. "
                    "계산: scripts/fit_sources.py, lib/sources.py")
            with st.expander("2012 정화계획 오염분포도(2008~09 정밀조사)로 순서 검증"):
                chk = plan2012_check()
                table(pd.DataFrame(chk["auc"]), hide_index=True, use_container_width=True)
                table(pd.DataFrame(chk["bands"]).rename(columns={
                    "from_m": "굴뚝 거리 (m, 부터)", "to_m": "까지", "colored_cells": "색칠된 칸", "red_share": "그중 대책기준 초과"})
                    .style.format({"그중 대책기준 초과": "{:.0%}"}), hide_index=True, use_container_width=True)
                cap("환경부 2012 정화계획 고시 보도자료의 붙임 지도(필지별 비소 대책기준 초과=빨강, 우려기준 초과=노랑)를 굴뚝 중심 "
                    "동심원으로 위치를 맞춰 10 m 칸으로 옮겼다(scripts/digitize_plan2012.py). 2008~09 정밀조사는 1N 염산 용출법(당시 "
                    "우려 6, 대책 15 mg/kg)이라 왕수법 지도와 값은 비교하지 않고, 빨강 칸이 노랑 칸보다 높게 나오는지(AUC, 0.5 = "
                    "구분 못함)만 본다. 색 없는 칸은 기준 미만인지 미조사인지 몰라 뺐다. 분석 격자 안(굴뚝 약 1.7 km)만 쓴다.")

    # ---- 적용 공정: 공법 4개 (값은 method_params·unit_costs·cost_references에서) ----
    def _rng(pid, unit="", f="{:g}"):
        lo, hi = mp.loc[pid, "low"], mp.loc[pid, "high"]
        lo_t = "" if pd.isna(lo) else f.format(lo)
        return (f"{lo_t}~{f.format(hi)}" if lo_t and lo != hi else f"{f.format(hi)}") + unit
    _ct = costs.set_index("cost_id")
    _alt = cost_refs().set_index("ref_id").loc["JANGHANG_ALT_2017"]
    METHOD_BOX = [
        ("D", "🧪", "토양세척", "흙을 파서 플랜트에서 씻어 비소를 떼어 내고, 깨끗해진 흙은 되메워요",
         [("비소 제거율", _rng("WASH_EFF", "%")), ("처리 속도 (1기)", f"{mp.loc['WASH_RATE', 'low'] * ST_T:.0f}~"
                                               f"{mp.loc['WASH_RATE', 'high'] * ST_T:.0f} t/hr"),
          ("세립분·슬러지", _rng("WASH_FINES", "% → 반출")), ("장항 실적 단가", f"{_ct.loc['WASH_JH', 'low']:,.0f}원/m³")],
         ("기준 직접 달성", "")),
        ("F", "🚛", "반출처리", "흙을 파서 부지 밖 허가시설로 보내요. 부지 안 기준은 바로 맞춰요",
         [("단가 (FRTR)", f"{_ct.loc['DISP', 'low']:,.0f}~{_ct.loc['DISP', 'high']:,.0f} USD/t"),
          ("하루 반출 가능량", "[미확인]"), ("국내 사례", "용산 하루 10대 안팎")],
         ("기준 바로 달성", "")),
        ("B", "🧱", "안정화", "흙을 파지 않고 철 기반 개량제를 섞어, 몸에 흡수되는 비소를 줄여요",
         [("흡수 비소 저감률", _rng("STAB_RED", "%")), ("혼합 속도 (1조)", _rng("STAB_RATE", " t/hr")),
          ("장항 송림숲 사례", f"{_alt['amount_100m_krw']:,.0f}억 · {_alt['soil_m3'] / 1e4:,.1f}만 m³")],
         ("위해성 승인 " + ("켜짐" if risk_ok else "필요"), "" if risk_ok else "warn")),
        ("C", "🌿", "식물정화 (고사리)", "비소를 빨아들이는 고사리를 해마다 심고 거둬 흙에서 비소를 빼내요",
         [("비소 제거량", _rng("PHYTO_RM", " kg/ha·년", "{:.2g}")), ("노지 월동 생존율", f"{mp.loc['PHYTO_WINTER', 'high']:g}% 미만"),
          ("기준까지", "수십 년 이상")],
         ("단독으로는 오래 걸림", "warn")),
    ]
    boxes = "".join(
        f'<div class="pbox"><div class="ph"><div class="em">{em}</div><div><div class="nm">{nm}</div>'
        f'<span class="tag {tone}">{tag}</span></div></div><div class="ds">{ds}</div>'
        f'<ul>{"".join(f"<li><span>{a}</span><b>{b}</b></li>" for a, b in facts)}</ul></div>'
        for key, em, nm, ds, facts, (tag, tone) in METHOD_BOX)
    st.markdown('<div style="height:18px"></div>' + ui.heading("적용 공정", "이 부지에 쓸 수 있는 공법 네 가지. 카드의 값은 "
                "문헌·실적 범위이고, 아래 '최적 공정'이 구역마다 어느 공법을 쓸지 고릅니다.")
                + f'<div class="pgrid">{boxes}</div>', unsafe_allow_html=True)
    cap("제거율·속도: 장항 토양 세척 시험(임진우 외 2014)~Cho 2020, FRTR RACER·원위치 혼합, Boskalis 상용 플랜트. 저감률: "
        "안진성 외 2017 등. 고사리: Kohda 2022·Matzen 2022, 월동은 오송 2007 초록. 단가: 장항 한국환경공단 2017, FRTR 2006. "
        "자세한 출처는 ⑥ 근거 화면.", show="값의 출처")
    st.markdown('<div style="height:22px"></div>' + ui.heading("최적 공정 찾기", "비용·기간·정책 중 하나를 고르면 구역 × 공법 "
                "배정을 모두 계산하고, 상위 공정을 하루 단위로 다시 확인한 뒤 장비 계획까지 최적화해 하나를 추천합니다."),
                unsafe_allow_html=True)
    st.markdown("<style>.block-container{padding-bottom:0}.rows{gap:7px}.row{padding:9px 13px}"
                ".row .ic{width:34px;height:34px;min-width:34px;font-size:17px}.row .tt{font-size:14.5px}"
                ".kpi{padding:10px 14px}.kpi .kv{font-size:1.45rem}.verdict{padding:13px 18px;margin-bottom:9px}"
                ".verdict .vt{font-size:1.25rem}.mc{padding:10px 14px}.stPlotlyChart{margin-top:-4px}</style>",
                unsafe_allow_html=True)
    PPd = ps.load_params()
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
    dkey = (tuple(sorted(OPTS.items())), depth, conc_src, tuple(eff.METHODS), dc.MAX_UNITS)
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
                    f'<div class="t-sub">고르면 {4 ** len(zcols)}가지 방법을 모두 계산해서 가장 좋은 하나를 골라 드려요'
                    f'{info(f"자동 조건(가정): 기준·기한 달성 확률 {dc.MIN_SUCCESS:.0%} 이상, 공법 4개 모두 사용, 세척 플랜트는 한 현장 동시 가동 문헌 사례 최대 {sizing.plant_max(mp)}기(런던 2010)까지, 굴착·반출·되메움·안정화 조 수는 근거 있는 상한이 없어 기한에 맞춰 계산(입력 최댓값 {dc.MAX_UNITS}조), 정책 점수 가중치 같음. 맞추는 배정이 없으면 가장 높은 달성 확률까지 낮춰 고르고 알려 줍니다.")}</div>'
                    f'<div class="rows" style="max-width:720px">{rows_html}</div>',
                    unsafe_allow_html=True)
        st.stop()

    def plan_text(r) -> str:
        used = {r[z] for z in zcols}
        parts = []
        if "D" in used:
            parts.append(f"세척 {int(r['WASH_UNITS'])}기")
        if used & {"D", "F"}:
            parts.append(f"반출 {int(r['DISP_UNITS'])}조")
        if "B" in used:
            parts.append(f"안정화 {int(r['STAB_UNITS'])}조")
        return " · ".join(parts) or "장비 없음"

    with st.spinner("시뮬레이션 중… 1단계 배정 전부 → 2단계 공정 시뮬레이션 → 3단계 장비 계획 (1~3분)"):
        df1 = decision_table(*dkey, M["fastest"], 600, DC_VER)
        ranked, used_min = dc.choose(df1, mode)
        top3 = ranked[ranked["feasible"]].head(3)
        rows = []
        for _, r in top3.iterrows():
            combo_r = {z: r[z] for z in zcols}
            o2 = {**OPTS, **{k: int(r[k]) for k in dc.UNIT_KEYS.values()}}
            sup = dc.support_crews(zones, combo_r, mp, o2, PPd, r["months_p90"])   # 날씨·보정 반영 (lib/sizing.py)
            dy = dyn_summary(tuple(sorted(combo_r.items())), tuple(sorted(o2.items())), conc_src, depth, 150,
                             tuple(sorted(sup.items())))
            if dy is None:
                continue
            rows.append({"배정": r["배정"], "장비(1단계)": plan_text(r) + f" · 굴착 {sup['EXC_UNITS']}조 · 되메움 "
                                                                      f"{sup['BACKFILL_UNITS']}조",
                         "정적 원가(억)": r["cost_p50"] / 1e8, "동적 원가(억)": dy["cost_p50"] / 1e8,
                         "정적 공기 P90": r["months_p90"],
                         "동적 공기 P90": dy["months_p90"] if np.isfinite(dy["months_p90"]) else np.inf,
                         "동적 기한 준수": dy["on_time"], "달성 확률(1단계)": r["success"],
                         "_unit": dy["cost_p50"] / (r["volume_m3"] * max(r["success"], 1e-9)),
                         "_policy": r["policy_score"], **combo_r, **{k: int(r[k]) for k in dc.UNIT_KEYS.values()}, **sup})
        dyn = pd.DataFrame(rows)
        sort = {"cost": (["_unit"], [True]), "time": (["동적 공기 P90", "동적 원가(억)"], [True, True]),
                "policy": (["_policy", "동적 원가(억)"], [False, True])}[mode]
        dyn = dyn.sort_values(by=sort[0], ascending=sort[1]).reset_index(drop=True)
        dyn.insert(0, "2단계 순위", range(1, len(dyn) + 1))
        win = dyn.iloc[0]
        start = {"wash": int(win["WASH_UNITS"]), "shift": int(OPTS.get("WASH_SHIFTS", 1)), "exc": int(win["EXC_UNITS"]),
                 "haul": int(win["DISP_UNITS"]), "backfill": int(win["BACKFILL_UNITS"]), "stab": int(win["STAB_UNITS"])}
        target = max(used_min, 0.5)
        out = opt_run(tuple(sorted({z: win[z] for z in zcols}.items())), "zone_asc", tuple(sorted(PPd.items())),
                      tuple(sorted(OPTS.items())), conc_src, depth, tuple(sorted(start.items())),
                      float(win["동적 원가(억)"]) * 1.1 * 1e8, target, 40, 150, 12)
        front = out["front"].copy()
        plan, met = dc.pick_plan(front, mode, target)

    ICON = {"D": "🧪", "F": "🚛", "B": "🧱", "C": "🌿"}
    SHORTM = {"D": "토양세척", "F": "반출처리", "B": "안정화", "C": "고사리"}
    MTIP = {"D": "흙을 파서 플랜트에서 씻어 비소를 떼어 낸 뒤 되메운다. 씻어도 기준을 넘는 흙은 반출.",
            "F": "흙을 파서 부지 밖 정화시설로 보낸다. 부지 안 기준은 바로 맞춘다.",
            "B": "흙을 파지 않고 개량제를 섞어 몸에 흡수되는 비소를 줄인다. 총농도는 그대로라 위해성평가 승인이 필요.",
            "C": "비소를 빨아들이는 고사리를 해마다 심고 거둔다. 기준까지 수십~수천 년이라 단독으로는 못 쓴다."}
    on_time_ok = plan["on_time"] >= target
    p80 = plan["months_p80"]
    p80_txt = f"{p80:,.0f}개월" if np.isfinite(p80) else "상한 초과"
    off = ranked.set_index("배정").loc[win["배정"]]
    warn_txt = []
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

    left, right = st.columns([1.15, 1], gap="large")
    with left:
        if on_time_ok:
            sub = f'<div class="t-sub ok">기한 {deadline}개월 안에 끝날 확률은 {plan["on_time"]:.0%}예요</div>'
        else:
            sub = (f'<div class="t-sub warn"{tip(" ".join(warn_txt))}>기한 {deadline}개월을 넘길 수 있어요 · '
                   f'기한 안에 끝날 확률 {plan["on_time"]:.0%}</div>')
        st.markdown(f'<div class="t-eyebrow blue">{COPY[mode][1]}{info(M["goal"] + ". 장비 계획은 " + M["stage3"] + ".")}</div>'
                    f'<div class="t-title"><b>{p80_txt}</b>, <b>{plan["cost_p50"] / 1e8:,.0f}억 원</b>이면<br>끝낼 수 있어요</div>{sub}',
                    unsafe_allow_html=True)
        vol_by = {z.zone_id: z.volume_m3 for z in ACTIVE}
        zrows = "".join(
            f'<div class="row"{tip(ZMAP[z].name + " · " + MTIP[win[z]])}><div class="ic" style="background:{ZCOLOR[z]}2e">{ICON[win[z]]}</div>'
            f'<div class="tx"><div class="tt">{ZMAP[z].name.split(" · ")[0]}은 {SHORTM[win[z]]}</div>'
            f'<div class="ds">{ZMAP[z].name.split(" · ")[1].replace("기준 ", "기준의 ")} · {vol_by[z] / 1e4:,.1f}만 m³</div></div></div>'
            for z in zcols)
        eq = [f"세척 플랜트 {int(plan['wash'])}대({int(plan['shift'])}교대)", f"굴착 {int(plan['exc'])}조",
              f"반출 {int(plan['haul'])}조", f"되메움 {int(plan['backfill'])}조"]
        if any(win[z] == "B" for z in zcols):
            eq.append(f"안정화 {int(plan['stab'])}조")
        st.markdown(f'<div class="rows">{zrows}</div>'
                    f'<div class="t-hint"{tip("3단계 장비 계획 최적화(병목 따라가기 + 파레토)가 고른 장비 수")}>장비 · {" · ".join(eq)}</div>',
                    unsafe_allow_html=True)
    with right:
        def kv(label, value, why, tone=""):
            return (f'<div class="row kv"{tip(why)}><div class="tx"><div class="tt">{label}</div></div>'
                    f'<div class="vl {tone}">{value}</div></div>')
        st.markdown('<div class="sec-h">한눈에 보기</div><div class="kvbox">' + "".join([
            kv("끝나는 시점", f"{p80:,.0f}개월" if np.isfinite(p80) else "—",
               f"10번 중 8번은 이 안에 끝나요 (하루 단위 공정 시뮬레이션 150회). 기한 {deadline}개월, 기한 안 준공 {plan['on_time']:.0%}.",
               "ok" if on_time_ok else "warn"),
            kv("드는 돈", f"{plan['cost_p50'] / 1e8:,.0f}억 원",
               f"중앙값. 처리 원가 {plan['direct_p50'] / 1e8:,.0f}억 + 계획 간 차액(기한 대비 공기 차이 간접비·장비 유휴비, "
               f"집행기준 제73조) {plan['extra_p50'] / 1e8:,.0f}억 + 지체상금 {plan['penalty_p50'] / 1e8:,.0f}억. 처리 원가의 단가는 "
               "관리비·이윤이 든 총사업비 단가라 일반관리비를 다시 더하지 않고, 차액에만 일반관리비(제76조)를 붙여요. 단가는 사이드바 기준."),
            kv("기준을 맞출 확률", f"{win['달성 확률(1단계)']:.0%}",
               "효율·단가·처리 속도를 문헌 범위에서 600회 뽑았을 때 우려기준 25 mg/kg과 기한을 모두 맞춘 비율 (1단계)",
               "ok" if win["달성 확률(1단계)"] >= dc.MIN_SUCCESS else "warn"),
            kv("흙 1 m³당 드는 돈", f"{win['_unit'] / 1e4:,.0f}만 원",
               "2단계 원가 ÷ (물량 × 달성 확률): 기준을 맞출 것으로 기대되는 흙 1 m³당 원가"),
            kv("밖으로 내보내는 흙", f"{off['offsite_share']:.0%}",
               "부지 밖으로 나가는 흙의 비율 (반출 구역 + 세척 후에도 기준을 넘어 반출하는 흙)"),
            kv("탄소 배출", f"{plan['co2_p50'] / 1e4:,.1f}만 톤",
               "전력(세척 플랜트) + 경유(굴착·운반·되메움) 탄소 중앙값. 배출계수는 근거 화면"),
        ]) + "</div>", unsafe_allow_html=True)
    t1, t2, t3, t4, t5, t6 = st.tabs(["다른 방법과 비교", "실제 사업과 비교", "64가지 방법", "하루 단위로 다시 보기",
                                      "장비 계획", "어떻게 계산했나요"])
    BOX = 210
    with t1:
        cards_html = []
        for k in MODE_KEYS:
            rk, mn = dc.choose(decision_table(*dkey, dc.MODES[k]["fastest"], 600, DC_VER), k)
            t = rk.iloc[0]
            cards_html.append(
                f'<div class="mc{" on" if k == mode else ""}"{tip(dc.MODES[k]["goal"] + " · " + " / ".join(ZMAP[z].name.split(" · ")[0] + " " + SHORTM[t[z]] for z in zcols))}>'
                f'<div class="mt">{dc.MODES[k]["label"]} <span style="font-size:1.2rem">{" ".join(ICON[t[z]] for z in zcols)}</span></div>'
                f'<div class="mrow"><span>드는 돈</span><b>{t["cost_p50"] / 1e8:,.0f}억</b></div>'
                f'<div class="mrow"><span>걸리는 기간</span><b>{t["months_p90"]:,.0f}개월</b></div>'
                f'<div class="mrow"><span>기준 달성 · 내보내는 흙</span><b>{t["success"]:.0%} · {t["offsite_share"]:.0%}</b></div>'
                f'</div>')
        st.markdown(f'<div class="mgrid">{"".join(cards_html)}</div>', unsafe_allow_html=True)
    with t2:
        cmp_ = act_mod.compare(mp, {**D, "standard": STD_AS, "HOURS_PER_DAY": OPTS["HOURS_PER_DAY"]}, zones)
        adv = vreg.latest("adversarial")
        cmp_["검증"] = cmp_["실적 출처"].map(lambda ids: " · ".join(sorted({(adv.get(i.strip()) or {}).get("verdict", "미검증")
                                                                        for i in ids.split("·")})))
        table(cmp_.drop(columns=["실적 출처"]), hide_index=True, use_container_width=True, height=200)
        cap("실적은 기사·논문 값(모두 NEEDS_PRIMARY: 2차 출처만 확인). 매입구역 완료 시점은 출처마다 2019~2020으로 다름.")
    with t3:
        fig = go.Figure()
        for feas, color, name in ((False, "#d1d5db", "조건 탈락"), (True, "#3b82f6", "조건 만족")):
            sub = ranked[ranked["feasible"] == feas]
            fig.add_trace(go.Scatter(x=sub["cost_p50"] / 1e8, y=sub["months_p90"].clip(upper=deadline * 20), mode="markers",
                                     name=name, marker=dict(color=color, size=6 + 12 * sub["success"], opacity=.9),
                                     text=sub["배정"], hovertemplate="%{text}<br>원가 %{x:,.0f}억 · 공기 P90 %{y:,.0f}개월"
                                                                     "<extra></extra>"))
        r1 = ranked.iloc[0]
        fig.add_trace(go.Scatter(x=[r1["cost_p50"] / 1e8], y=[min(r1["months_p90"], deadline * 20)], mode="markers",
                                 name="1단계 1위", marker=dict(symbol="star", size=20, color="#F59F00")))
        fig.add_shape(type="line", xref="paper", x0=0, x1=1, y0=deadline, y1=deadline, line=dict(color="#fb7185", dash="dash"))
        ylo = max(float(ranked["months_p90"].min()) * 0.7, 0.5)
        fig.update_layout(height=BOX, yaxis=dict(type="log", range=[np.log10(ylo), np.log10(deadline * 20 * 1.4)],
                                                 title="공기 P90 (개월)"),
                          xaxis_title="원가 중앙값 (억 원)", margin=dict(l=10, r=10, t=10, b=10),
                          legend=dict(orientation="h", y=1.12, x=0))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    with t4:
        fmt = {"정적 원가(억)": "{:,.0f}", "동적 원가(억)": "{:,.0f}", "정적 공기 P90": "{:,.1f}", "동적 공기 P90": "{:,.1f}",
               "동적 기한 준수": "{:.0%}", "달성 확률(1단계)": "{:.0%}"}
        table(dyn[["2단계 순위", "배정", "장비(1단계)", *fmt]].style.format(fmt), hide_index=True,
                     use_container_width=True, height=BOX - 40)
    with t5:
        table(front.assign(**{"총비용(억)": (front["cost_p50"] / 1e8).round(0),
                                     "준공 P80(개월)": front["months_p80"].round(1),
                                     "기한 안 준공": front["on_time"].map("{:.0%}".format),
                                     "탄소(t)": front["co2_p50"].round(0)})[
            ["wash", "shift", "exc", "haul", "backfill", "stab", "총비용(억)", "준공 P80(개월)", "기한 안 준공", "탄소(t)"]]
            .rename(columns=opt_mod.LABEL), hide_index=True, use_container_width=True, height=BOX - 40)
    with t6:
        a_, b_ = st.columns([1.6, 1])
        with a_:
            st.graphviz_chart("""
digraph G { rankdir=LR; bgcolor="transparent"; nodesep=0.2; ranksep=0.3;
 node [shape=box, style="rounded,filled", fontname="Pretendard", fontsize=10, color="#d9d2e6", fillcolor="#ffffff", fontcolor="#3d3a4b"];
 edge [color="#a99fc0", arrowsize=0.6];
 D [label="🧪 세척"]; F [label="🚛 반출"]; B [label="🧱 안정화"]; C [label="🌿 고사리"];
 mode [label="모드\\n비용·기간·정책", fillcolor="#f1ecf7"];
 st1 [label="1단계\\n배정 전부", fillcolor="#e5f6f0"]; st2 [label="2단계\\n공정 시뮬레이션", fillcolor="#e5f6f0"];
 st3 [label="3단계\\n장비 계획", fillcolor="#e5f6f0"]; rec [label="추천", fillcolor="#a8e0d1"];
 D -> st1; F -> st1; B -> st1; C -> st1; mode -> st1; st1 -> st2 -> st3 -> rec; }""", use_container_width=True)
        with b_:
            rng = np.random.default_rng(7)
            r_ph = eff.draws(mp.loc["PHYTO_RM", "low"], mp.loc["PHYTO_RM", "high"], 600, rng)
            lag = []
            for z in ACTIVE:
                sub = z.conc_mgkg[:: max(1, len(z.conc_mgkg) // 1500)]
                yrs = eff.phyto_years(sub, STD_AS, r_ph, D["SOIL_BD"], depth).max(axis=1)
                lag.append({"구역": z.name.split(" · ")[0], "🌿 고사리만으로 기준까지 (년, 중앙값)": round(float(np.median(yrs)))})
            table(pd.DataFrame(lag), hide_index=True, use_container_width=True)


# ---------------- ② 공법별 기준 달성 ----------------
elif page == "② 공법별 기준 달성":
    st.markdown(ui.heading("공법마다 기준을 맞출 확률은?",
                            "공법 효율을 문헌의 최소~최대 범위에서 뽑아 구역 칸마다 계산했습니다. 효율 범위 안 어디든 같은 "
                            "가능성으로 본 균등분포는 가정입니다."), unsafe_allow_html=True)
    rng = np.random.default_rng(7)
    e = eff.draws(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], n_mc, rng)
    r = eff.draws(mp.loc["PHYTO_RM", "low"], mp.loc["PHYTO_RM", "high"], n_mc, rng)
    w_f = eff.draws(mp.loc["WASH_FINES", "low"], mp.loc["WASH_FINES", "high"], n_mc, rng) / 100   # 세립분·슬러지 비율
    w_mid = float(mp.loc["WASH_FINES", ["low", "high"]].mean()) / 100
    yrs_by_zone = {}
    rows = []
    for z in ACTIVE:
        fail = eff.wash_reject_fraction(z.conc_mgkg, STD_AS, e, w_f)
        sub = z.conc_mgkg[:: max(1, len(z.conc_mgkg) // 1500)]
        yrs = eff.phyto_years(sub, STD_AS, r, D["SOIL_BD"], depth).max(axis=1)
        yrs_by_zone[z.zone_id] = yrs
        rows.append({"구역": z.name,
                     "D 세척 뒤 되메움 가능 비율 (중앙값)": f"{1 - np.median(fail):.0%}",
                     "D 반출로 넘기는 비율 (세립분 포함, 10~90%)": f"{np.quantile(fail, .1):.0%} ~ {np.quantile(fail, .9):.0%}",
                     "F 반출처리": "100% (부지 밖으로 이동)",
                     "C 고사리로 기준까지 (년, 중앙값)": f"{np.median(yrs):,.0f}",
                     f"C 기한 {deadline}개월 안 달성 확률": f"{(yrs * 12 <= deadline).mean():.0%}",
                     "B 안정화 (총농도)": "0% · 총농도 불변" + (" (위해성 기반 승인 시 달성)" if risk_ok else "")})
    table(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    need_rows = []
    for z in ACTIVE:
        row = {"구역": z.name}
        for m, col in (("D", "D 세척"), ("F", "F 반출처리"), ("B", "B 안정화")):
            rz = combo_rec({z.zone_id: m}, OPTS)
            row[col] = sizing.text(rz) + rec_note(rz)
        need_rows.append(row)
    st.markdown(f"**기한 {deadline}개월에 필요한 장비 (구역 하나 · 공법 하나)**")
    table(pd.DataFrame(need_rows), hide_index=True, use_container_width=True)
    cap(f"물량 ÷ (1기·조 하루 처리량 × 기한 안 평균 작업 가능일) × 보정 {P_DEF['SIZING_MARGIN']:g}배를 올림한 값(lib/sizing.py). "
        "처리 속도는 범위의 중앙값, 작업 가능일은 ⑦ 화면과 같은 달력·장항 30년 일강수. 하루 반출량은 반출 장비 능력까지만 본다"
        f"(하루 반출 상한 {P_DEF['HAUL_DAY_CAP_SENS_T']:,.0f} t는 출처가 없어 뺐고, 사이드바 추천 설명에 민감도로만 보인다). "
        "세척 구역의 반출 물량 = 세립분·슬러지(투입의 "
        f"{mp.loc['WASH_FINES', 'low']:g}~{mp.loc['WASH_FINES', 'high']:g}% 중앙값) + 조립분 중 세척 뒤 기준 초과분. "
        "여러 구역을 함께 하는 조합의 장비는 ③ 화면과 사이드바 추천값을 본다. 식물정화(C)는 장비가 아니라 고사리 제거량이 공기를 "
        "정한다(위 표의 햇수).")

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        grid = np.linspace(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], 60)
        for z in ACTIVE:
            color = ZCOLOR[z.zone_id]
            fig.add_trace(go.Scatter(x=grid, y=1 - eff.wash_reject_fraction(z.conc_mgkg, STD_AS, grid, w_mid),
                                     name=z.name, mode="lines", line=dict(color=color, width=3)))
        fig.add_vrect(x0=58, x1=62, fillcolor="rgba(45,212,191,.15)", line_width=0,
                      annotation_text="장항 현장 플랜트 약 60%", annotation_position="top left")
        # 축 제목을 쓰면 좁은 칸에서 눈금·범례와 겹쳐 글자가 깨진다. 제목 한 줄에 뜻을 담는다
        fig.update_layout(height=190, margin=dict(l=46, r=12, t=40, b=46),
                          title=dict(text="조립분 비소 제거율(%)별 투입 흙 중 되메움 가능 비율", font=dict(size=14)),
                          xaxis_title=None, yaxis_title=None,
                          legend=dict(orientation="h", yanchor="top", y=-0.14, x=0, font=dict(size=11)),
                          yaxis=dict(tickformat=".0%", range=[0, 1.02]))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap("입도 분리 물질수지: 세립분·슬러지는 반출(투입의 "
            f"{mp.loc['WASH_FINES', 'low']:g}~{mp.loc['WASH_FINES', 'high']:g}%, Boskalis 상용 플랜트 매립 비율 · 그림은 중앙값 "
            f"{w_mid:.0%}), 남은 조립분은 산 세척 뒤 칸 농도 × (1 − 제거율)이 기준 이하면 되메움(조립분 농도 = 칸 농도, 가정). "
            "제거율 하한 12.3%: 임진우 외(2014) 장항 밭 토양 인산암모늄 1회 · 상한 70.5%: Cho et al.(2020) 장항 표토 혼합산 실험실 · "
            "현장 약 60%: Kim et al.(2012) 장항 현장 플랜트 실트질토 조립분 인산 세척. 구역별 입도분포는 [미확인].")
    with c2:
        fig = go.Figure()
        for z in ACTIVE:
            color = ZCOLOR[z.zone_id]
            fig.add_trace(go.Box(x=yrs_by_zone[z.zone_id], name=z.name.split(" · ")[0], marker_color=color,
                                 boxpoints=False))
        fig.add_vline(x=deadline / 12, line=dict(color="#6b7280", dash="dash"),
                      annotation_text=f"기한 {deadline / 12:.1f}년")
        fig.update_layout(height=190, margin=dict(l=46, r=12, t=40, b=36),
                          title=dict(text="고사리 식물정화로 기준에 닿는 햇수 (년 · 로그 눈금)", font=dict(size=14)),
                          xaxis_title=None, xaxis_type="log", showlegend=False,
                          xaxis=dict(tickvals=[1, 3, 10, 30, 100, 300, 1000, 3000]))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap("제거량 0.35~5 kg/ha·년: Kohda et al.(2022, 일본 8년 현장) ~ Matzen et al.(2022, 미국 4년 현장), 초록만 "
                   "확인. 해마다 같은 양을 빼낸다고 가정. 한국 노지 월동 생존율 10% 미만(오훈근 외 2007)이라 해마다 다시 "
                   "심어야 하며 그 비용은 빠져 있음.")
    note("안정화(B)는 총농도를 줄이지 않아요 · 위해성평가 승인이 있어야 기준 달성",
         "안정화(B)는 생물학적접근성 비소를 29~86% 낮추지만(장항 토양 실험, 철 기반) 총농도는 "
         "그대로입니다. 정화기준은 우려기준이며(토양환경보전법 시행령 제10조), 위해성평가 결과를 정화 수준에 반영하려면 "
         "사전검증과 사후관리가 필요합니다(법 제15조의5, 위해성평가 지침). 장항 송림숲은 이 절차를 거쳐 12만 8,263 m³에 "
         "안정화·복토·식생을 적용했습니다(한국환경공단 2017). 석탄재+탄산칼슘 같은 알칼리 개량제는 장항 토양에서 "
         "오히려 +138~+375% 늘린 사례가 있습니다(안진성 외 2017).", tone="info")

# ---------------- ③ 조합 비교 ----------------
elif page == "③ 조합 비교":
    st.markdown(ui.heading("구역별 공법 조합 전체 비교",
                            f"세 구역에 공법 네 개(D·F·C·B)를 배정하는 {4 ** len(zones)}가지 조합을 모두 계산했습니다. "
                            "점 하나가 조합 하나입니다. 왼쪽 위(싸고 확실한)로 갈수록 좋은 조합입니다."),
                unsafe_allow_html=True)
    df = comparison(tuple(sorted({k: v for k, v in OPTS.items() if k not in FLEET_KEYS}.items())),
                    tuple(sorted(P_DEF.items())), depth, 600, conc_src)
    loss_col = [c for c in df.columns if c.startswith("손실")][0]
    rec_cols = ["추천 플랜트", "추천 굴착", "추천 반출", "추천 안정화"]
    fleet_txt = df.apply(lambda r: " · ".join(f"{c.split()[1]} {int(r[c])}" for c in rec_cols if r[c] > 0) or "장비 없음",
                         axis=1)
    fig = go.Figure(go.Scatter(x=df["원가 중앙값(억)"], y=df["기준·기한 달성 확률"], mode="markers",
                               marker=dict(size=11, color=np.minimum(df["공기 중앙값(개월)"], deadline * 3),
                                           colorscale="Viridis", showscale=True, colorbar=dict(title="공기<br>(개월)")),
                               text=df["조합"] + "<br>추천 장비: " + fleet_txt,
                               hovertemplate="%{text}<br>원가 %{x:,.0f}억<br>달성 %{y:.0%}<extra></extra>"))
    # 축 제목은 좁은 칸에서 눈금 글자와 겹치므로 제목 줄에 뜻을 담는다
    fig.update_layout(height=192, margin=dict(l=48, r=12, t=38, b=34),
                      title=dict(text="가로: 원가 중앙값(억 원) · 세로: 기준·기한 달성 확률",
                                 font=dict(size=13)),
                      xaxis_title=None, yaxis_title=None,
                      yaxis=dict(tickformat=".0%", range=[-0.03, 1.05]))
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    best = df.sort_values(["기준·기한 달성 확률", "원가 중앙값(억)"], ascending=[False, True]).head(8)
    show = best[["조합"] + rec_cols + ["원가 P10(억)", "원가 중앙값(억)", "원가 P90(억)", "공기 차이 간접비(억)",
                                      "공기 중앙값(개월)", "기한 준수 확률", "기준·기한 달성 확률", loss_col]].copy()
    show["추천 장비로 기한"] = [("가능" if ok else f"불가 · 약 {mo:,.0f}개월" if np.isfinite(mo) else "불가")
                         for ok, mo in zip(best["추천 장비로 기한 가능"], best["추천 장비로 정적 공기(개월)"])]
    st.markdown('<div class="sec-h">상위 조합</div>',
                unsafe_allow_html=True)
    table(show.style.format({**{c: "{:,.0f}" for c in show.columns if "(억)" in c},
                                    **{c: (lambda v: "–" if v == 0 else f"{int(v)}") for c in rec_cols},
                                    "공기 중앙값(개월)": "{:,.1f}", "기한 준수 확률": "{:.0%}",
                                    "기준·기한 달성 확률": "{:.0%}"}),
                 hide_index=True, use_container_width=True, height=176)
    cap("D 세척 · F 반출처리 · C 고사리 식물정화 · B 안정화. 장비 수는 사이드바 값이 아니라 조합마다 그 조합이 기한 "
        f"{deadline}개월 안에 끝나는 가장 작은 추천 장비 수(lib/sizing.py, 정적 계산 × 보정 {P_DEF['SIZING_MARGIN']:g}배, "
        "– = 그 공법이 없음)이다. 원가 = 물량 × 단가 + 기한 대비 공기 차이 간접비. 기본 단가(장항 정화단가·대안공법 사업비 ÷ 물량, "
        "FRTR RACER)는 반입·반출, 현장 관리, 업체 관리비·이윤이 든 총사업비 단가라(장항 235,660원/m³ × 128,263 m³ = 기존 공법 사업비 "
        "302억 원) 반입비·현장 관리비·일반관리비를 다시 더하지 않는다. 공기 차이 간접비 = (정적 공기 − 기한 "
        f"{deadline}개월) × 간접노무 인원 × 월 임금 × (1 + 일반관리비율)이며(정부 입찰·계약 집행기준 제73조①·제76조, 인원·임금은 "
        "가정, 기한을 단가의 기준 공기로 본 것도 가정), 기한보다 빠르면 음수다. 지체상금·장비 유휴비는 빠져 있다(⑦ 화면). "
        f"'추천 장비로 기한'은 세척 플랜트 문헌 사례 최대 {sizing.plant_max(mp)}기·나머지 장비 입력 상한까지 넣은 보정 공기로 본 판정이다. 계산 속도를 위해 600회 반복이며, ④ 화면은 사이드바에서 "
        "고른 횟수와 장비 수로 다시 계산한다.")
    st.session_state["best_combo"] = {z: best.iloc[0][z] for z in ZMAP if z in best.columns}

    if st.toggle("상위 5개 조합을 하루 단위로 다시 계산", value=False, key="dyn_top5",
                 help="⑦ 공정 시뮬레이션으로 다시 계산합니다 (처음 한 번 10초 안팎)"):
        rows = []
        for _, r in best.head(5).iterrows():
            combo_r = {z: r[z] for z in ZMAP if z in best.columns}
            oo_r, pp_r = sizing.apply(combo_rec(combo_r, OPTS), OPTS, P_DEF)       # 그 조합의 추천 장비 수
            dy = dyn_summary(tuple(sorted(combo_r.items())), tuple(sorted(oo_r.items())), conc_src, depth, 150,
                             (("BACKFILL_UNITS", pp_r["BACKFILL_UNITS"]), ("EXC_UNITS", pp_r["EXC_UNITS"])))
            if dy is None:
                continue
            rows.append({"조합": r["조합"], "정적 공기 중앙값(개월)": r["공기 중앙값(개월)"],
                         "동적 공기 중앙값(개월)": dy["months_p50"], "동적 공기 P90(개월)": dy["months_p90"],
                         "정적 기한 준수": r["기한 준수 확률"], "동적 기한 준수": dy["on_time"],
                         "정적 원가 중앙값(억)": r["원가 중앙값(억)"], "동적 원가 중앙값(억)": dy["cost_fleet_p50"] / 1e8,
                         "상한 안 미완료": dy["unfinished"]})
        dyn_df = pd.DataFrame(rows)
        order = (dyn_df.assign(_m=dyn_df["동적 공기 중앙값(개월)"].fillna(1e9))
                 .sort_values(["동적 기한 준수", "_m", "동적 원가 중앙값(억)"], ascending=[False, True, True]).index)
        dyn_df.loc[order, "동적 순위"] = range(1, len(order) + 1)
        dyn_df["동적 순위"] = dyn_df["동적 순위"].astype(int)
        fmt = {c: "{:,.0f}" for c in dyn_df.columns if "(억)" in c}
        fmt.update({c: "{:,.1f}" for c in dyn_df.columns if "(개월)" in c})
        fmt.update({c: "{:.0%}" for c in ("정적 기한 준수", "동적 기한 준수", "상한 안 미완료")})
        table(dyn_df.style.format(fmt, na_rep="상한 초과"), hide_index=True, use_container_width=True, height=180)
        cap("동적 = ⑦ 공정 시뮬레이션(장항 30년 일강수, 공휴일, 야적장·반출 대기장 용량, 굴착 장비 공유, 안정화 검증·재처리, "
            "식물정화 해마다 재식재, 되메움 대기열)을 공정 계수 기본값(⑥ 화면 '공정 시뮬레이션 계수')으로 150회 돌린 값. "
            "정적 = 위 표와 같은 물량 ÷ 속도 계산. 두 계산 모두 그 조합의 추천 장비 수(굴착·되메움 조 포함)를 쓴다. 동적 원가 = "
            "처리 원가 + 기한 대비 공기 차이 간접비(제73조①) + 장비 유휴비(제73조⑤, 날씨가 아니라 공정 때문에 논 날), 둘에 일반관리비"
            "(제76조). 동적 순위는 기한 준수 확률 → 공기 → 원가 순. 공정 계수 대부분이 가정이라 순위가 바뀌는지를 보는 용도다.")

# ---------------- ④ 원가·공기·입찰가 ----------------
elif page == "④ 원가·공기·입찰가":
    st.markdown('<div class="sec-h">구역별 공법</div>', unsafe_allow_html=True)
    default = st.session_state.get("best_combo") or {z.zone_id: "D" for z in ACTIVE}
    cols = st.columns(len(ACTIVE) + 1)
    combo = {}
    opts_m = list(eff.METHODS)
    for col, z in zip(cols, ACTIVE):
        combo[z.zone_id] = col.selectbox(z.name.split(" · ")[0], opts_m, index=opts_m.index(default.get(z.zone_id, "D")),
                                         format_func=lambda m: METHOD_NAMES[m], key=f"m_{z.zone_id}")
    sim = run(combo, n_mc)
    s = est.summarize(sim, OPTS, loss_target)
    mode = cols[-1].radio("계산 방법", ["static", "dynamic"], horizontal=True, key="cost_mode",
                          label_visibility="collapsed",
                    format_func={"static": "정적", "dynamic": "동적"}.get,
                    help=f"정적 = 물량 ÷ 속도({n_mc:,}회). 동적 = ⑦ 공정 시뮬레이션 300회: 날씨·공휴일·용량·장비 공유·"
                         "검증·재처리를 넣어 하루씩 계산한 준공 시점과 원가로 지체상금과 손실 확률을 계산한다. "
                         "공정 계수는 ⑥ 화면의 기본값")
    dy = None
    if mode == "dynamic":
        dy = dyn_summary(tuple(sorted(combo.items())), tuple(sorted(OPTS.items())), conc_src, depth, 300)
        if dy is None:
            note("동적 계산할 블록이 없어 정적 계산을 씁니다")
            mode = "static"
    if mode == "dynamic":
        use_cost, use_late = dy["cost"], dy["late_months"]
        bid_ref = bidm.bid_for_loss(loss_target, use_cost, use_late, OPTS["DELAY_RATE_PER_DAY"], OPTS["DELAY_CAP"])
        mo_ok, p90_ok = np.isfinite(dy["months_p50"]), np.isfinite(dy["months_p90"])
        st.markdown(ui.cards([
            ("원가 중앙값 (10~90%, 동적)", f"{dy['cost_p50'] / 1e8:,.0f}", "억",
             f"{dy['cost_p10'] / 1e8:,.0f} ~ {dy['cost_p90'] / 1e8:,.0f}억 · 정적 {s['원가 중앙값(억)']:,.0f}억"),
            ("준공 중앙값 (동적)", f"{dy['months_p50']:,.1f}" if mo_ok else "상한 초과", "개월" if mo_ok else "",
             (f"90% 상한 {dy['months_p90']:,.1f}개월" if p90_ok else "90% 상한: 상한 초과")
             + f" · 정적 {s['공기 중앙값(개월)']:,.1f}개월"),
            ("기한 준수 확률 (동적)", f"{dy['on_time']:.0%}", "",
             f"정적 {s['기한 준수 확률']:.0%} · 기준·기한 달성(정적) {s['기준·기한 달성 확률']:.0%}"),
            (f"손실 확률 {loss_target:.0%}가 되는 입찰가", f"{bid_ref / 1e8:,.0f}", "억",
             f"동적 공기·원가 · 정적이면 {s[f'손실 {loss_target:.0%} 입찰가(억)']:,.0f}억"),
        ]), unsafe_allow_html=True)
        if dy["unfinished"] > 0:
            note(f"{pct_txt(dy['unfinished'])}의 회차가 상한 안에 못 끝남",
                 f"{pct_txt(dy['unfinished'])}의 회차가 시뮬레이션 상한 안에 끝나지 않아 지체상금을 상한(계약금액의 30%)까지 "
                 "매겼습니다.")
    else:
        use_cost, use_late = sim["cost"], sim["late"]
        bid_ref = s[f"손실 {loss_target:.0%} 입찰가(억)"] * 1e8
        st.markdown(ui.cards([
            ("원가 중앙값 (10~90%)", f"{s['원가 중앙값(억)']:,.0f}", "억", f"{s['원가 P10(억)']:,.0f} ~ {s['원가 P90(억)']:,.0f}억"),
            ("공기 중앙값", f"{s['공기 중앙값(개월)']:,.1f}", "개월", f"90% 상한 {s['공기 P90(개월)']:,.1f}개월 · 기한 {deadline}"),
            ("기준·기한 달성 확률", f"{s['기준·기한 달성 확률']:.0%}", "", f"기한 준수 {s['기한 준수 확률']:.0%}"),
            (f"손실 확률 {loss_target:.0%}가 되는 입찰가", f"{bid_ref / 1e8:,.0f}", "억", "참고선 · 지체상금 포함"),
        ]), unsafe_allow_html=True)

    tA, tB = st.tabs(["원가·공정 분포", "입찰가별 손실 확률"])
    with tA:
        c1, c2 = st.columns([1.25, 1])
        with c1:
            refs = cost_refs()
            fig = go.Figure(go.Histogram(x=use_cost / 1e8, nbinsx=50, marker_color="#3b82f6", opacity=.85,
                                         name="원가 분포"))
            ref_rows = []
            for rr, color in zip(refs.itertuples(), ["#F59F00", "#a78bfa", "#f472b6", "#60a5fa"]):
                unit = rr.unit_krw_per_m3 if pd.notna(rr.unit_krw_per_m3) else \
                    rr.amount_100m_krw * 1e8 / (rr.soil_m3 + (0 if pd.isna(rr.waste_m3) else rr.waste_m3))
                amount = unit * total_v / 1e8          # 사례 단가는 사업비·계약·설계 단가라 관리비를 다시 곱하지 않는다
                fig.add_trace(go.Scatter(x=[amount, amount], y=[0, 1], mode="lines", yaxis="y2", name=rr.label,
                                         line=dict(color=color, dash="dot", width=2),
                                         hovertemplate=f"{rr.label}<br>{unit:,.0f}원/m³ → {amount:,.0f}억<extra></extra>"))
                ref_rows.append({"국내 사례": rr.label, "원/m³": f"{unit:,.0f}", "이번 물량 환산(억)": f"{amount:,.0f}"})
            fig.update_layout(height=158, margin=dict(l=46, r=12, t=38, b=34),
                              title=dict(text="원가 분포(가로 억 원 · 세로 반복 횟수)와 국내 사례 단가 환산액",
                                         font=dict(size=14)),
                              xaxis_title=None, yaxis_title=None, showlegend=False,
                              yaxis2=dict(overlaying="y", range=[0, 1], visible=False))
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
            with st.expander("국내 사례 단가로 환산한 금액"):
                table(pd.DataFrame(ref_rows), hide_index=True, use_container_width=True)
            cap("점선 = 국내 사례의 원/m³ × 이번 물량 (사례 단가는 사업비·계약·설계 단가라 일반관리비를 다시 곱하지 않음). "
                "용산은 폐기물 포함 수주액 ÷ (오염토+폐기물), 장항은 "
                       "2012 계획 추정(약 2,000억 ÷ 94.3만 m³), 나머지는 국내 유류 부지 설계 단가(이재영 외 2016). 오염물질·연도가 "
                       "달라 참고용.")
        with c2:
            gm = {METHOD_NAMES[k]: float(np.median(v)) for k, v in sim["groups"].items() if np.any(v)}
            fig = go.Figure(go.Bar(x=list(gm.values()), y=list(gm.keys()), orientation="h", marker_color="#a78bfa",
                                   text=[f"{v:,.1f}개월" for v in gm.values()], textposition="inside",
                                   insidetextanchor="end", textfont=dict(color="#FFFFFF", size=12)))
            fig.add_vline(x=deadline - OPTS["MOBILIZATION_MONTHS"], line=dict(color="#f87171", dash="dash"),
                          annotation_text="기한", annotation_position="bottom right",
                          annotation_font=dict(size=11, color="#f87171"))
            fig.update_layout(height=158, margin=dict(l=12, r=14, t=38, b=34),
                              title=dict(text="공법별 공정 기간 (개월 · 정적 계산 중앙값, 동시 진행)", font=dict(size=14)),
                              xaxis_title=None, xaxis_type="log" if max(gm.values() or [1]) > 200 else "linear")
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
            cap(f"세척 {mp.loc['WASH_RATE', 'low']:g}~{mp.loc['WASH_RATE', 'high']:g} t/hr·기 × {wash_units}기, "
                       f"안정화 {mp.loc['STAB_RATE', 'low']:g}~{mp.loc['STAB_RATE', 'high']:g} t/hr·조 × {stab_units}조 "
                       f"(FRTR), 반출 {D['DISP_RATE_T_HR']:g} t/hr·조 × {disp_units}조(가정), 하루 {D['HOURS_PER_DAY']:g}시간 · "
                       f"월 {D['DAYS_PER_MONTH']:g}일 (하루 8시간은 근로기준법·표준품셈, 월 가동일은 FRTR 운전 가정){' · 세척 플랜트만 2교대 16시간' if wash_2shift else ''}. 참고: 장항 비매입구역 실적은 3개 공구가 20만 6,172 m³를 "
                       "37개월에 정화했습니다(환경부·한국환경공단 보도자료).")

    with tB:
        st.markdown('<div class="q" style="font-size:1.05rem">입찰가를 바꾸면 손실 확률은?</div>', unsafe_allow_html=True)
        lo_b, hi_b = float(np.quantile(use_cost, .02)), float(np.quantile(use_cost, .995)) * 1.35
        bid_in = st.slider("검토할 입찰가 (억 원)", lo_b / 1e8, hi_b / 1e8, float(np.clip(bid_ref, lo_b, hi_b)) / 1e8,
                           (hi_b - lo_b) / 1e8 / 200, format="%.0f")
        p_loss, e_profit = bidm.loss_probability(bid_in * 1e8, use_cost, use_late, OPTS["DELAY_RATE_PER_DAY"],
                                                 OPTS["DELAY_CAP"])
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
                _kv("손실 확률", f"{p_loss:.0%}", "손실 = 입찰가 < 원가 + 지체상금"),
                _kv("기대 이익", f"{e_profit / 1e8:,.0f}억", "반복 계산 평균"),
                _kv("지체상금", "0.05%/일", "상한 계약금액의 30% · 국가계약법")]) + "</div>",
                unsafe_allow_html=True)
        cap(("공기·원가: ⑦ 공정 시뮬레이션 300회(같은 회차의 준공 시점과 원가를 짝지어 계산). " if mode == "dynamic" else
             "공기·원가: 정적 계산(물량 ÷ 속도). ") +
            "지체상금 = 입찰가 × 1천분의 0.5 × 늦은 날수, 상한 100분의 30 (국가계약법 시행규칙 제75조, 시행령 제74조). "
                   "도구는 입찰가를 정하지 않습니다. 경쟁사 가격과 입찰 제도(최저가·적격심사)는 반영하지 않았습니다.")

    # ---------------- ⑤ 공사 중 유출수 (제안서 부가) ----------------
elif page == "⑤ 공사 중 유출수":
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

# ---------------- ⑥ 근거·가정 ----------------
elif page == "⑥ 근거·가정":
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
    t1, t2, t3, t6, t4, t5, t7 = st.tabs(["공법 효율 범위", "단가", "일반 계수·가정", "공정 시뮬레이션 계수", "국내 비용 참고",
                                      "수치 검증 기록", "깊이·원가·감쇠식 근거"])
    with t6:
        table(ps.load_table(), hide_index=True, use_container_width=True, height=124)
        st.markdown("**에너지·탄소·전기요금 계수**")
        table(en_mod.load_table(), hide_index=True, use_container_width=True, height=110)
        table(en_mod.load_tariff(), hide_index=True, use_container_width=True, height=96)
        st.markdown("**장비 시간 비용 계수**")
        table(fleet_mod.load_table(), hide_index=True, use_container_width=True, height=110)
        cap("⑦ 화면의 계수. 일강수는 Open-Meteo 과거 기상 API(ERA5 재분석, CC BY 4.0) 장항 1995~2024년 "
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
                "반출 장비 능력까지만 본다. 그 상한이 있으면 어떻게 되는지는 사이드바 추천 설명과 ⑦ 화면 '병목' 탭 설명에 코드로 계산해 보인다.")
            st.markdown("**세척 불합격토 = 입도 분획 물질수지**")
            cap(f"반출량 = 세립분·슬러지 질량비({mp.loc['WASH_FINES', 'low']:g}~{mp.loc['WASH_FINES', 'high']:g}%, Boskalis 상용 플랜트 "
                "매립 비율) × 투입 + 조립분 중 산 세척 뒤에도 기준을 넘는 칸(조립분 농도 = 칸 농도, 가정). 장항 사질토 조립분 85% 이상"
                "(Kim 2012)과 EPA 비용 예시 슬러지 20%와 맞는 범위다. 장항 실트질토처럼 세립분이 기준을 맞추는 토성은 이 모형에서 보수적이며, "
                "구역별 입도분포는 [미확인]. 세척토는 처리토 적치장에서 검증 결과(세척 뒤 "
                f"{P_DEF['WASH_VERIFY_DAYS']:g}일, 가정)를 기다린 뒤 되메운다(Kwon 외 2016, 적치토 시료채취). 적치장 용량 "
                f"{P_DEF['TREATED_PILE_CAP_M3']:,.0f} m³는 가정이다. 불합격토의 반출 원가(t × 반출 단가)가 장항 세척 단가 안에 이미 "
                "들어 있는지는 [미확인]이라 따로 더한다.")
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

# ---------------- ⑦ 공정 시뮬레이션 ----------------
elif page == "⑦ 공정 시뮬레이션":
    st.markdown("<style>.cards{margin:2px 0 4px}.card{padding:7px 12px}.card .v{font-size:1.15rem}"
                ".card .k{font-size:.72rem;margin-bottom:2px}.card .s{font-size:.68rem;margin-top:2px}"
                ".stTabs [data-baseweb='tab']{padding:6px 0;font-size:12.5px}.cap{-webkit-line-clamp:1}"
                "div[data-testid='stExpander']{margin-bottom:3px}</style>", unsafe_allow_html=True)
    TIP_PROC = ("근거를 찾은 값: 하루 8시간(근로기준법), 비 10 mm 중단(국토부 공사기간 가이드라인 예시), 되메움 290 m3/일·조와 "
                "식재 인력 205인·일/ha(표준품셈), 식재 적기(표준시방서), 안정화 양생 7일(장항 토양 실험), 식생 정착 2년(하자담보기간), "
                "세척 세립분·슬러지 10~20%(Boskalis), 장비 유휴비 식(집행기준 제73조⑤). 아직 출처 없는 가정: 야적장·반출 대기장·처리토 "
                "적치장 용량, 세척토 검증 기간, 세척률 흔들림, 안정화 시험 기간·합격선·재처리 한도, 장비·인원 수, 세척 플랜트 임대료. "
                "하루 반출 상한은 출처가 없어 계산에서 뺐다(병목 탭에 민감도).")
    st.markdown('<div class="sec-h">굴착부터 식생 정착까지 하루 단위로 따라가 본 결과예요 '
                '<span title="굴착 → 야적 → 세척 → 되메움·반출, 제자리 안정화(혼합 → 양생 → 검증 → 재처리), '
                '식물정화는 해 단위. 장항 30년 일강수(ERA5)와 야적장·반출 용량 한계를 넣어 반복 계산합니다." '
                'style="cursor:help">ⓘ</span></div>', unsafe_allow_html=True)
    PP = ps.load_params()
    KIND = {"clean": "정화 완료", "backfill": "되메움·정지 완료", "plant": "식재 완료", "established": "식생 정착",
            "active": "공사 중"}
    prev = st.session_state.get("best_combo") or {}
    with st.expander("공정 계획 바꾸기 (가정값)"), st.form("proc_form"):
        cols = st.columns(len(ACTIVE) + 1)
        combo = {}
        for col, z in zip(cols, ACTIVE):
            m0 = prev.get(z.zone_id, "D")
            m0 = m0 if m0 in ps.SUPPORTED else "D"
            combo[z.zone_id] = col.selectbox(z.name, ps.SUPPORTED, index=ps.SUPPORTED.index(m0),
                                             format_func=METHOD_NAMES.get, key=f"p_{z.zone_id}")
        order = cols[-1].selectbox("굴착 순서", list(ps.ORDERS), format_func=ps.ORDERS.get)
        rec2 = sizing.as_inputs(combo_rec(combo, OPTS))      # 굴착·되메움 조 수의 기본값 (사이드바 추천과 같은 계산)
        a, b, c, d = st.columns(4)
        start_month = a.selectbox("착공 월", list(range(1, 13)), index=int(PP["START_MONTH"]) - 1,
                                  format_func=lambda m: f"{m}월")
        exc_units = b.number_input("굴착 장비 조 수", 1, 30, rec2["exc"],
                                   help=f"1조 {PP['EXC_RATE_T_HR']:g} t/hr (출처 없는 가정값). 세척·반출 공법 흙을 모두 판다. "
                                        "기본값은 이 조합의 추천 장비 수(사이드바 '추천', 정적 계산)")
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
        n_runs = d.select_slider("반복 횟수", [100, 300, 500], value=int(PP["SIM_RUNS"]))
        st.markdown("**안정화(B)**")
        a, b, c, d = st.columns(4)
        cure = a.number_input("양생 기간 (일)", 0, 180, int(PP["STAB_CURE_DAYS"]),
                              help=f"섞은 뒤 시료를 뜰 때까지. 시험 결과까지 {PP['STAB_TEST_DAYS']:g}일이 더 걸린다고 가정")
        target = b.slider("검증 합격선 (저감률 %)", 0, 90, int(PP["STAB_TARGET_RED"]),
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
        veg_m = c.number_input("식생 정착까지 (개월, 식재 후)", 0, 120, int(PP["VEG_ESTABLISH_MONTHS"]),
                               help="이 기간이 지나면 '식생 정착'으로 본다. 피복률은 계산하지 않음")
        a, b = st.columns([1, 3])
        bf_units = a.number_input("되메움·다짐 조 수", 1, 30, rec2["backfill"],
                                  help=f"1조 하루 {PP['BACKFILL_M3_DAY']:g} m³ (표준품셈 3-4-7 대형장비). 정화가 끝난 블록이 끝난 "
                                       "순서대로 줄을 선다. 조 수는 가정. 기본값은 이 조합의 추천 장비 수(정적 계산)")
        cold_on = b.toggle("한파 중단", value=bool(PP["COLD_STOP_ON"]),
                           help=f"일최저기온 {PP['COLD_STOP_C']:g}°C 이하인 날 모든 작업 중단 (공동주택 가이드라인 토목 기준)")
        st.form_submit_button("계산", type="primary")
    pv = {**PP, "START_MONTH": start_month, "EXC_UNITS": exc_units, "STOCKPILE_CAP_M3": stock_cap,
          "QUEUE_CAP_M3": queue_cap, "RAIN_STOP_MM": rain_mm, "WASH_BATCH_SD": batch_sd,
          "COLD_STOP_ON": int(cold_on), "STAB_CURE_DAYS": cure, "STAB_TARGET_RED": target, "STAB_BATCH_SD": stab_sd,
          "STAB_MAX_RETRY": retry, "STAB_FAIL_TO_DISP": int(to_disp), "PHYTO_CREW": crew,
          "BACKFILL_UNITS": bf_units,
          "PHYTO_REPLANT": int(replant), "VEG_ESTABLISH_MONTHS": veg_m}
    res = process_run(tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(OPTS.items())),
                      n_runs, conc_src, depth)
    if res is None:
        note("처리할 구역이 없습니다")
        st.stop()
    st.session_state["proc_args"] = {"combo": combo, "order": order, "pv": pv, "n": n_runs}   # ⑩ 공정 계획이 같은 계획을 읽는다
    units = res["units"]
    mo = res["months"]
    unfinished = float(np.isnan(mo).mean())
    on_time = float((res["late_days"] <= 0).mean())
    static = est.simulate(zones, combo, mp, costs, general, OPTS, n=1000)
    rain_days, work_days = res["counts"]["rain"], res["counts"]["work"]
    st.markdown(ui.cards([
        ("준공 중앙값 (10~90%)", f"{np.nanmedian(mo):,.1f}" if unfinished < 0.5 else "상한 초과", "개월",
         f"{np.nanquantile(mo, .1):,.1f} ~ {np.nanquantile(mo, .9):,.1f}개월 · {start_month}월 착공 · 되메움·정지까지"
         if unfinished < 1 else f"{PP['MAX_YEARS']:g}년 안에 못 끝남"),
        ("기한 안 준공 확률", f"{on_time:.0%}", "", f"기한 {deadline}개월 (사이드바)"),
        ("정적 계산 공기 (비교)", f"{np.median(static['months']):,.1f}", "개월", "물량 ÷ 속도 · 날씨·용량 제한 없음 · ④ 화면"),
        ("비로 굴착·운반·혼합을 멈춘 작업일", f"{np.median(rain_days):,.0f}", "일",
         f"작업일의 {np.median(rain_days / np.maximum(work_days, 1)):.0%} (회차 중앙값)"),
    ]), unsafe_allow_html=True)
    isb = units.method == "B"
    if isb.any():
        a_b = units.area_ha[isb]
        fail_share = res["failed"][:, isb] @ a_b / a_b.sum()
        retried = (res["passes"][:, isb] > 1) @ a_b / a_b.sum()
        st.markdown(ui.cards([
            ("안정화 면적", f"{a_b.sum():,.0f}", "ha", f"블록 {isb.sum():,}개 · 장비 {OPTS['STAB_UNITS']}조 · 하루 "
             f"{np.median(res['caps']['stab_day']):,.0f} t(중앙값)"),
            ("다시 섞은 면적 (중앙값)", f"{np.median(retried):.0%}", "", f"합격선 저감률 {target}% · 문헌 범위 29~86%"),
            ("재처리 한도를 넘긴 회차", f"{(fail_share > 0).mean():.0%}", "",
             f"그런 회차에서 미달 면적 중앙값 {np.median(fail_share[fail_share > 0]) if (fail_share > 0).any() else 0:.0%} · "
             + ("굴착·반출로 전환" if to_disp else "다른 공법 필요, 준공 계산에서 뺌")),
            ("총농도 기준", "미달" if not OPTS["RISK_BASED_OK"] else "위해성 목표", "",
             "안정화는 총농도를 줄이지 않음 · 사이드바 '위해성 기반 목표 승인'" + (" 꺼짐" if not OPTS["RISK_BASED_OK"]
                                                                          else " 켜짐")),
        ]), unsafe_allow_html=True)
        if not OPTS["RISK_BASED_OK"]:
            note("위해성 승인 꺼짐 · 안정화 구역은 총농도 기준 미달",
                 "사이드바 '위해성 기반 목표 승인'이 꺼져 있습니다. 이 화면은 안정화 블록이 검증 시험을 통과하면 '정화 완료'로 "
                 "그리지만, 총농도는 그대로라 토양오염우려기준으로는 미달입니다(③·④ 화면의 기준 달성 확률과 같은 판단).")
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
             f"{PP['PHYTO_MAX_YEARS']:g}년 안에 다 끝나는 회차 {done_p:.0%} · 정적 계산은 구역 최고 농도 기준"),
            ("다시 심은 면적 (누계 중앙값)", f"{np.median(res['replant_ha']):,.0f}", "ha",
             "다시 심는 비용은 단가에 없어 원가에 넣지 않음" if replant else "월동 시설 가정 (다시 심지 않음)"),
        ]), unsafe_allow_html=True)
        note("식물정화는 수십 년 이상 걸리는 블록이 많아요",
             "식물정화는 블록에서 가장 진한 칸이 기준까지 내려가야 끝납니다. 고사리 제거량(0.35~5 kg/ha·년)이 작아 수십 년 "
             "이상 걸리는 블록이 많고, 식재 조가 봄 식재 기간 안에 다 못 심으면 늦게 심은 블록은 그해 덜 자라거나 건너뜁니다. "
             "식물정화 블록이 하나라도 시뮬레이션 상한(15년) 안에 끝나지 않으면 준공 시점은 '상한 초과'로 나옵니다.", tone="info")
    if unfinished > 0:
        note(f"{pct_txt(unfinished)}의 회차가 {PP['MAX_YEARS']:g}년 안에 못 끝남",
             f"{pct_txt(unfinished)}의 회차가 시뮬레이션 상한({PP['MAX_YEARS']:g}년) 안에 끝나지 않았습니다. "
             "장비를 늘리거나 용량 한계를 풀어 보세요" + (" (식물정화 구역이 있으면 대개 그 구역 때문입니다)." if isc.any() else "."))

    t0, t1, t2, t3, t4, t5, t6, t7, t8 = st.tabs(["🎬 3D 타임랩스", "진행 지도", "면적 곡선", "준공 시점 분포", "병목",
                                                  "기성(사업비)·지체상금", "정적 대 동적", "에너지·탄소", "장비 계획 최적화"])
    ar = res["areas"]
    max_m = int(ar["month"].iloc[-1])
    with t0:
        d3 = tl3d.build_data(res, float(pv["VEG_ESTABLISH_MONTHS"]), int(pv["PHYTO_HARVEST"]), int(pv["PHYTO_PLANT_START"]),
                             float(pv["BLOCK_M"]))
        components.html(tl3d.html(d3, texture, bm_credit, 450), height=460)
        cap("▶ 재생 · 끌어서 돌리기 · 휠로 확대. 블록 날짜는 공정 시뮬레이션 중앙값이고, 나무 모양·크기는 그림 표현이에요.")
    with t1:
        c1, c2 = st.columns([1.2, 2])
        kind = c1.radio("보기", list(KIND), format_func=KIND.get, horizontal=True, key="proc_kind")
        month = c2.slider("착공 후 개월", 0, max_m, min(int(np.nanmedian(mo) // 2) if unfinished < 1 else 12, max_m),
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
                ("식생 정착", f"{row['established_p50']:,.0f}", "ha",
                 f"식재 후 {veg_m}개월 · 10~90%: {row['established_p10']:,.0f} ~ {row['established_p90']:,.0f}"),
            ] + ([("식물정화 중", f"{row['phyto_p50']:,.0f}", "ha",
                   f"10~90%: {row['phyto_p10']:,.0f} ~ {row['phyto_p90']:,.0f}")] if isc.any() else []),
                cols=1), unsafe_allow_html=True)
        cap(f"블록 = 50 m 칸 안에서 같은 구역인 10 m 칸들 ({units.n:,}개). 색은 {res['runs']}회 반복 중 그 개월째까지 "
            f"'{KIND[kind]}'였던 비율. 정화 완료 = 블록 흙을 모두 파서 씻고, 조립분 합격토는 검증 결과(세척 뒤 "
            f"{PP['WASH_VERIFY_DAYS']:g}일, 가정)가 나오고 불합격토(세립분·슬러지 + 기준 초과 조립분)는 반출까지 끝남 "
            f"(안정화 블록은 섞은 뒤 양생 {cure}일 + 시험 {PP['STAB_TEST_DAYS']:g}일 뒤 합격 판정). "
            f"식물정화 블록은 그 블록의 가장 진한 칸이 기준까지 내려간 해의 수확일. 식생 정착 = 식재 후 {veg_m}개월(가정). "
            f"되메움·정지(안정화는 복토·정지, 식물정화는 없음)는 정화가 끝난 순서대로 {bf_units}조 × 하루 "
            f"{PP['BACKFILL_M3_DAY']:g} m³(표준품셈), 식재는 그다음 표준시방서 식재 적기(중부 봄 3/10~5/20·가을 10/1~11/30) "
            f"(조 수·서천 지역 구분은 가정). 굴착 순서: {ps.ORDERS[order]}.")
    with t2:
        fig = go.Figure()
        traces = [("disturbed", "공사 중 (파헤친 땅)", "#fb923c"), ("clean", "정화 완료", "#2dd4bf"),
                  ("planted", "식재 완료", "#4ade80"), ("established", "식생 정착", "#a3e635")]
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
        cap(f"공사 중 = 굴착을 시작했지만 되메움이 끝나지 않은 면적. 식생 정착은 식재 후 {veg_m}개월(가정)이에요.")
    with t3:
        fig = go.Figure(go.Histogram(x=mo[~np.isnan(mo)], nbinsx=40, marker_color="#a78bfa", opacity=.85,
                                     name="준공 시점"))
        fig.add_vline(x=deadline, line=dict(color="#f87171", dash="dash"), annotation_text=f"기한 {deadline}개월")
        fig.add_vline(x=float(np.median(static["months"])), line=dict(color="#4b5563", dash="dot"),
                      annotation_text="정적 계산 중앙값", annotation_position="bottom right")
        fig.update_layout(height=360, xaxis_title="착공 후 준공까지 (개월, 되메움·정지 완료 기준)",
                          yaxis_title="반복 횟수", showlegend=False)
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        q = np.nanquantile(mo, [.1, .5, .8, .9]) if unfinished < 1 else [np.nan] * 4
        table(pd.DataFrame([{"P10": q[0], "P50 (중앙값)": q[1], "P80": q[2], "P90": q[3],
                                    "기한 안 준공 확률": f"{on_time:.0%}", "상한 안 미완료": f"{unfinished:.0%}"}]).round(1),
                     hide_index=True, use_container_width=True)
        cap("P80 = 10번 중 8번은 그 안에 끝나는 기간. 정적 계산과 다른 이유는 날씨·용량 한계 때문이에요.")
    with t4:
        bd = OPTS["SOIL_BD"]
        fig = go.Figure()
        for key, name, color, capv in (("stock", "야적장 (세척 대기)", "#F59F00", stock_cap),
                                       ("queue", "반출 대기장", "#f472b6", queue_cap),
                                       ("vpile", "처리토 적치장 (검증 대기)", "#2dd4bf", PP["TREATED_PILE_CAP_M3"])):
            qd = res["q"][key]
            fig.add_trace(go.Scatter(x=qd["month"], y=qd["p50"] / bd, name=name, line=dict(color=color, width=3)))
            fig.add_hline(y=capv, line=dict(color=color, dash="dot"), annotation_text=f"{name} 용량")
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
        table(pd.DataFrame({"착공 후": [f"{k + 1}년차" for k in range(yearly.shape[1])],
                                   "P10(억)": np.quantile(yearly, .1, axis=0) / 1e8,
                                   "중앙값(억)": np.median(yearly, axis=0) / 1e8,
                                   "P90(억)": np.quantile(yearly, .9, axis=0) / 1e8})[keep].round(0),
                     hide_index=True, use_container_width=True)
        st.markdown("**지체상금·손실 확률**")
        bid_eok = st.number_input("계약금액 (억 원)", 1, 1000000, int(round(np.median(static["cost"]) / 1e8 * 1.1)),
                                  help="기본값은 정적 원가 중앙값 × 1.1 (임의 시작값). ④ 화면의 입찰가와 같은 뜻")
        bid_won = bid_eok * 1e8
        tc5 = fleet_mod.time_costs(res, OPTS, pv, fleet_mod.load_params(), bid_won=bid_won)
        pen = tc5["penalty"]
        idle_ud = sum(tc5["idle_days"][k] for k in fleet_mod.KEYS)              # 공정 때문에 논 작업일 (조·기마다 합)
        profit = bid_won - tc5["total"]
        st.markdown(ui.cards([
            ("지체상금 (중앙값)", f"{np.median(pen) / 1e8:,.0f}", "억", f"P90 {np.quantile(pen, .9) / 1e8:,.0f}억 · 하루 "
             f"{OPTS['DELAY_RATE_PER_DAY'] * 1000:g}/1000, 상한 {OPTS['DELAY_CAP']:.0%} (국가계약법)"),
            ("계획 차액 (중앙값)", f"{np.median(tc5['extra']) / 1e8:,.1f}", "억",
             f"공기 차이 간접비 {np.median(tc5['sched']) / 1e8:,.1f} + 장비 유휴비 {np.median(tc5['idle']) / 1e8:,.1f}억 "
             f"(유휴 작업일 중앙값 {np.median(idle_ud):,.0f}일, 집행기준 제73조)"),
            ("손실 확률", f"{(profit < 0).mean():.0%}", "", "계약금액 < 원가 + 계획 차액 + 지체상금"),
            ("기대 이익", f"{profit.mean() / 1e8:,.0f}", "억", "반복 평균"),
        ]), unsafe_allow_html=True)
        cap(f"처리한 날에 단가를 쌓았습니다: 세척 = 씻은 물량(m³) × 세척 단가, 반출 = 내보낸 무게(t) × 반출 단가, 안정화 = "
            f"섞은 물량(m³, 재처리 포함) × 안정화 단가, 식물정화 = 처음 심은 날 면적 × 면적 단가. 상한 안에 못 끝난 회차는 "
            f"지체상금을 상한까지 매겼습니다. 단가 범위와 "
            f"기준은 사이드바·④ 화면과 같습니다. 총 사업비 중앙값 {np.median(res['cost']) / 1e8:,.0f}억 "
            f"(정적 계산 {np.median(static['cost']) / 1e8:,.0f}억). 단가가 총사업비 단가라 일반관리비를 다시 곱하지 않았습니다. "
            "누적 사업비 곡선과 총 사업비에는 지체상금·계획 차액이 들어 있지 않고, 위 카드에서 따로 계산합니다(계산 방법은 "
            "'에너지·탄소' 탭 아래 표).")
    with t6:
        zname = {z.zone_id: z.name for z in zones}
        mob_m = OPTS["MOBILIZATION_MONTHS"]
        rows = []
        for m in ("D", "F", "B", "C"):
            sel = units.method == m
            if not sel.any():
                continue
            g = static["groups"].get(m)
            st_m = float(np.median(g)) + mob_m if g is not None and np.any(g) else np.nan
            cl = res["clean"][:, sel]
            dyn = np.where(np.isnan(cl).any(axis=1), np.nan, np.max(np.nan_to_num(cl), axis=1)) / ps.DAYS_PER_MONTH_CAL
            ok_ = np.isfinite(dyn)
            rows.append({"공법": METHOD_NAMES[m], "구역": ", ".join(zname[z] for z in dict.fromkeys(units.zone[sel])),
                         "정적: 공기 (개월, 중앙값)": round(st_m, 1),
                         "동적: 마지막 블록 정화 완료 (개월, 중앙값)":
                             round(float(np.median(dyn[ok_])), 1) if ok_.mean() >= 0.5 else "상한 초과",
                         "동적: P90": round(float(np.quantile(dyn[ok_], .9)), 1) if ok_.mean() >= 0.9 else "상한 초과"})
        rows.append({"공법": "전체 (준공)", "구역": "",
                     "정적: 공기 (개월, 중앙값)": round(float(np.median(static["months"])), 1),
                     "동적: 마지막 블록 정화 완료 (개월, 중앙값)":
                         round(float(np.nanmedian(mo)), 1) if unfinished < 0.5 else "상한 초과",
                     "동적: P90": round(float(np.nanquantile(mo, .9)), 1) if unfinished < 0.1 else "상한 초과"})
        table(pd.DataFrame(rows).astype(str), hide_index=True, use_container_width=True)
        table(pd.DataFrame([{"": "사업비 중앙값 (억, 단가 × 물량)",
                                    "정적": round(float(np.median(static["cost"])) / 1e8),
                                    "동적": round(float(np.median(res["cost"])) / 1e8)}]),
                     hide_index=True, use_container_width=True)
        with st.expander("두 계산이 다른 이유"):
            st.markdown("""
| 항목 | 정적 계산 (②~④ 화면) | 동적 계산 (이 화면) |
| --- | --- | --- |
| 시간 | 물량 ÷ 처리 속도 (한 달 = 평균 작업일) | 하루씩: 요일·공휴일·장항 일강수 30년 중 한 해씩 |
| 장비 | 공법마다 장비가 따로 있어 동시에 진행 | 굴착 장비를 세척·반출 공법이 함께 씀, 안정화·식재 조는 따로 |
| 중간 저장 | 없음 | 야적장·반출 대기장 용량이 차면 앞 공정이 멈춤 |
| 세척률 | 회차마다 한 값 | 회차 평균 + 날마다 흔들림 |
| 안정화 | 혼합 속도만, 기준 달성은 위해성평가 승인 여부 | 혼합 → 양생 → 검증 시험 → 재처리 → (한도 초과 시) 굴착·반출 전환 |
| 식물정화 | 구역에서 가장 진한 칸 ÷ 연 제거량, 모든 블록 동시에 | 블록별 가장 진한 칸, 식재 조 능력·식재 기간·월동(해마다 다시 심기) |
| 끝 | 처리 완료 | 되메움·정지 완료 (지도·곡선은 식재·식생 정착까지) |
""")
        cap("정적 공기의 공법별 값은 ④ 화면과 같은 계산에 착수·준비 기간을 더한 값입니다. 세척 구역의 정적 공기는 세척만이고, "
            "세척 불합격토(세립분·슬러지 + 기준 초과 조립분) 반출은 반출 줄에 들어 있습니다. 동적 계산은 마지막 블록이 정화 완료"
            "(세척토는 검증 결과까지)된 때까지입니다.")
    with t7:
        en = en_mod.account(res, OPTS, pv)
        tcost = fleet_mod.time_costs(res, OPTS, pv, fleet_mod.load_params(), bid_won=bid_won)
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
             f"{'2교대' if OPTS.get('WASH_SHIFTS', 1) >= 2 else '1교대'}"),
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
        table(pd.DataFrame([
            {"항목": f"공기 차이 간접비 ((준공 − 기한 {deadline}개월) × 간접노무비, 제73조①)", "억 원": med(tcost["sched"]) / 1e8},
            {"항목": "장비 유휴비 (날씨가 아니라 공정 때문에 논 작업일, 제73조⑤)", "억 원": med(tcost["idle"]) / 1e8},
            {"항목": "지체상금 (계약금액은 '기성·지체상금' 탭)", "억 원": med(tcost["penalty"]) / 1e8},
        ]).round(1), hide_index=True, use_container_width=True)
        cap("반입·반출비, 현장 관리비, 일반관리비는 단가(총사업비 ÷ 물량)에 이미 들어 있어 더하지 않는다(장항 235,660원/m³ × "
            "128,263 m³ = 기존 공법 사업비 302억 원, 한국환경공단 2017; FRTR RACER 단가는 마크업 포함). 계획끼리는 차액만 본다: "
            "공기 차이 간접비 = (준공 − 기한) × 간접노무 인원 × 월 임금(인원·임금 가정, 기한을 단가의 기준 공기로 본 것도 가정), "
            "보유장비 유휴비 = 장비가격 × 시간당 장비손료계수 × 연간표준가동시간 ÷ 365 × 유휴일 × 1/2(표준품셈 8-3 계수), 세척 "
            "플랜트는 임대료(가정). 비로 쉰 날은 유휴일에서 뺀다. "
            f"전력 = 세척 t × {en_mod.load_params()['WASH_KWH_T']:g} kWh/t(김도형 외 2014, 세척 + 세척수 처리, 15 m³/h급 사례). "
            f"요금 = 한전 산업용(을) 고압A 선택Ⅱ(2026-04-16 시행) 계절·시간대 단가를 운전 시각에 고르게 나눈 값(평균 원/kWh: 여름 "
            f"{pr['summer']:.0f}·봄가을 {pr['spring_fall']:.0f}·겨울 {pr['winter']:.0f}) + 연료비조정·기후환경 14원/kWh(가정), "
            "기본요금은 계약전력(평균 부하) × 8,320원/kW·월. 2교대 시각은 17~01시라 여름·봄·가을 최대부하(15~21시)를 일부 지난다. "
            f"경유 = 표준품셈 장비별 시간당 연료 × 일한 시간 (반출 1조 = 상차 굴착기 + 덤프 15 t {en['per_unit']['trucks_per_crew']}대, "
            "편도 거리는 가정). 탄소 = 경유 2.616 kgCO₂/L(IPCC 2006) + 전력 0.4173 tCO₂eq/MWh(2023 국가 계수). 시간 비용의 "
            "근거와 가정은 ⑥ 화면·docs/DATA_PROVENANCE.md 7.4절.")
    with t8:
        st.markdown("**장비 수 최적화**")
        with st.form("opt_form"):
            a, b, c = st.columns(3)
            target = a.slider("기한 안 준공 확률 목표", 0.5, 0.95, 0.8, 0.05)
            n_screen = b.select_slider("후보 거르기 반복 수", [30, 40, 60], value=40)
            max_steps = c.slider("최대 걸음 수", 4, 16, 12)
            go_opt = st.form_submit_button("최적화 실행 (1~2분)", type="primary")
        start = {"wash": int(OPTS["WASH_UNITS"]), "shift": int(OPTS.get("WASH_SHIFTS", 1)), "exc": int(exc_units),
                 "haul": int(OPTS["DISP_UNITS"]), "backfill": int(bf_units), "stab": int(OPTS["STAB_UNITS"])}
        key = (tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(OPTS.items())), conc_src,
               depth, tuple(sorted(start.items())), bid_won, target, n_screen, 150, max_steps)
        if go_opt:
            st.session_state["opt_key"] = key
        if st.session_state.get("opt_key") != key:
            note("'최적화 실행'을 누르세요",
                 "지금 계획(사이드바·위 공정 계획, 기본값은 추천 장비 수)에서 출발해 장비를 하나씩 늘려 보며 계산합니다.",
                 tone="info")
        else:
            out = opt_run(*key)
            if not out:
                note("계산할 블록이 없습니다")
            else:
                rec = out["recommended"]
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
                show = path.assign(**{"계획": [fmt_plan(r) for _, r in path.iterrows()],
                                      "준공 P80(개월)": path["months_p80"].round(1),
                                      "기한 안 준공": path["on_time"].map("{:.0%}".format),
                                      "총비용(억)": (path["cost_p50"] / 1e8).round(0),
                                      "계획 차액(억)": (path["extra_p50"] / 1e8).round(0),
                                      "탄소(t)": path["co2_p50"].round(0)})
                st.markdown("**걸음마다 늘린 장비 (= 그때의 병목)**")
                table(show[["step", "changed", "계획", "준공 P80(개월)", "기한 안 준공", "총비용(억)", "계획 차액(억)",
                                   "탄소(t)"]].rename(columns={"step": "걸음", "changed": "늘린 장비"}),
                             hide_index=True, use_container_width=True)
                cap(f"계획 {out['n_evaluated']}개를 계산했다(같은 난수로 비교, 후보는 {n_screen}회, 파레토 앞면은 150회). 걸음 규칙: "
                    "지체상금을 뺀 비용 1원당 P80 공기가 가장 많이 주는 장비를 하나 늘린다(지체상금은 상한에 닿으면 계획끼리 차이가 "
                    "없어서 뺀다). 총비용 = 처리 원가(총사업비 단가 × 물량) + 계획 간 차액(기한 대비 공기 차이 간접비 제73조① + 장비 "
                    "유휴비 제73조⑤, 일반관리비 제76조) + 지체상금. 단가에 든 반입·현장 관리비는 다시 더하지 않아, 장비를 늘리는 비용은 "
                    "유휴비로만 나타난다. 세척 플랜트 임대료, 간접노무 인원·임금, 반출 거리는 근거가 약한 가정이라 추천 계획이 바뀔 수 있다. "
                    "추천 계획을 쓰려면 사이드바와 위 공정 계획의 장비 수를 바꾸고 '계산'을 누른다.")
    cap(TIP_PROC + " 자세한 값은 근거 화면의 '공정 시뮬레이션 계수' 탭.", show="근거값·가정값 요약")

# ---------------- ⑧ 금속 재순환 ----------------
elif page == "⑧ 금속 재순환":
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
    rdkey = (tuple(sorted(OPTS.items())), depth, conc_src, tuple(eff.METHODS), dc.MAX_UNITS)
    rtop = dc.choose(decision_table(*rdkey, dc.MODES[rmode]["fastest"], 600, DC_VER), rmode)[0].iloc[0]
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
        st.markdown(f'<div class="t-meta" style="margin-bottom:8px">가장 진한 곳은 <b style="color:#3b82f6">'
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

# ---------------- ⑨ 건강 영향 ----------------
elif page == "⑨ 건강 영향":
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

# ---------------- ⑩ 공정 계획 (공정 단계별 의사결정) ----------------
elif page == "⑩ 공정 계획":
    BD = OPTS["SOIL_BD"]
    S = pplan.STAGES
    _ids = [z.zone_id for z in ACTIVE]
    _pa = st.session_state.get("proc_args")
    if _pa and sorted(_pa["combo"]) == sorted(_ids):           # ⑦에서 계산한 계획이 있으면 그대로 읽는다
        combo, order, pv, n_runs = dict(_pa["combo"]), _pa["order"], dict(_pa["pv"]), int(_pa["n"])
        plan_src = "⑦ 공정 시뮬레이션에서 마지막으로 계산한 계획"
    else:                                                     # 없으면 ⑦의 기본값과 같은 계획
        combo = {zid: REC_COMBO.get(zid, "D") for zid in _ids}
        _r = sizing.as_inputs(combo_rec(combo, OPTS))
        pv = {**P_DEF, "EXC_UNITS": _r["exc"], "BACKFILL_UNITS": _r["backfill"]}
        order, n_runs = "zone_asc", int(P_DEF["SIM_RUNS"])
        plan_src = "⑦ 공정 시뮬레이션의 기본 계획 (⑦에서 공법·순서·장비를 바꾸면 이 화면도 따라 바뀜)"
    st.markdown(ui.heading("공정 단계마다 무엇을 보고 결정할지",
                           "⑦ 공정 시뮬레이션(하루 단위, 장항 30년 강수, 반복 계산) 결과를 공정 단계별로 다시 읽었어요. 새 가정은 "
                           "넣지 않았습니다. 단계별 가동률·대기 물량·임계 공정·관리 기준선을 세고, 장비를 하나 더 두면 무엇이 "
                           "바뀌는지 같은 난수로 비교합니다."), unsafe_allow_html=True)
    res = process_run(tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(OPTS.items())),
                      n_runs, conc_src, depth)
    if res is None:
        note("처리할 구역이 없습니다")
        st.stop()
    units = res["units"]
    mo = res["months"]
    unfinished = float(np.isnan(mo).mean())
    p80 = float(np.quantile(np.where(np.isfinite(mo), mo, np.inf), .8))
    on_time = float((res["late_days"] <= 0).mean())
    kpi = pplan.stage_kpis(res, BD)
    gt = pplan.gantt(res)
    crit = pplan.criticality(res)
    bn = pplan.bottleneck(kpi)
    crit_key = max(crit["share"], key=crit["share"].get) if crit["share"] else None
    zshort = {z.zone_id: z.name.split(" · ")[0] for z in zones}
    fleet_txt = (f"세척 {OPTS['WASH_UNITS']}기{'·2교대' if OPTS.get('WASH_SHIFTS', 1) >= 2 else ''} · 굴착 "
                 f"{int(pv['EXC_UNITS'])}조 · 반출 {OPTS['DISP_UNITS']}조 · 되메움 {int(pv['BACKFILL_UNITS'])}조"
                 + (f" · 안정화 {OPTS['STAB_UNITS']}조" if (units.method == "B").any() else ""))
    cap(show=" · ".join(f"{zshort[z]} {m}" for z, m in combo.items()) + f" · {ps.ORDER_SHORT[order]} · {fleet_txt}",
        text=f"{plan_src}. 공법: " + ", ".join(f"{zshort[z]} {METHOD_NAMES[m]}" for z, m in combo.items())
        + f". 굴착 순서: {ps.ORDERS[order]}. 반복 {res['runs']}회.")
    wip = kpi.dropna(subset=["앞 대기 최대 (m³)"])
    wip_row = wip.loc[wip["앞 대기 최대 (m³)"].idxmax()] if len(wip) else None
    bn_row = kpi.set_index("key").loc[bn] if bn else None
    st.markdown(ui.cards([
        ("준공 P50", f"{np.nanmedian(mo):,.1f}" if unfinished < .5 else "상한 초과", "개월",
         (f"P80 {p80:,.1f}개월 · " if np.isfinite(p80) else "") + f"기한 {deadline}개월 안 {on_time:.0%}"),
        ("병목 공정", S[bn] if bn else "—", "", f"가동률 {bn_row['가동률']:.0%} · 흙을 옮기는 공정 중 가장 높음" if bn else ""),
        ("준공을 정하는 공정", S[crit_key] if crit_key else "—", "",
         f"반복의 {crit['share'][crit_key]:.0%}에서 가장 늦게 끝남" if crit_key else ""),
        ("가장 많이 쌓이는 곳", f"{wip_row['앞 대기 최대 (m³)']:,.0f}" if wip_row is not None else "—", "m³",
         f"{wip_row['앞 대기']} 최대 (중앙값)" if wip_row is not None else ""),
    ]), unsafe_allow_html=True)

    tA, tB, tC, tD = st.tabs(["흐름·병목", "공정표", "단계별 판단", "굴착 순서"])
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
        tbl = kpi.drop(columns=["key"]).copy()
        tbl["가동률"] = tbl["가동률"].map(lambda v: f"{v:.0%}" if np.isfinite(v) else "")
        for c_ in [c for c in tbl.columns if c not in ("공정", "하루 능력", "가동률", "앞 대기")]:
            tbl[c_] = tbl[c_].map(lambda v: f"{v:,.0f}" if isinstance(v, (int, float)) and np.isfinite(v) else "")
        table(tbl.fillna(""), hide_index=True, use_container_width=True)
        cap("가동률 = 그 공정이 시작해서 끝날 때까지 실제로 처리한 양 ÷ (하루 능력 × 날씨로 쉬지 않은 작업일). 가장 높은 공정이 "
            "병목이고, 병목 앞에 흙이 쌓이고 뒤 공정은 놉니다(대기열 모형, Ioannou 2023 · Le Boudec & Thiran). 막힘 = 뒤 공정의 "
            "저장 공간이 차서 멈춘 날, 굶음 = 앞에서 흙이 안 와서 논 날, 논 날 = 일할 수 있었는데 처리량이 0인 날. 앞 대기 최대 = "
            "그 공정 앞에 쌓인 흙의 최댓값(회차 중앙값). 흙의 흐름: 세립분·슬러지 비율은 Boskalis 10~20%, 기준 초과 조립분은 "
            "블록 농도 × (1 − 세척률)이 기준을 넘는 흙. 값은 모두 ⑦과 같은 시뮬레이션에서 나왔어요.")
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
                 "식물정화처럼 수십 년 걸리는 공정은 상한(⑦ 화면 설명) 안에 끝나지 않아 막대를 그리지 않았어요.", tone="info")
        if crit["share"]:
            sh = pd.Series(crit["share"]).rename(index=S).sort_values()
            fig = go.Figure(go.Bar(x=sh.values, y=sh.index, orientation="h", marker_color="#3b82f6",
                                   text=[f"{v:.0%}" for v in sh.values], textposition="outside"))
            fig.update_layout(height=60 + 30 * len(sh), xaxis=dict(range=[0, 1.15], tickformat=".0%",
                                                                   title="반복 중 이 공정이 가장 늦게 끝난 비율"),
                              margin=dict(l=10, r=10, t=30, b=40),
                              title=dict(text="준공을 정하는 공정 (임계 공정 지수)", font=dict(size=13)))
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap(f"공정표의 시작·끝은 ⑦ 시뮬레이션의 누적 처리 곡선에서 그 공정이 처음 일한 날과 마지막 흙을 처리한 날이에요. 빨간 막대 = "
            f"준공을 정하는 공정, 주황 = 병목. 임계 공정 지수: 반복마다 되메움 앞 공정 중 가장 늦게 끝난 공정을 세어 비율로 "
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
            pts.append(f"이 공정이 병목이에요. 가동률 {krow['가동률']:.0%}로 흙을 옮기는 공정 중 가장 높아요. 능력을 늘리면 앞에 "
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
                  if not (lv == "shift" and OPTS.get("WASH_SHIFTS", 1) >= 2)
                  and not (lv == "wash" and OPTS["WASH_UNITS"] >= sizing.plant_max(mp))]
        a_, b_ = st.columns([1.15, 1])
        with a_:
            st.markdown("**장비를 하나 더 두면**")
            if levers:
                static = est.simulate(zones, combo, mp, costs, general, OPTS, n=1000)
                bid_won = round(float(np.median(static["cost"])) / 1e8 * 1.1) * 1e8
                args = (tuple(sorted(combo.items())), order, tuple(sorted(pv.items())), tuple(sorted(OPTS.items())), conc_src,
                        depth)
                base = stage_whatif(*args, "", bid_won)
                rows = []
                for lv in levers:
                    alt = stage_whatif(*args, lv, bid_won)
                    dm = base["months_p80"] - alt["months_p80"]
                    dc = (alt["cost_p50"] - alt["penalty_p50"]) - (base["cost_p50"] - base["penalty_p50"])
                    rows.append({"바꾼 것": LV_TXT[lv],
                                 "준공 P80 (개월)": f"{fmt_m(alt['months_p80'])} ({-dm:+.1f})" if np.isfinite(dm) else fmt_m(alt["months_p80"]),
                                 "기한 안 준공": f"{alt['on_time']:.0%} ({(alt['on_time'] - base['on_time']) * 100:+.0f}%p)",
                                 "지체상금 뺀 비용 (억)": f"{dc / 1e8:+,.1f}",
                                 "1개월 당기는 데 (억)": (f"{dc / 1e8 / dm:,.1f}" if dc > 0 else "추가 비용 없음")
                                 if np.isfinite(dm) and dm > 0.05 else "당겨지지 않음",
                                 "탄소 (t)": f"{alt['co2_p50'] - base['co2_p50']:+,.0f}"})
                table(pd.DataFrame(rows), hide_index=True, use_container_width=True)
                cap(f"지금 계획(P80 {fmt_m(base['months_p80'])}개월, 기한 안 {base['on_time']:.0%})과 장비 하나만 다른 계획을 "
                    "같은 난수(같은 날씨 연도·효율·단가)로 100회씩 계산해 차이만 봤어요(공통 난수, Glasserman & Yao 1992). '1개월 "
                    "당기는 데'는 공기를 줄이는 비용 기울기(Siemens 1971 CPM 공기-비용 절충)예요. 비용 = 처리 원가 + 계획 차액(공기 "
                    "차이 간접비 + 장비 유휴비, 집행기준 제73조). 장비를 늘리는 비용은 유휴비로만 나타나고, 세척 플랜트 임대료·간접노무 "
                    "인원은 근거가 약한 가정이에요(⑦ 장비 계획 최적화와 같은 계산).")
            else:
                note("이 공정은 장비 수로 바꾸는 계산이 없어요",
                     "검증 기간·식재·식생 정착은 장비 수가 아니라 기간(가정)이나 계절로 정해져요. ⑦ 화면 공정 계획에서 바꿀 수 있어요.",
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
                table(pd.DataFrame({"개월": chk["month"], "경보선 P10 (m³)": chk["p10"].round(-2),
                                           "계획 P50 (m³)": chk["p50"].round(-2), "전체 대비 (P50)": chk["pct_p50"].map("{:.0%}".format)}),
                             hide_index=True, use_container_width=True, height=min(320, 36 + 35 * len(chk)))
                cap("공사가 시작되면 매달 실제 누적 처리량을 이 표와 비교해요. 실적이 경보선(P10, 반복 10번 중 9번은 이보다 많이 처리) "
                    "아래면 계획의 나쁜 쪽 10%에 든 것이라 장비·순서를 다시 계산할 때예요. P10을 경보선으로 쓰는 것은 이 화면의 "
                    "약속(가정)이에요.")
            else:
                note("이 공정은 누적 물량 곡선이 없어요", "착수·검증·식물정화·식재·식생 정착은 물량 곡선 대신 공정표의 기간으로 봐요.",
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
            table(pd.DataFrame({"토양": wt["soil"], "토성": wt["texture"], "pH": wt["ph"], "처음 비소 (mg/kg)": wt["as_init_mgkg"],
                                       "2시간 세척": wt["eff_2h_pct"].map("{:g}%".format),
                                       "24시간 담근 뒤 1시간": wt["eff_soak24h_pct"].map("{:g}%".format),
                                       "1시간 × 3회": wt["eff_3x1h_pct"].map("{:g}%".format),
                                       "담근 뒤 1지역 기준 충족": wt["meets_region1_after_soak"]}),
                         hide_index=True, use_container_width=True)
            cap("임진우 외 2014 (지하수토양환경 19(4)), 장항 매입구역 논·밭·임야 흙, 0.5 M 인산암모늄 · pH 6 · 고액비 1:5 실험실 "
                "결과. 비소 제거율이에요. 논 흙만 담근 뒤 세척으로 1지역 기준(25 mg/kg)을 맞췄어요(예상 21.1 mg/kg). 실규모 재현은 "
                "파일럿으로 확인해야 해요(Seo 외 2008 실규모 사례).", show="장항 흙 세척 시험")
        cap("항목마다 오른쪽 표시에 마우스를 올리면 출처가 떠요. [미확인]은 공개 자료에서 찾지 못한 것이에요. 근거 정리: "
            "docs/evidence_audit/process.md")
    with tD:
        oc = order_compare(tuple(sorted(combo.items())), tuple(sorted(pv.items())), tuple(sorted(OPTS.items())), conc_src, depth)
        if oc is None:
            note("처리할 구역이 없습니다")
        else:
            odf, paths = oc
            rel = lambda s: s / max(s.max(), 1e-9) * 100
            show = pd.DataFrame({
                "굴착 순서": odf["order"].map(ps.ORDER_SHORT) + np.where(odf["order"] == order, " ← 지금", ""),
                "준공 P50": odf["months_p50"].round(1), "준공 P80": odf["months_p80"].round(1),
                "비소가 남아 있는 기간 (가중, 개월)": odf["resid_months"].round(1),
                "가장 진한 구역 정화 (개월)": odf["hi_clean_months"].round(1),
                "장비 이동 (km)": odf["move_km"].round(0), "떨어진 곳으로 옮김 (회)": odf["jumps"],
                "물길 재오염 노출": rel(odf["water"]).round(0), "바람 재오염 노출": rel(odf["wind"]).round(0),
                "원가 P50 (억)": (odf["cost_p50"] / 1e8).round(0)})
            crit_cols = ["준공 P80", "비소가 남아 있는 기간 (가중, 개월)", "장비 이동 (km)", "물길 재오염 노출", "바람 재오염 노출"]
            v = show[crit_cols].to_numpy(float)
            v = np.where(np.isnan(v), np.inf, v)
            front = [not any((v[j] <= v[i]).all() and (v[j] < v[i]).any() for j in range(len(v)) if j != i) for i in range(len(v))]
            show.insert(1, "모든 지표에서 지지 않음", ["✓" if f else "" for f in front])
            fmt = {c: "{:,.1f}" for c in ["준공 P50", "준공 P80", "비소가 남아 있는 기간 (가중, 개월)", "가장 진한 구역 정화 (개월)"]}
            fmt.update({c: "{:,.0f}" for c in ["장비 이동 (km)", "떨어진 곳으로 옮김 (회)", "물길 재오염 노출", "바람 재오염 노출",
                                               "원가 P50 (억)"]})
            table(show.style.format(fmt, na_rep="상한 초과")
                         .highlight_min(subset=crit_cols + ["준공 P50", "가장 진한 구역 정화 (개월)", "떨어진 곳으로 옮김 (회)"],
                                        color="#e0f2fe"),
                         hide_index=True, use_container_width=True)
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
                "순서가 없음(파레토). 이 순서를 쓰려면 ⑦ 공정 계획의 '굴착 순서'를 바꾸세요.")
