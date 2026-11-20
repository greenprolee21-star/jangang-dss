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
from lib.db import claim_board, load_tables
from lib.site3d import basemaps, credit_html
from verify import gate

st.set_page_config(page_title="장항 정화 견적·입찰 검토 v2", layout="wide", page_icon="🧮")
st.markdown(ui.CSS, unsafe_allow_html=True)
ui.setup_plotly()
CELL_M = 10
ZONE_RGB = {1: (250, 204, 21), 2: (249, 115, 22), 3: (220, 38, 38)}
METHOD_NAMES = {k: f"{k}. {v}" for k, v in eff.METHODS.items()}


def cap(text: str):
    """설명 문구. 마크다운에서 '~'가 취소선이 되지 않게 막는다 (예: 50~100)."""
    st.caption(text.replace("~", "\\~"))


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


CONC_SOURCES = {
    "survey": "추정 지도 · 타코마 확산 모양 + 매입구역 조사 평균 (기본)",
    "points": "추정 지도 · 타코마 확산 모양 + 논문 실측 14점",
    "mock": "가상 시료 80점 (v2 초기 시연용)",
}


@st.cache_data(show_spinner="비소 농도 지도를 계산하는 중…")
def conc_as(src: str):
    """비소 예측 농도 격자(중앙값, mg/kg). survey·points는 lib/plume.py의 회귀 크리깅, mock은 v1 가상 시료 크리깅."""
    if src == "mock":
        return sc.kriged_as(samples, lats, lons, land)
    return sc.kriged_as_plume(lats, lons, land, src)


@st.cache_data
def measured_points():
    m = plume.load_measured()
    m["label"] = m.apply(lambda r: f"{r.point_id} · {r.land_use} · 비소 {r.as_mgkg:g} mg/kg "
                                   f"({r.depth_cm} cm, {'우상덕 외 2010' if 'WOO' in r.source_id else '안진성 외 2017'})",
                         axis=1)
    return m[["point_id", "lat", "lon", "as_mgkg", "land_use", "depth_cm", "source_id", "label"]]


@st.cache_data
def params():
    return est.load()


@st.cache_data
def cost_refs():
    return pd.read_csv(est.DATA / "cost_references.csv")


mp, costs, general = params()
D = est.defaults(general)


# ---------------- 사이드바: 가정값 조정 ----------------
with st.sidebar:
    st.markdown("### 🧮 장항 정화 견적·입찰 검토")
    cap("v2 · 정화업체·컨설팅사 견적 담당자용 · 비소(As)")
    st.markdown("**발주 조건 (시연용 가정)**")
    conc_src = st.radio("비소 농도 지도", list(CONC_SOURCES), format_func=CONC_SOURCES.get,
                        help="추정 지도: 타코마 구리제련소 실측 2만여 구획에서 배운 거리·바람 감소 모양에 장항 실측을 맞춘 "
                             "회귀 크리깅. 두 장항 자료(매입구역 96점 평균 42.7 mg/kg, 논문 14점)의 수준이 크게 달라 "
                             "기준을 고르게 했습니다. 실측 지도가 아닙니다.")
    depth = st.slider("정화 깊이 (m)", 0.1, 1.5, float(D["DEPTH_M"]), 0.05,
                      help="가정값. 실제 발주에서는 고시 물량을 그대로 쓴다.")
    deadline = st.slider("준공 기한 (개월)", 6, 120, int(D["DEADLINE_MONTHS"]), 1, help="가정값 (시연용).")
    st.markdown("**장비 계획 (가정)**")
    wash_units = st.number_input("세척 플랜트 수 (기)", 1, 60, int(D["WASH_UNITS"]),
                                 help=f"1기 처리 속도 {mp.loc['WASH_RATE', 'low']:g}~{mp.loc['WASH_RATE', 'high']:g} t/hr "
                                      "(FRTR 비용모델·상용 플랜트 사양)")
    disp_units = st.number_input("굴착·반출 장비 조 수", 1, 30, int(D["DISP_UNITS"]),
                                 help=f"1조 {D['DISP_RATE_T_HR']:g} t/hr (출처 없는 가정값)")
    stab_units = st.number_input("안정화 장비 조 수", 1, 30, int(D["STAB_UNITS"]),
                                 help=f"1조 {mp.loc['STAB_RATE', 'low']:g}~{mp.loc['STAB_RATE', 'high']:g} t/hr "
                                      "(FRTR 원위치 얕은 혼합)")
    basis = st.radio("단가 기준", ["JANGHANG", "FRTR"], horizontal=True,
                     format_func=lambda b: "장항 계약 단가 (국내)" if b == "JANGHANG" else "미국 FRTR 환산",
                     help="장항 계약 단가: 세척 235,660원/m³(2017년 진행 중 공구), 대안공법(안정화 등) 사업비÷물량. 장항 값이 없는 반출·식물정화는 "
                          "FRTR 환산값을 씁니다.")
    risk_ok = st.toggle("위해성평가 기반 정화목표 승인 (가정)", value=bool(D["RISK_BASED_OK"]),
                        help="켜면 안정화도 '기준 달성'으로 본다. 토양환경보전법 제15조의5는 위해성평가 결과를 정화 범위·"
                             "시기·수준에 반영하도록 허용하며(사전검증·사후관리 조건), 장항 송림숲은 이 절차로 굴착 없이 "
                             "안정화·복토·식생을 적용했다(한국환경공단 2017).")
    n_mc = st.select_slider("반복 계산 횟수", [500, 1000, 2000, 4000], value=2000)
    loss_target = st.select_slider("허용 손실 확률 (입찰가 참고선)", [0.05, 0.1, 0.2, 0.3], value=0.1,
                                   format_func=lambda x: f"{x:.0%}")
    bms = basemaps()
    bm_name = st.selectbox("배경 영상", list(bms))
    texture, bm_credit = bms[bm_name]
    st.divider()
    cap("농도 지도는 실측 지도가 아니라 추정 지도입니다(가상 시료를 고르면 가상값). 효율·단가 범위와 법령 값은 "
        "문헌·공식 자료이며, 가정값은 ⑥ 화면에 모두 표시됩니다.")

OPTS = {**D, "standard": STD_AS, "DEPTH_M": depth, "DEADLINE_MONTHS": deadline, "WASH_UNITS": wash_units,
        "DISP_UNITS": disp_units, "STAB_UNITS": stab_units, "RISK_BASED_OK": int(risk_ok), "COST_BASIS": basis}
conc = conc_as(conc_src)
IS_MOCK_MAP = conc_src == "mock"
MAP_NOTE = "가상 시료" if IS_MOCK_MAP else "추정 지도"
zones = sc.zones_from_kriging(conc, STD_AS, CELL_HA, depth)
ZMAP = {z.zone_id: z for z in zones}
ACTIVE = [z for z in zones if z.volume_m3 > 0]     # 지도에 따라 빈 구역이 생길 수 있다
ZCOLOR = {"Z1": "#facc15", "Z2": "#f97316", "Z3": "#dc2626"}
total_v = sum(z.volume_m3 for z in zones)
total_a = sum(z.area_ha for z in zones)


@st.cache_data(show_spinner="모든 공법 조합을 계산하는 중…")
def comparison(opts_items: tuple, depth_m: float, n: int, src: str):
    zs = sc.zones_from_kriging(conc_as(src), STD_AS, CELL_HA, depth_m)
    return est.compare(zs, mp, costs, general, dict(opts_items), n=n)


def run(combo: dict, n: int):
    return est.simulate(zones, combo, mp, costs, general, OPTS, n=n)


# ---------------- 머리 ----------------
st.markdown(ui.hero(
    "장항 정화 견적·입찰 검토 대시보드 v2",
    "발주처가 고시한 정화 물량을 받아, 어떤 공법 조합으로 · 얼마의 원가로 · 기한 안에 · 기준을 맞추며 처리할지 계산하고 "
    "입찰가별 손실 확률을 보여줍니다. 공법 효율과 단가는 문헌의 범위에서 수천 번 뽑아 계산합니다.",
    [("우려기준: 법령 원문 확인", "real"), ("효율 범위: 장항·국내외 논문", "real"), ("단가: 장항 계약 단가 · 미국 FRTR", "real"),
     ("처리 속도: FRTR·상용 플랜트", "real"), ("지체상금: 국가계약법", "real"),
     (("시료 농도·물량: 시연용 가상", "mock") if IS_MOCK_MAP else ("농도 지도: 실측 맞춤 추정 (타코마 학습)", "real")),
     ("깊이·기한·반출 속도: 가정", "mock")]),
    unsafe_allow_html=True)
st.markdown(ui.cards([
    ("정화 대상 면적 (비소 1지역 기준 초과)", f"{total_a:,.1f}", "ha", f"크리깅 예측 중앙값 기준 · {MAP_NOTE}"),
    ("정화 물량 (고시값 가정)", f"{total_v / 1e4:,.1f}", "만 m³", f"면적 × 깊이 {depth:g} m (가정)"),
    ("비소 우려기준 (1지역)", f"{STD_AS:g}", "mg/kg", "토양환경보전법 시행규칙 별표3 · 원문 대조 완료"),
    ("준공 기한", f"{deadline}", "개월", "가정 · 사이드바에서 조정"),
]), unsafe_allow_html=True)

PAGES = ["① 발주 조건", "② 공법별 기준 달성", "③ 조합 비교", "④ 원가·공기·입찰가", "⑤ 공사 중 유출수", "⑥ 근거·가정"]
try:      # ?page=3 처럼 주소로 화면을 바로 열 수 있다 (발표·공유용)
    start_page = min(max(int(st.query_params.get("page", 1)) - 1, 0), len(PAGES) - 1)
except ValueError:
    start_page = 0
page = option_menu(None, PAGES,
                   icons=["clipboard-data", "eyedropper", "diagram-3", "cash-coin", "droplet-half", "shield-check"],
                   orientation="horizontal", default_index=start_page, key="nav2",
                   styles={"container": {"padding": "4px", "background-color": "#0f1a2e", "border-radius": "14px",
                                         "border": "1px solid rgba(148,163,184,.18)"},
                           "icon": {"font-size": "14px"},
                           "nav-link": {"font-size": "13px", "font-weight": "600", "color": "#cbd5e1",
                                        "border-radius": "10px", "margin": "0 2px", "--hover-color": "#16233d"},
                           "nav-link-selected": {"background": "linear-gradient(135deg,#14b8a6,#6366f1)",
                                                 "color": "white"}})
base_layers = [maps.terrain(texture, 0), raster.dim(lats, lons)]

# ---------------- ① 발주 조건 ----------------
if page == "① 발주 조건":
    st.markdown(ui.question("발주처가 고시한 정화 구역과 물량",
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
            pts, pt_color, pt_name = measured_points(), [56, 189, 248], "논문 실측 14점 (위치는 그림에서 읽은 근사)"
        layers = list(base_layers) + [raster.bitmap(raster.class_image_url(classes, ZONE_RGB), lats, lons, "zones"),
                                      pdk.Layer("ScatterplotLayer", id="samples", data=pts, pickable=not IS_MOCK_MAP,
                                                get_position=["lon", "lat"], get_radius=9 if not IS_MOCK_MAP else 7,
                                                radius_min_pixels=3 if IS_MOCK_MAP else 5,
                                                get_fill_color=pt_color + [235], get_line_color=[2, 6, 23],
                                                stroked=True, line_width_min_pixels=1)] + maps.landmarks()
        st.pydeck_chart(maps.deck(layers, maps.VIEW_2D), height=560)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
        st.markdown(maps.legend_html([(z.name, list(ZONE_RGB[k])) for k, z in enumerate(zones, start=1)]
                                     + [(pt_name, pt_color)]), unsafe_allow_html=True)
    with right:
        tab = pd.DataFrame([{"구역": z.name, "면적(ha)": round(z.area_ha, 1), "물량(m³)": round(z.volume_m3),
                             "평균 농도(mg/kg)": round(z.mean_conc, 1), "상위 10% 농도(mg/kg)": round(z.p90_conc, 1)}
                            for z in zones])
        st.dataframe(tab, hide_index=True, use_container_width=True)
        st.markdown(ui.cards([("합계 물량", f"{total_v:,.0f}", "m³", f"≈ {total_v * D['SOIL_BD']:,.0f} 톤 "
                                                                    f"(용적밀도 {D['SOIL_BD']:g} t/m³)")], cols=1),
                    unsafe_allow_html=True)
        if IS_MOCK_MAP:
            cap("농도: 가상 시료 80점(굴뚝 거리·북서풍 침적 가정으로 생성, 반경 1.5 km 비소 평균 42.7·최대 169.8 mg/kg인 "
                "실제 표토 조사에 보정)을 로그 정규 크리깅으로 이은 예측 중앙값. 지형 DEM(AWS Terrain Tiles)으로 바다를 뺐다. "
                "구역 경계는 농도 단계로 나눈 것이며 실제 관리 경계가 아니다.")
        else:
            pp = plume.load_params()
            cap(f"농도: 타코마 ASARCO 구리제련소 실측 {pp['N_MEASURED']:,.0f}개 구획(+굴착 {pp['N_CENSORED']:,.0f}개는 "
                f"하한)으로 맞춘 감소식 — 굴뚝 거리가 2배면 농도 ×{2 ** pp['DECAY_B']:.2f}, 바람이 잦은 쪽이 조금 높음 — 에 "
                f"장항 바람(ERA5)을 넣고, 농도 수준은 "
                + ("매입구역 표토 96점 평균 42.7 mg/kg(양경 외 2014)에 맞춘 뒤" if conc_src == "survey"
                   else "논문 실측 14점의 평균에 맞춘 뒤")
                + " 실측 14점의 차이를 크리깅으로 더한 예측 중앙값. 실측 지도가 아니다. 지형 DEM으로 바다를 뺐고, "
                  "구역 경계는 농도 단계로 나눈 것이다.")
            with st.expander("실측 14점과 검증 결과"):
                mp_ = measured_points()
                st.dataframe(mp_[["point_id", "land_use", "depth_cm", "as_mgkg", "lat", "lon"]]
                             .rename(columns={"point_id": "지점", "land_use": "토지", "depth_cm": "깊이(cm)",
                                              "as_mgkg": "비소(mg/kg)", "lat": "위도(근사)", "lon": "경도(근사)"}),
                             hide_index=True, use_container_width=True)
                key = "SURVEY" if conc_src == "survey" else "POINTS"
                cap(f"한 점씩 빼고 예측한 오차(로그): 평균 치우침 {pp[f'CV_JH_{key}_BIAS_RK']:+.2f} "
                    f"(×{np.exp(pp[f'CV_JH_{key}_BIAS_RK']):.2f}), RMSE {pp[f'CV_JH_{key}_RMSE_RK']:.2f}. "
                    f"조사 평균 기준 지도는 14점보다 평균 {np.exp(-pp['CV_JH_SURVEY_BIAS_RK']):.1f}배 낮게 예측한다 — "
                    "14점 중 8점이 오염이 쌓이는 숲 시료이고 "
                    "(우상덕 외 2010은 '밭·논·대지는 객토·혼합, 임야는 축적'으로 설명), 매입구역 96점은 토지 전체를 고르게 "
                    "조사했기 때문으로 본다 [해석]. 위치는 논문 지점도를 축척 막대로 읽은 근사값(수십 m 오차 가능).")

# ---------------- ② 공법별 기준 달성 ----------------
elif page == "② 공법별 기준 달성":
    st.markdown(ui.question("공법마다 기준을 맞출 확률은?",
                            "공법 효율을 문헌의 최소~최대 범위에서 뽑아 구역 칸마다 계산했습니다. 효율 범위 안 어디든 같은 "
                            "가능성으로 본 균등분포는 가정입니다."), unsafe_allow_html=True)
    rng = np.random.default_rng(7)
    e = eff.draws(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], n_mc, rng)
    r = eff.draws(mp.loc["PHYTO_RM", "low"], mp.loc["PHYTO_RM", "high"], n_mc, rng)
    yrs_by_zone = {}
    rows = []
    for z in ACTIVE:
        fail = eff.wash_fail_fraction(z.conc_mgkg, STD_AS, e)
        sub = z.conc_mgkg[:: max(1, len(z.conc_mgkg) // 1500)]
        yrs = eff.phyto_years(sub, STD_AS, r, D["SOIL_BD"], depth).max(axis=1)
        yrs_by_zone[z.zone_id] = yrs
        rows.append({"구역": z.name,
                     "D 세척 1회로 기준 달성 비율 (중앙값)": f"{1 - np.median(fail):.0%}",
                     "D 세척 후 반출로 넘기는 비율 (10~90%)": f"{np.quantile(fail, .1):.0%} ~ {np.quantile(fail, .9):.0%}",
                     "F 반출처리": "100% (부지 밖으로 이동)",
                     "C 고사리로 기준까지 (년, 중앙값)": f"{np.median(yrs):,.0f}",
                     f"C 기한 {deadline}개월 안 달성 확률": f"{(yrs * 12 <= deadline).mean():.0%}",
                     "B 안정화 (총농도)": "0% · 총농도 불변" + (" (위해성 기반 승인 시 달성)" if risk_ok else "")})
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        grid = np.linspace(mp.loc["WASH_EFF", "low"], mp.loc["WASH_EFF", "high"], 60)
        for z in ACTIVE:
            color = ZCOLOR[z.zone_id]
            fig.add_trace(go.Scatter(x=grid, y=1 - eff.wash_fail_fraction(z.conc_mgkg, STD_AS, grid), name=z.name,
                                     mode="lines", line=dict(color=color, width=3)))
        fig.add_vrect(x0=58, x1=62, fillcolor="rgba(45,212,191,.15)", line_width=0,
                      annotation_text="장항 현장 플랜트 약 60%", annotation_position="top left")
        fig.update_layout(height=340, title=dict(text="세척 제거율에 따른 1회 기준 달성 비율", font=dict(size=14)),
                          xaxis_title="비소 제거율 (%) · 문헌 범위 12.3~70.5%", yaxis_title="구역 물량 중 달성 비율",
                          yaxis=dict(tickformat=".0%", range=[0, 1.02]))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap("제거율 하한 12.3%: 임진우 외(2014) 장항 밭 토양 인산암모늄 1회 · 상한 70.5%: Cho et al.(2020) 장항 표토 "
                   "혼합산 실험실 · 현장 약 60%: Kim et al.(2012) 장항 인근 현장 플랜트 자갈·모래 분획.")
    with c2:
        fig = go.Figure()
        for z in ACTIVE:
            color = ZCOLOR[z.zone_id]
            fig.add_trace(go.Box(x=yrs_by_zone[z.zone_id], name=z.name.split(" · ")[0], marker_color=color,
                                 boxpoints=False))
        fig.add_vline(x=deadline / 12, line=dict(color="#94a3b8", dash="dash"),
                      annotation_text=f"기한 {deadline / 12:.1f}년")
        fig.update_layout(height=340, title=dict(text="고사리 식물정화로 구역 전체가 기준에 닿는 햇수", font=dict(size=14)),
                          xaxis_title="년 (로그 눈금)", xaxis_type="log", showlegend=False,
                          xaxis=dict(tickvals=[1, 3, 10, 30, 100, 300, 1000, 3000]))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap("제거량 0.35~5 kg/ha·년: Kohda et al.(2022, 일본 8년 현장) ~ Matzen et al.(2022, 미국 4년 현장), 초록만 "
                   "확인. 해마다 같은 양을 빼낸다고 가정. 한국 노지 월동 생존율 10% 미만(오훈근 외 2007)이라 해마다 다시 "
                   "심어야 하며 그 비용은 빠져 있음.")
    st.markdown('<div class="tip">안정화(B)는 생물학적접근성 비소를 29~86% 낮추지만(장항 토양 실험, 철 기반) 총농도는 '
                '그대로입니다. 정화기준은 우려기준이며(토양환경보전법 시행령 제10조), 위해성평가 결과를 정화 수준에 반영하려면 '
                '사전검증과 사후관리가 필요합니다(법 제15조의5, 위해성평가 지침). 장항 송림숲은 이 절차를 거쳐 12만 8,263 m³에 '
                '안정화·복토·식생을 적용했습니다(한국환경공단 2017). 석탄재+탄산칼슘 같은 알칼리 개량제는 장항 토양에서 '
                '오히려 +138~+375% 늘린 사례가 있습니다(안진성 외 2017).</div>', unsafe_allow_html=True)

# ---------------- ③ 조합 비교 ----------------
elif page == "③ 조합 비교":
    st.markdown(ui.question("구역별 공법 조합 전체 비교",
                            f"세 구역에 공법 네 개(D·F·C·B)를 배정하는 {4 ** len(zones)}가지 조합을 모두 계산했습니다. "
                            "점 하나가 조합 하나입니다. 왼쪽 위(싸고 확실한)로 갈수록 좋은 조합입니다."),
                unsafe_allow_html=True)
    df = comparison(tuple(sorted(OPTS.items())), depth, 600, conc_src)
    loss_col = [c for c in df.columns if c.startswith("손실")][0]
    fig = go.Figure(go.Scatter(x=df["원가 중앙값(억)"], y=df["기준·기한 달성 확률"], mode="markers",
                               marker=dict(size=11, color=np.minimum(df["공기 중앙값(개월)"], deadline * 3),
                                           colorscale="Viridis", showscale=True, colorbar=dict(title="공기<br>(개월)")),
                               text=df["조합"], hovertemplate="%{text}<br>원가 %{x:,.0f}억<br>달성 %{y:.0%}<extra></extra>"))
    fig.update_layout(height=430, xaxis_title="원가 중앙값 (억 원)", yaxis_title="기준·기한 달성 확률",
                      yaxis=dict(tickformat=".0%", range=[-0.03, 1.05]))
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    best = df.sort_values(["기준·기한 달성 확률", "원가 중앙값(억)"], ascending=[False, True]).head(8)
    show = best[["조합", "원가 P10(억)", "원가 중앙값(억)", "원가 P90(억)", "공기 중앙값(개월)", "기한 준수 확률",
                 "기준·기한 달성 확률", loss_col]].copy()
    st.markdown("**달성 확률이 높고 원가가 낮은 상위 8개 조합**")
    st.dataframe(show.style.format({**{c: "{:,.0f}" for c in show.columns if "(억)" in c},
                                    "공기 중앙값(개월)": "{:,.1f}", "기한 준수 확률": "{:.0%}",
                                    "기준·기한 달성 확률": "{:.0%}"}),
                 hide_index=True, use_container_width=True)
    cap("D 세척 · F 반출처리 · C 고사리 식물정화 · B 안정화. 조합 비교는 계산 속도를 위해 600회 반복이며, ④ 화면은 "
               "사이드바에서 고른 횟수로 다시 계산합니다. 원가에는 일반관리비 6%가 포함되고 이윤·지체상금은 빠져 있습니다.")
    st.session_state["best_combo"] = {z: best.iloc[0][z] for z in ZMAP if z in best.columns}

# ---------------- ④ 원가·공기·입찰가 ----------------
elif page == "④ 원가·공기·입찰가":
    st.markdown(ui.question("고른 조합의 원가·공기와 입찰가별 손실 확률",
                            "구역마다 공법을 고르면, 효율·단가 범위에서 반복 계산한 원가와 공기 분포, 그리고 입찰가를 "
                            "바꿨을 때의 손실 확률을 보여줍니다. 입찰가는 담당자가 정합니다."), unsafe_allow_html=True)
    default = st.session_state.get("best_combo") or {z.zone_id: "D" for z in ACTIVE}
    cols = st.columns(len(ACTIVE))
    combo = {}
    opts_m = list(eff.METHODS)
    for col, z in zip(cols, ACTIVE):
        combo[z.zone_id] = col.selectbox(z.name, opts_m, index=opts_m.index(default.get(z.zone_id, "D")),
                                         format_func=lambda m: METHOD_NAMES[m], key=f"m_{z.zone_id}")
    sim = run(combo, n_mc)
    s = est.summarize(sim, OPTS, loss_target)
    bid_ref = s[f"손실 {loss_target:.0%} 입찰가(억)"] * 1e8
    st.markdown(ui.cards([
        ("원가 중앙값 (10~90%)", f"{s['원가 중앙값(억)']:,.0f}", "억", f"{s['원가 P10(억)']:,.0f} ~ {s['원가 P90(억)']:,.0f}억"),
        ("공기 중앙값", f"{s['공기 중앙값(개월)']:,.1f}", "개월", f"90% 상한 {s['공기 P90(개월)']:,.1f}개월 · 기한 {deadline}"),
        ("기준·기한 달성 확률", f"{s['기준·기한 달성 확률']:.0%}", "", f"기한 준수 {s['기한 준수 확률']:.0%}"),
        (f"손실 확률 {loss_target:.0%}가 되는 입찰가", f"{bid_ref / 1e8:,.0f}", "억", "참고선 · 지체상금 포함"),
    ]), unsafe_allow_html=True)

    c1, c2 = st.columns([1.25, 1])
    with c1:
        refs = cost_refs()
        fig = go.Figure(go.Histogram(x=sim["cost"] / 1e8, nbinsx=50, marker_color="#2dd4bf", opacity=.85,
                                     name="원가 분포"))
        ref_rows = []
        for rr, color in zip(refs.itertuples(), ["#fbbf24", "#a78bfa", "#f472b6", "#60a5fa"]):
            unit = rr.unit_krw_per_m3 if pd.notna(rr.unit_krw_per_m3) else \
                rr.amount_100m_krw * 1e8 / (rr.soil_m3 + (0 if pd.isna(rr.waste_m3) else rr.waste_m3))
            amount = unit * total_v * (1 + OPTS["GA_RATE"]) / 1e8
            fig.add_trace(go.Scatter(x=[amount, amount], y=[0, 1], mode="lines", yaxis="y2", name=rr.label,
                                     line=dict(color=color, dash="dot", width=2),
                                     hovertemplate=f"{rr.label}<br>{unit:,.0f}원/m³ → {amount:,.0f}억<extra></extra>"))
            ref_rows.append({"국내 사례": rr.label, "원/m³": f"{unit:,.0f}", "이번 물량 환산(억)": f"{amount:,.0f}"})
        fig.update_layout(height=360, title=dict(text="원가 분포와 국내 사례 단가로 환산한 같은 물량의 금액",
                                                 font=dict(size=14)),
                          xaxis_title="억 원", yaxis_title="반복 횟수", showlegend=False,
                          yaxis2=dict(overlaying="y", range=[0, 1], visible=False))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        st.dataframe(pd.DataFrame(ref_rows), hide_index=True, use_container_width=True)
        cap("점선 = 국내 사례의 원/m³ × 이번 물량 × (1+일반관리비). 용산은 폐기물 포함 수주액 ÷ (오염토+폐기물), 장항은 "
                   "2012 계획 추정(약 2,000억 ÷ 94.3만 m³), 나머지는 국내 유류 부지 설계 단가(이재영 외 2016). 오염물질·연도가 "
                   "달라 참고용.")
    with c2:
        gm = {METHOD_NAMES[k]: float(np.median(v)) for k, v in sim["groups"].items() if np.any(v)}
        fig = go.Figure(go.Bar(x=list(gm.values()), y=list(gm.keys()), orientation="h", marker_color="#a78bfa",
                               text=[f"{v:,.1f}개월" for v in gm.values()], textposition="outside"))
        fig.add_vline(x=deadline - OPTS["MOBILIZATION_MONTHS"], line=dict(color="#f87171", dash="dash"),
                      annotation_text="기한(착수 기간 제외)")
        fig.update_layout(height=360, title=dict(text="공법별 공정 기간 (중앙값, 동시 진행)", font=dict(size=14)),
                          xaxis_title="개월", xaxis_type="log" if max(gm.values() or [1]) > 200 else "linear")
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
        cap(f"세척 {mp.loc['WASH_RATE', 'low']:g}~{mp.loc['WASH_RATE', 'high']:g} t/hr·기 × {wash_units}기, "
                   f"안정화 {mp.loc['STAB_RATE', 'low']:g}~{mp.loc['STAB_RATE', 'high']:g} t/hr·조 × {stab_units}조 "
                   f"(FRTR), 반출 {D['DISP_RATE_T_HR']:g} t/hr·조 × {disp_units}조(가정), 하루 {D['HOURS_PER_DAY']:g}시간 · "
                   f"월 {D['DAYS_PER_MONTH']:g}일(FRTR 운전 가정). 참고: 장항 비매입구역 실적은 3개 공구가 20만 6,172 m³를 "
                   "37개월에 정화했습니다(환경부·한국환경공단 보도자료).")

    st.markdown('<div class="q" style="font-size:1.05rem">입찰가를 바꾸면 손실 확률은?</div>', unsafe_allow_html=True)
    lo_b, hi_b = float(np.quantile(sim["cost"], .02)), float(np.quantile(sim["cost"], .995)) * 1.35
    bid_in = st.slider("검토할 입찰가 (억 원)", lo_b / 1e8, hi_b / 1e8, float(np.clip(bid_ref, lo_b, hi_b)) / 1e8,
                       (hi_b - lo_b) / 1e8 / 200, format="%.0f")
    p_loss, e_profit = bidm.loss_probability(bid_in * 1e8, sim["cost"], sim["late"], OPTS["DELAY_RATE_PER_DAY"],
                                             OPTS["DELAY_CAP"])
    grid = np.linspace(lo_b, hi_b, 120)
    cv = bidm.curve(grid, sim["cost"], sim["late"], OPTS["DELAY_RATE_PER_DAY"], OPTS["DELAY_CAP"])
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[b / 1e8 for b, _, _ in cv], y=[p for _, p, _ in cv], name="손실 확률",
                             line=dict(color="#f87171", width=3)))
    fig.add_trace(go.Scatter(x=[b / 1e8 for b, _, _ in cv], y=[m / 1e8 for _, _, m in cv], name="기대 이익(억)",
                             yaxis="y2", line=dict(color="#2dd4bf", width=2, dash="dot")))
    fig.add_vline(x=bid_in, line=dict(color="#e2e8f0", dash="dash"))
    fig.update_layout(height=330, xaxis_title="입찰가 (억 원)", yaxis=dict(title="손실 확률", tickformat=".0%"),
                      yaxis2=dict(title="기대 이익 (억 원)", overlaying="y", side="right", showgrid=False),
                      legend=dict(y=-0.3))
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    st.markdown(ui.cards([("이 입찰가의 손실 확률", f"{p_loss:.0%}", "", "손실 = 입찰가 < 원가 + 지체상금"),
                          ("기대 이익", f"{e_profit / 1e8:,.0f}", "억", "반복 계산 평균"),
                          ("지체상금 규칙", "0.05%/일", "", "상한 계약금액의 30% · 국가계약법")], cols=3),
                unsafe_allow_html=True)
    cap("지체상금 = 입찰가 × 1천분의 0.5 × 늦은 날수, 상한 100분의 30 (국가계약법 시행규칙 제75조, 시행령 제74조). "
               "도구는 입찰가를 정하지 않습니다. 경쟁사 가격과 입찰 제도(최저가·적격심사)는 반영하지 않았습니다.")

# ---------------- ⑤ 공사 중 유출수 (제안서 부가) ----------------
elif page == "⑤ 공사 중 유출수":
    st.markdown(ui.question("공사 중 이 지점에서 물이 새면 어디로 갈까? (제안서 부가 자료)",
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
                        key="runoff_map2", height=520)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
    with right:
        st.markdown(ui.cards([("흐르는 거리", f"{rep['length_m']:,.0f}", "m", ""),
                              ("기준 초과 토양을 지나는 길이", f"{rep['exceed_m']:,.0f}", "m", ""),
                              ("도착", rep["end"].split("(")[0], "", rep["end"])], cols=1), unsafe_allow_html=True)
    cap("지형: AWS Terrain Tiles(SRTM 기반, 약 30 m 원해상도를 10 m로 재표본). 웅덩이를 메운 뒤 물길을 잇는 방식이라 "
               "실제로 물이 고이는 습지·저지대는 그대로 지나간다고 계산되는 한계가 있습니다(코드 리뷰 지적 사항).")

# ---------------- ⑥ 근거·가정 ----------------
else:
    st.markdown(ui.question("이 화면의 숫자는 어디서 왔나?",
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
    t1, t2, t3, t4, t5 = st.tabs(["공법 효율 범위", "단가", "일반 계수·가정", "국내 비용 참고", "수치 검증 기록"])
    with t1:
        st.dataframe(mp.reset_index(), hide_index=True, use_container_width=True)
    with t2:
        st.dataframe(costs, hide_index=True, use_container_width=True)
        g = general.set_index("param_id")["value"]
        cap(f"환산: 2006년 달러 × CPI {g['CPI_LATEST']:g} ÷ {g['CPI_2006']:g} (미국 BLS) × {g['FX_KRW_PER_USD']:,.2f}원/달러 "
                   f"(한국은행 2025 평균) = 1달러(2006)당 {g['CPI_LATEST'] / g['CPI_2006'] * g['FX_KRW_PER_USD']:,.0f}원.")
    with t3:
        st.dataframe(general, hide_index=True, use_container_width=True)
    with t4:
        st.dataframe(cost_refs(), hide_index=True, use_container_width=True)
        cap("이재영 외(2016): 국내 단일기술 정화사례 743건의 m³당 평균 정화비용은 10만 원 이하 41.05%, 10만~50만 원 "
                   "41.72%. 공법별 단가표는 국내 공개 자료에서 찾지 못했습니다.")
    with t5:
        st.dataframe(claim_board(), hide_index=True, use_container_width=True)
    cap("지도 배경: EOxCloudless(Sentinel-2 2020, 비상업 CC BY-NC-SA 4.0) · 지형: AWS Terrain Tiles · 참고 지물: "
               "OpenStreetMap · 우려기준: 토양환경보전법 시행규칙 별표3. v1 대시보드는 app_v1.py.")
