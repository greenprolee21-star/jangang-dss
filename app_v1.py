"""장항제련소 재자연화 의사결정 대시보드.

다섯 단계 이야기: ① 얼마나 오염됐나 → ② 유출수는 어디로 → ③ 어떻게 치유하나 → ④ 치유 후 무엇이 되나 → ⑤ 믿을 수 있나
결정자: 국가습지복원사업 이후 장기 관리계획 담당자 / 수치는 모형·원자료에서만 나오며 LLM이 만들지 않는다.
"""
import contextlib
import io
import math
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st
from streamlit_option_menu import option_menu

from lib import buildings as bld
from lib import field, hydro, maps, raster, remediation as rem, scene3d, ui
from lib.connectors import OPEN_METEO_CREDIT, connector_status, open_meteo_annual_radiation, openalex_search
from lib.db import claim_board, load_tables
from lib.mcda import CRITERIA, PRESETS, alternatives_for_zone, rank_stability, topsis
from lib.site3d import basemaps, credit_html
from verify import gate

st.set_page_config(page_title="장항 재자연화 DSS", layout="wide", page_icon="🌿")
st.markdown(ui.CSS, unsafe_allow_html=True)
ui.setup_plotly()
CELL_M = 10


# ---------------- 데이터·모형 ----------------
# 데이터 파일이 바뀌면 캐시가 새로 계산되도록 수정 시각을 캐시 키에 넣는다
DATA_VER = tuple(sorted((f.name, f.stat().st_mtime) for f in (Path(__file__).parent / "data").iterdir()))


@st.cache_resource
def _seen_version():
    return {"ver": None}


if _seen_version()["ver"] != DATA_VER:
    st.cache_data.clear()
    _seen_version()["ver"] = DATA_VER


@st.cache_data
def base(ver):
    zones, alts, standards, backend = load_tables()
    lats, lons, elev = field.load_grid()
    return zones, alts, standards, backend, lats, lons, elev, field.load_samples(), rem.load_params()


zones, alts, standards, backend, lats, lons, elev, samples, params = base(DATA_VER)
land = elev > hydro.SEA_M
STD = dict(zip(standards["substance"], standards["region1_mgkg"]))
CELL_HA = field.cell_area_ha(lats)
LAND_HA = float(land.sum() * CELL_HA)


@st.cache_data
def kriged(sub: str, ver=DATA_VER):
    return field.surfaces(field.krige(samples, sub, lats, lons, land), STD[sub])


@st.cache_data
def combined(ver=DATA_VER):
    s = [kriged(x) for x in field.SUBS]
    return {k: np.fmax.reduce([x[k] for x in s]) for k in ("ratio", "p_exceed", "unc_factor", "conc")}


@st.cache_data
def heat(sub_key: str, kind: str, method: str = "", year: int = 0, expo: bool = True, ver=DATA_VER):
    surf = combined() if sub_key == "종합" else kriged(sub_key)
    if kind == "after":
        total, ex = rem.apply(surf["ratio"], method, year, params)
        return raster.image_url(ex if expo else total, "ratio")
    v = {"ratio": surf["ratio"], "prob": surf["p_exceed"], "unc": surf["unc_factor"]}[kind]
    return raster.image_url(v, kind)


@st.cache_data
def validation(sub: str, ver=DATA_VER):
    return field.loocv(samples, sub, lats[0], lons[0])


@st.cache_resource
def drainage():
    filled = hydro.fill(elev)
    d = hydro.flow_dir(filled, CELL_M)
    return d, hydro.accumulation(filled, d)


@st.cache_data(ttl=86400)
def irradiance(schema: str = "annual+monthly"):     # 반환 형식이 바뀌면 이 문자열을 바꿔 캐시를 새로 만든다
    try:
        return open_meteo_annual_radiation()
    except Exception:
        return None


def ground(lat, lon):
    return float(elev[int(np.argmin(abs(lats - lat))), int(np.argmin(abs(lons - lon)))])


def param_txt(pid):
    r = params.loc[pid]
    return f"{r['label']} {r['value']:g} {r['unit']} ({'출처 확인' if r['status'] == 'sourced' else '가정'})"


def pick_layer(values, extra, label_fn, stride=3):
    """클릭·툴팁용 투명 격자 (보이지 않지만 선택된다)."""
    df = field.cells(lats, lons, values, lambda v: [0, 0, 0, 1], extra=extra, stride=stride)
    df["label"] = [label_fn(r) for r in df.itertuples()]
    return pdk.Layer("GridCellLayer", id="cells", data=df, get_position="pos", cell_size=CELL_M * stride,
                     get_fill_color="fill", pickable=True, extruded=False)


# ---------------- 사이드바 ----------------
with st.sidebar:
    st.markdown("### 🌿 장항 재자연화 DSS")
    st.caption("옛 장항제련소 일대 · 충남 서천군")
    sub_pick = st.selectbox("중금속", ["종합"] + field.SUBS,
                            format_func=lambda s: "종합 (가장 심한 물질 기준)" if s == "종합" else s)
    method = st.selectbox("치유 공법", list(rem.METHODS), index=2, format_func=lambda m: f"{m}. {rem.METHODS[m]}")
    bms = basemaps()
    bm_name = st.selectbox("배경 영상", list(bms))
    texture, bm_credit = bms[bm_name]
    st.divider()
    st.caption("시료 농도는 학습용 가상값입니다. 지형·위성영상·일사량·우려기준은 실제 자료입니다.")

surf = combined() if sub_pick == "종합" else kriged(sub_pick)
ratio, p_ex, unc = surf["ratio"], surf["p_exceed"], surf["unc_factor"]
exceed_ha = float(np.nansum(ratio > 1) * CELL_HA)
uncertain_ha = float(np.nansum((p_ex > 0.2) & (p_ex < 0.8)) * CELL_HA)
tl = rem.timeline(ratio, CELL_HA, params)
yrs = rem.years_to_target(tl, "노출 기준 초과 면적(ha)")
rad = irradiance()

# ---------------- 머리 ----------------
st.markdown(ui.hero(
    "장항제련소 재자연화 의사결정 대시보드",
    "땅이 얼마나 오염됐는지 보고, 공사 중 유출수의 길을 미리 그려 보고, 치유 공법별로 몇 년이 걸리는지 비교한 뒤, "
    "깨끗해진 땅에 무엇을 지으면 어떤 이익이 있는지까지 한 흐름으로 판단합니다.",
    [("실제 지형·위성영상", "real"), ("실제 일사량 (Open-Meteo)", "real"), ("우려기준: 법령 원문 확인", "real"),
     ("시료 농도: 가상 (실제 조사 평균·최댓값에 보정)", "mock")]), unsafe_allow_html=True)
st.markdown(ui.cards([
    ("우려기준 초과 추정 면적", f"{exceed_ha:,.0f}", "ha", f"육지의 {exceed_ha / LAND_HA:.0%}"),
    ("판별이 애매한 면적", f"{uncertain_ha:,.0f}", "ha", "초과 확률 20~80% · 추가 조사 대상"),
    (f"{method} 공법 · 노출 위험 95% 해소", f"{yrs[method]}" if yrs[method] is not None else "20+", "년",
     rem.METHODS[method]),
    ("연간 일사량 (실측)", f"{rad['kwh_m2']:,.0f}" if rad else "—", "kWh/m²", "태양광 계산에 사용"),
]), unsafe_allow_html=True)

page = option_menu(None, ["얼마나 오염됐나", "유출수는 어디로", "어떻게 치유하나", "치유 후 무엇이 되나", "믿을 수 있나"],
                   icons=["radioactive", "droplet-half", "recycle", "buildings", "shield-check"],
                   orientation="horizontal", default_index=0, key="nav",
                   styles={"container": {"padding": "4px", "background-color": "#0f1a2e", "border-radius": "14px",
                                         "border": "1px solid rgba(148,163,184,.18)"},
                           "icon": {"font-size": "15px"},
                           "nav-link": {"font-size": "14px", "font-weight": "600", "color": "#cbd5e1",
                                        "border-radius": "10px", "margin": "0 2px", "--hover-color": "#16233d"},
                           "nav-link-selected": {"background": "linear-gradient(135deg,#14b8a6,#6366f1)",
                                                 "color": "white"}})
base_layers = [maps.terrain(texture, 0), raster.dim(lats, lons)]

# ---------------- ① 오염 현황 ----------------
if page == "얼마나 오염됐나":
    st.markdown(ui.question("땅 전체가 어디서 얼마나 오염됐을까?",
                            "시료 80곳의 값을 크리깅(가까운 시료일수록 더 믿는 통계적 보간)으로 이어, 시료가 없는 곳까지 "
                            "땅 전체를 예측했습니다."), unsafe_allow_html=True)
    a, b, c = st.columns([3, 1, 1])
    kind = a.segmented_control("지도에 칠할 값", ["오염 정도", "기준을 넘을 확률", "예측 불확실성"], default="오염 정도") \
        if hasattr(st, "segmented_control") else a.radio("지도에 칠할 값", ["오염 정도", "기준을 넘을 확률", "예측 불확실성"],
                                                         horizontal=True)
    view3d = b.toggle("3D 등고선 모형", value=False, help="기준 1·2·5·10배 이상 구역을 층층이 쌓아 올립니다.")
    show_pts = c.toggle("시료 지점", value=True)
    key = {"오염 정도": "ratio", "기준을 넘을 확률": "prob", "예측 불확실성": "unc"}[kind or "오염 정도"]

    layers = list(base_layers)
    if view3d:
        layers.append(raster.terraces(lats, lons, ratio))
    else:
        layers.append(raster.bitmap(heat(sub_pick, key), lats, lons))
        if key == "ratio":
            layers += raster.glow_contours(lats, lons, ratio)
    layers.append(pick_layer(ratio, {"ratio": ratio, "p": p_ex, "u": unc},
                             lambda r: f"기준 대비 {r.ratio:.1f}배 · 초과 확률 {r.p:.0%} · 불확실성 ×/÷{r.u:.2f}"))
    if show_pts:
        s = samples.copy()
        k = "As" if sub_pick == "종합" else sub_pick
        s["label"] = [f"시료 {p} · {k} {v:g} mg/kg (가상)" for p, v in zip(s["point_id"], s[f"{k}_mgkg"])]
        layers.append(pdk.Layer("ScatterplotLayer", id="samples", data=s, get_position=["lon", "lat"], get_radius=7,
                                radius_min_pixels=3, get_fill_color=[248, 250, 252, 230], get_line_color=[2, 6, 23],
                                stroked=True, line_width_min_pixels=1, pickable=True))
    layers += maps.landmarks()
    left, right = st.columns([4, 1.25])
    with left:
        st.pydeck_chart(maps.deck(layers, maps.VIEW_3D if view3d else maps.VIEW_2D), height=600)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
    with right:
        if key == "ratio" or view3d:
            st.markdown(ui.legend(raster.gradient_css("ratio"), ["0.3", "1배", "2", "5", "10", "20배"],
                                  "우려기준 대비 배수"), unsafe_allow_html=True)
        elif key == "prob":
            st.markdown(ui.legend(raster.gradient_css("prob"), ["0%", "50%", "100%"], "기준을 넘을 확률"),
                        unsafe_allow_html=True)
        else:
            st.markdown(ui.legend(raster.gradient_css("unc"), ["믿을 만함", "", "불확실"], "예측 불확실성 (×/÷)"),
                        unsafe_allow_html=True)
        st.markdown("<br>", unsafe_allow_html=True)
        bands = [(0, 1, "기준 이하"), (1, 2, "1~2배"), (2, 5, "2~5배"), (5, 10, "5~10배"), (10, 1e9, "10배 초과")]
        areas = [float(np.nansum((ratio > lo) & (ratio <= hi)) * CELL_HA) for lo, hi, _ in bands]
        fig = go.Figure(go.Bar(x=areas, y=[n for _, _, n in bands], orientation="h",
                               marker_color=[f"rgb{tuple(raster.color_of('ratio', max(lo, .5) * 1.05 + .01))}"
                                             for lo, _, _ in bands],
                               text=[f"{x:,.0f} ha" for x in areas], textposition="outside"))
        fig.update_layout(height=250, title=dict(text="오염 단계별 면적", font=dict(size=14)),
                          yaxis=dict(autorange="reversed"), xaxis=dict(visible=False))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

    st.markdown('<div class="q" style="font-size:1.05rem">판별이 애매한 곳 → 다음 조사 추천</div>', unsafe_allow_html=True)
    cand = pd.DataFrame([{"i": i, "j": j, "p": p_ex[i, j], "u": unc[i, j]}
                         for i in range(0, len(lats), 4) for j in range(0, len(lons), 4) if land[i, j]])
    cand["score"] = cand["u"] * (1 - (cand["p"] - .5).abs() * 2)
    picks = []
    for r in cand.sort_values("score", ascending=False).itertuples():
        if all(math.hypot(r.i - q.i, r.j - q.j) * CELL_M > 250 for q in picks):
            picks.append(r)
        if len(picks) == 3:
            break
    cols = st.columns(3)
    for n, (col, q) in enumerate(zip(cols, picks)):
        col.markdown(f'<div class="card"><div class="k">조사 추천 {n + 1}</div>'
                     f'<div class="v">{q.p:.0%}<span class="u">초과 확률</span></div>'
                     f'<div class="s">{lats[q.i]:.5f}, {lons[q.j]:.5f} · 불확실성 ×/÷{q.u:.2f}</div></div>',
                     unsafe_allow_html=True)
    st.caption("초과 확률이 50%에 가깝고 불확실성이 큰 곳을 250 m 이상 떨어뜨려 골랐습니다. 여기를 재면 애매한 면적이 가장 많이 줄어듭니다.")

# ---------------- ② 유출수 ----------------
elif page == "유출수는 어디로":
    st.markdown(ui.question("공사 중 이 지점에서 물이 새어 나오면 어디로 흘러갈까?",
                            "지도를 클릭하면 실제 지형을 따라 가장 가파른 아래쪽으로 물길을 이어, 어떤 오염 토양을 쓸고 "
                            "어디에 닿는지 보여줍니다. 하늘색 선은 평소 빗물이 모이는 물길입니다."), unsafe_allow_html=True)
    d8, acc = drainage()
    sel = (st.session_state.get("runoff_map") or {}).get("selection", {}).get("objects", {})
    picked = (sel.get("cells") or [None])[0]
    if picked:
        si, sj = int(picked["i"]), int(picked["j"])
    else:
        clat, clon = bld.FACILITIES["eco"]["center"]
        si, sj = int(np.argmin(abs(lats - clat))), int(np.argmin(abs(lons - clon)))
    rep = hydro.path_report(hydro.trace(si, sj, d8, elev), lats, lons, elev, ratio, CELL_M)

    streams = [{"pos": [float(lons[j]), float(lats[i])]} for i in range(0, len(lats), 2) for j in range(0, len(lons), 2)
               if land[i, j] and acc[i, j] > 300]
    flow = rep["coords"]
    layers = list(base_layers) + [
        raster.bitmap(heat(sub_pick, "ratio"), lats, lons),
        pdk.Layer("ScatterplotLayer", id="streams", data=streams, get_position="pos", get_radius=6,
                  radius_min_pixels=1, get_fill_color=[125, 211, 252, 150]),
        pick_layer(ratio, {"ratio": ratio}, lambda r: f"여기서 유출 시작 · 기준 대비 {r.ratio:.1f}배"),
        pdk.Layer("PathLayer", id="runoff-glow", data=[{"path": flow}], get_path="path", get_color=[34, 211, 238, 70],
                  width_min_pixels=16, cap_rounded=True, joint_rounded=True),
        pdk.Layer("PathLayer", id="runoff", data=[{"path": flow, "label": "예상 유출 경로"}], get_path="path",
                  get_color=[165, 243, 252, 255], width_min_pixels=4, cap_rounded=True, joint_rounded=True,
                  pickable=True),
        pdk.Layer("ScatterplotLayer", id="ends",
                  data=[{"pos": flow[0], "c": [250, 204, 21], "label": "유출 시작"},
                        {"pos": rep["end_lonlat"], "c": [34, 211, 238], "label": f"도착: {rep['end']}"}],
                  get_position="pos", get_fill_color="c", get_radius=14, radius_min_pixels=7, stroked=True,
                  get_line_color=[2, 6, 23], line_width_min_pixels=2, pickable=True)] + maps.landmarks()
    left, right = st.columns([4, 1.25])
    with left:
        st.pydeck_chart(maps.deck(layers, maps.VIEW_2D), on_select="rerun", selection_mode="single-object",
                        key="runoff_map", height=560)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
        st.caption("출발점: " + ("클릭한 지점" if picked else "에코센터 공사 예정지 (기본값) — 지도를 클릭해 바꾸세요"))
    with right:
        st.markdown(ui.cards([("흐르는 거리", f"{rep['length_m']:,.0f}", "m", ""),
                              ("내려가는 높이", f"{rep['drop_m']:.1f}", "m", "")], cols=1),
                    unsafe_allow_html=True)
        st.markdown(ui.cards([("오염 토양을 지나는 길이", f"{rep['exceed_m']:,.0f}", "m", "기준 초과 구간"),
                              ("도착 지점", rep["end"].split("(")[0], "", rep["end"])], cols=1),
                    unsafe_allow_html=True)

    prof = pd.DataFrame(rep["profile"])
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=prof["거리(m)"], y=prof["표고(m)"], fill="tozeroy", mode="lines", line_shape="spline",
                             line=dict(color="#94a3b8", width=2), fillcolor="rgba(148,163,184,.15)", name="지형",
                             hovertemplate="%{x:.0f} m 지점 · 높이 %{y:.1f} m<extra></extra>"))
    rr = prof["기준 대비 배수"].fillna(0)
    fig.add_trace(go.Scatter(x=prof["거리(m)"], y=prof["표고(m)"], mode="markers", name="지나는 토양",
                             marker=dict(size=8, color=[f"rgb{tuple(raster.color_of('ratio', max(v, .3)))}" for v in rr],
                                         line=dict(width=0)),
                             customdata=rr, hovertemplate="기준 대비 %{customdata:.1f}배<extra></extra>"))
    fig.update_layout(height=240, title=dict(text="물길 단면 — 점 색은 지나는 토양의 오염 정도", font=dict(size=14)),
                      xaxis_title="출발점에서 거리 (m)", yaxis_title="높이 (m)", showlegend=False)
    st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

    first_exceed = next((p["거리(m)"] for p in rep["profile"] if p["기준 대비 배수"] and p["기준 대비 배수"] > 1), None)
    tips = ["출발점 바로 아래 <b>20 m 안</b>에 침사 울타리(실트펜스)를 둘러 흙탕물이 물길로 들어가는 것을 먼저 막습니다."]
    if first_exceed == 0:
        tips.append("<b>출발점부터</b> 기준 초과 토양입니다. 굴착토는 덮개를 씌워 따로 쌓고, 비 오기 전 둘레에 흙막이를 둡니다.")
    elif first_exceed is not None:
        tips.append(f"출발 후 <b>{first_exceed:,.0f} m 지점부터</b> 기준 초과 토양을 지납니다. 그 전에 임시 배수로로 물길을 돌립니다.")
    if rep["end"].startswith("바다"):
        tips.append("최종 도착이 <b>바다</b>입니다. 해안 직전 저지대에 임시 침전지를 두고 유출수의 탁도·중금속을 정기적으로 잽니다.")
    else:
        tips.append(f"물이 <b>{rep['end']}</b>에 이릅니다. 그곳의 고인 물과 퇴적토를 공사 전후로 비교 측정합니다.")
    st.markdown("**대비 방안 (경로 계산 결과로 자동 작성)**")
    st.markdown("".join(f'<div class="tip">{t}</div>' for t in tips), unsafe_allow_html=True)
    st.caption("지형 원자료는 약 30 m 해상도(SRTM 기반)라 도랑·배수관은 반영되지 않습니다. 유출수에 녹아 나오는 중금속 양은 "
               "토양–물 분배계수가 필요해, 여기서는 지나는 토양의 오염 정도로만 표시합니다.")

# ---------------- ③ 치유 ----------------
elif page == "어떻게 치유하나":
    st.markdown(ui.question("어떤 공법으로 치유하면 몇 년 뒤 얼마나 깨끗해질까?",
                            f"<b>{method}. {rem.METHODS[method]}</b> — {rem.HOW[method]}"), unsafe_allow_html=True)
    ratio_mean = float(np.nanmean(np.where(ratio > 1, ratio, np.nan)))
    st.markdown(f'<div class="q" style="font-size:1.05rem">현장에서는 이렇게 진행돼요 — 3D 과정 시뮬레이션</div>'
                f'<div class="lead">기준을 넘는 땅의 평균 오염도(기준 대비 {ratio_mean:.1f}배)인 흙 한 덩어리에 공법을 적용했을 때, '
                f'해마다 무엇을 하고 흙이 어떻게 바뀌는지 보여줍니다. ▶ 재생을 누르거나 연도 막대를 움직여 보세요. '
                f'사이드바에서 공법을 바꾸면 장면이 바뀝니다.</div>', unsafe_allow_html=True)
    scene3d.remediation_scene(method, ratio_mean, params)
    st.markdown('<div class="q" style="font-size:1.05rem">땅 전체로 보면</div>', unsafe_allow_html=True)
    a, b = st.columns([3, 1.4])
    year = a.slider("치유 시작 후 몇 년?", 0, 20, 5)
    what = b.radio("무엇을 볼까", ["노출 (사람·생물이 닿는 정도)", "흙 속 총량"], horizontal=True)
    expo = what.startswith("노출")
    col = "노출 기준 초과 면적(ha)" if expo else "총농도 기준 초과 면적(ha)"
    now = tl[(tl["id"] == method) & (tl["연도"] == year)][col].iloc[0]
    start = tl[(tl["id"] == method) & (tl["연도"] == 0)][col].iloc[0]
    left, right = st.columns([3, 2])
    with left:
        st.pydeck_chart(maps.deck(list(base_layers) + [raster.bitmap(heat(sub_pick, "after", method, year, expo),
                                                                     lats, lons)] + maps.landmarks(), maps.VIEW_2D),
                        height=470)
        st.markdown(ui.legend(raster.gradient_css("ratio"), ["0.3", "1배", "2", "5", "10", "20배"],
                              f"{year}년 뒤 우려기준 대비 배수"), unsafe_allow_html=True)
    with right:
        st.markdown(ui.cards([(f"{year}년 뒤 기준 초과 면적", f"{now:,.0f}", "ha", f"시작 대비 {now - start:+,.0f} ha")], cols=1), unsafe_allow_html=True)
        fig = go.Figure()
        for (mid, name), color in zip(rem.METHODS.items(), ui.SERIES):
            g = tl[tl["id"] == mid]
            fig.add_trace(go.Scatter(x=g["연도"], y=g[col], mode="lines", line_shape="spline", name=f"{mid}. {name}",
                                     line=dict(color=color, width=4 if mid == method else 2,
                                               dash="solid" if mid == method else "dot"),
                                     opacity=1 if mid == method else .65))
        fig.add_vline(x=year, line=dict(color="#64748b", dash="dash"))
        fig.update_layout(height=360, title=dict(text="공법별 기준 초과 면적 변화", font=dict(size=14)),
                          xaxis_title="치유 시작 후 연수", yaxis_title="ha", legend=dict(y=-0.35))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    tot = rem.years_to_target(tl, "총농도 기준 초과 면적(ha)")
    st.markdown(ui.cards([(f"{m}. {rem.METHODS[m]}", f"{yrs[m]}" if yrs[m] is not None else "20+", "년",
                           "노출 95% 해소 · 총량 " + (f"{tot[m]}년" if tot[m] is not None else "그대로 또는 20년+"))
                          for m in rem.METHODS], cols=5), unsafe_allow_html=True)
    used = {"A": ["MGMT_R"], "B": ["STAB_R"], "C": ["PHYTO_K"], "D": ["WASH_EFF", "WASH_START"], "E": ["COVER_R"]}[method]
    st.caption("이 시뮬레이션의 계수: " + " · ".join(param_txt(p) for p in used) +
               ". '가정'은 문헌·통계로 아직 확인하지 않은 값입니다.")
    with st.expander("구역별 우선순위 비교 (다기준 평가, 전문가용)"):
        Z = zones.set_index("zone_id")
        zsel = st.selectbox("구역", list(Z.index), format_func=lambda z: f"{z} · {Z.loc[z, 'name']}")
        preset = st.selectbox("관점", list(PRESETS))
        w = {c: st.slider(label, 0, 50, PRESETS[preset][c], 5, key=f"w_{preset}_{c}") for c, label, _ in CRITERIA}
        ranked = topsis(alternatives_for_zone(alts, Z.loc[zsel]), w)
        stab = rank_stability(alternatives_for_zone(alts, Z.loc[zsel]), w, n=300)
        ranked["1순위 비율(가중치 ±20%)"] = ranked["alt_id"].map(stab).fillna(0).map("{:.0%}".format)
        st.dataframe(ranked[["rank", "alt_id", "name", "score", "1순위 비율(가중치 ±20%)"]].rename(
            columns={"rank": "순위", "alt_id": "공법", "name": "이름", "score": "점수"}), hide_index=True,
            use_container_width=True)
        st.caption("공법별 평가 점수는 목업입니다.")

# ---------------- ④ 치유 후 ----------------
elif page == "치유 후 무엇이 되나":
    st.markdown(ui.question("치유한 땅에 무엇을 지으면, 어떤 에너지 이익과 방문객을 얻을까?",
                            "실제 지형 위에 시설 개념 매스를 세우고, 실측 일사량으로 태양광 발전량을 계산했습니다."),
                unsafe_allow_html=True)
    plans = {"생태 교육형": ["eco"], "산업유산형": ["heritage", "eco"], "에너지 자립형": ["eco", "biorefinery", "canopy"],
             "전부 보기": list(bld.FACILITIES)}
    a, b = st.columns([3, 2])
    pick = a.radio("구상안", list(plans), horizontal=True, index=3)
    keys = plans[pick]
    focus = b.selectbox("가까이 볼 시설", ["전체 배치"] + keys, index=1,
                        format_func=lambda k: bld.FACILITIES[k]["name"] if k in bld.FACILITIES else k)
    biomass_ha = exceed_ha if "biorefinery" in keys else 0.0
    sm = bld.summary(keys, params, rad["kwh_m2"] if rad else 0.0, biomass_ha)
    parts = pd.DataFrame(bld.geometry(keys, ground))
    deckpath = bld.deck_path(ground)
    if focus in bld.FACILITIES:
        flat, flon = bld.FACILITIES[focus]["center"]
        view = dict(latitude=flat - 0.0006, longitude=flon, zoom=17.6, pitch=60, bearing=-25)
    else:
        view = dict(latitude=36.0095, longitude=126.6728, zoom=15.9, pitch=55, bearing=-20)
    layers = [maps.terrain(texture, 1),
              pdk.Layer("PolygonLayer", id="buildings", data=parts, get_polygon="polygon", get_elevation="height",
                        get_fill_color="fill", extruded=True, wireframe=True, get_line_color=[226, 232, 240, 90],
                        pickable=True, auto_highlight=True,
                        material={"ambient": 0.5, "diffuse": 0.65, "shininess": 64, "specularColor": [90, 90, 90]}),
              pdk.Layer("PathLayer", id="deck-glow", data=[deckpath], get_path="path", get_color=[251, 191, 36, 80],
                        width_min_pixels=12),
              pdk.Layer("PathLayer", id="deck", data=[deckpath], get_path="path", get_color=[253, 230, 138],
                        width_min_pixels=3, pickable=True)] + maps.landmarks(z=40)
    irr_m = (rad or {}).get("monthly_kwh_m2") or [0.0] * 12
    info = {k: bld.details(k, params, rad["kwh_m2"] if rad else 0.0, irr_m) for k in keys}
    st.markdown(ui.cards([("태양광 발전 (연간, 선택 시설 합계)", f"{sm['pv_mwh']:,.0f}", "MWh", ""),
                          ("시설 전력 자립률", f"{sm['self_suff']:.0%}" if sm["self_suff"] else "—", "", "발전 ÷ 수요"),
                          ("온실가스 감축 (연간)", f"{sm['co2_t']:,.0f}", "tCO₂eq", ""),
                          ("동시 수용 인원", f"{sm['people']:,}", "명", "설계 가정")]), unsafe_allow_html=True)
    scene3d.buildings_scene(keys, focus, lats, lons, elev, info, height=700)
    st.caption("건물을 클릭하면 카메라가 다가가고 오른쪽에 구성·태양광·전력 정보가 열립니다. '분해해서 보기'를 누르면 외피·구조·녹색지붕·태양광이 "
               "층층이 떨어져 어떻게 지어지는지 보입니다. 건축 개념 모델이며 실제 설계안이 아닙니다. 지형은 실제 표고 자료입니다.")
    with st.expander("위성영상 위 배치도로 보기"):
        st.pydeck_chart(maps.deck(layers, view), height=460)
        st.markdown(credit_html(bm_credit), unsafe_allow_html=True)
    if sm["biomass_mwh_th"]:
        st.info(f"식물정화로 수확하는 바이오매스(초과 면적 {biomass_ha:,.0f} ha 기준)를 에너지로 쓰면 연간 약 "
                f"{sm['biomass_mwh_th']:,.0f} MWh(열)를 얻습니다. 중금속이 든 바이오매스이므로 재(ash) 처리 기준이 필요합니다.",
                icon="🔥")
    # ---- 시설별 전력 수지 ----
    st.markdown('<div class="q" style="font-size:1.05rem">시설별 태양광 발전과 전력 사용</div>', unsafe_allow_html=True)
    names = [info[k]["name"].split(" (")[0] for k in keys]
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_trace(go.Bar(name="태양광 발전", x=names, y=[info[k]["gen_mwh"] for k in keys], marker_color="#fbbf24",
                             text=[f"{info[k]['gen_mwh']:,.0f}" for k in keys], textposition="outside"))
        fig.add_trace(go.Bar(name="전력 수요", x=names, y=[info[k]["demand_mwh"] for k in keys], marker_color="#60a5fa",
                             text=[f"{info[k]['demand_mwh']:,.0f}" if info[k]["demand_mwh"] else "" for k in keys],
                             textposition="outside"))
        fig.update_layout(barmode="group", height=330, title=dict(text="연간 발전 vs 수요 (MWh)", font=dict(size=14)),
                          legend=dict(y=-0.25))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    with c2:
        fig = go.Figure()
        months = [f"{m}월" for m in range(1, 13)]
        for k, color in zip(keys, ["#fbbf24", "#f97316", "#facc15", "#fde047"]):
            fig.add_trace(go.Bar(name=info[k]["name"].split(" (")[0], x=months, y=info[k]["monthly_mwh"], marker_color=color))
        dem = sum(info[k]["demand_monthly_mwh"] for k in keys)
        fig.add_trace(go.Scatter(name="월평균 수요 (연간 ÷ 12)", x=months, y=[dem] * 12, mode="lines",
                                 line=dict(color="#60a5fa", dash="dash", width=3)))
        fig.update_layout(barmode="stack", height=330, title=dict(text="월별 태양광 발전 (실측 월 일사량 기준)", font=dict(size=14)),
                          legend=dict(y=-0.3))
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

    # ---- 시설 하나 자세히 ----
    dk = st.selectbox("자세히 볼 시설", keys, index=keys.index(focus) if focus in keys else 0,
                      format_func=lambda k: info[k]["name"])
    d = info[dk]
    st.markdown(ui.cards([("태양광 모듈", f"{d['modules']:,}", "장", f"패널 면적 {d['pv_m2']:,} m²"),
                          ("설비용량", f"{d['kwp']:,.1f}", "kWp", f"kWp당 연 {d['yield_kwh_kwp']:,} kWh"),
                          ("연간 발전 / 수요", f"{d['gen_mwh']:,.0f}", f"/ {d['demand_mwh']:,.0f} MWh",
                           f"연면적 {d['gfa_m2']:,} m² · 최대 {d['floors']}층"),
                          ("자립률 · 연간 수지", f"{d['self_suff']:.0%}" if d["self_suff"] else "—",
                           f"{d['net_mwh']:+,.0f} MWh", f"온실가스 감축 {d['co2_t']:,.0f} tCO₂eq")]), unsafe_allow_html=True)
    st.markdown(f'<div class="fac"><h4>{d["name"]} — 어떻게 지어지나</h4>'
                f'<div style="color:#cbd5e1;font-size:.92rem">{d["idea"]}</div></div>', unsafe_allow_html=True)
    st.dataframe(pd.DataFrame(d["components"])[["구성요소", "면적(m²)", "개수", "역할"]], hide_index=True,
                 use_container_width=True)
    st.caption("3D 장면에서 건물을 클릭한 뒤 '분해해서 보기'를 누르면 이 구성요소들이 층별로 떨어져 보입니다. "
               "kWp(설비용량) = 패널 면적 × 모듈 효율 × 1 kW/m² (표준조건). 발전량은 수평면 일사량 기준이라 경사 설치 효과는 반영하지 않았습니다. "
               "월 수요는 연간 수요를 12로 나눈 값으로, 냉난방에 따른 계절 변동은 반영하지 않았습니다.")
    st.caption(f"습지 관찰 데크 약 {deckpath['length_m']:,.0f} m · 계산식: 발전량 = 태양광 면적 × 실측 일사량 × "
               + param_txt("PV_EFF") + " × " + param_txt("PV_PR") + " / 수요 = 연면적 × " + param_txt("EUI_EDU")
               + " / 감축 = 발전량 × " + param_txt("GRID_EF") + " / 수용 = 연면적 × 0.6 ÷ " + param_txt("OCC_M2"))
    st.markdown(OPEN_METEO_CREDIT, unsafe_allow_html=True)

# ---------------- ⑤ 검증 ----------------
else:
    st.markdown(ui.question("이 화면의 숫자는 얼마나 믿을 수 있나?",
                            "실제 자료와 가상 자료를 나누고, 모형 계수가 어디서 왔는지, 원문과 대조한 결과를 보여줍니다."),
                unsafe_allow_html=True)
    board = claim_board()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        gate_ok = gate.run(strict=False) == 0
    v = validation("As" if sub_pick == "종합" else sub_pick)
    sourced = int((params["status"] == "sourced").sum())
    st.markdown(ui.cards([
        ("검증 게이트", "PASS" if gate_ok else "FAIL", "", buf.getvalue().strip().splitlines()[-1].split(":", 1)[-1]),
        ("보간 정확도 (한 점씩 빼고 예측)", f"×/÷{v['median_factor']:.2f}", "", f"로그 RMSE {v['rmse_log']:.2f} · {v['n']}점"),
        ("법령 원문으로 확인된 기준값", f"{int((board['적대적'] == 'CONFIRMED').sum())}",
         f"/ {int((board['적대적'] != 'MOCK').sum())}", "토양환경보전법 시행규칙 별표3"),
        ("출처 확인된 모형 계수", f"{sourced}", f"/ {len(params)}", "나머지는 설계 가정"),
    ]), unsafe_allow_html=True)
    t1, t2, t3 = st.tabs(["자료별 성격", "모형 계수", "수치 검증 기록"])
    with t1:
        st.dataframe(pd.DataFrame([
            {"자료": "지형 표고", "성격": "실제", "출처": "AWS Terrain Tiles (USGS SRTM·GMTED2010, NOAA ETOPO1)"},
            {"자료": "위성영상", "성격": "실제", "출처": "EOxCloudless (Copernicus Sentinel-2, 2020)"},
            {"자료": "일사량", "성격": "실제", "출처": "Open-Meteo 과거기상 (ERA5)"},
            {"자료": "전망산·송림산림욕장 위치", "성격": "실제", "출처": "OpenStreetMap"},
            {"자료": "토양오염우려기준 1지역", "성격": "실제·검증", "출처": "토양환경보전법 시행규칙 별표3"},
            {"자료": "시료 80점 농도·오염 분포", "성격": "가상 (보정)", "출처": "굴뚝 거리·풍향 침적 가정. 반경 1.5 km 비소 평균·최댓값을 실제 표토 조사(96점, 평균 42.7·최대 169.8 mg/kg; 양경 외 2014)에 맞춤. 공간 분포 모양은 가정"},
            {"자료": "치유·에너지 모형 계수", "성격": "출처 확인 / 가정", "출처": "모형 계수 탭"},
            {"자료": "건물 매스", "성격": "개념 설계", "출처": "lib/buildings.py"}]), hide_index=True,
            use_container_width=True)
    with t2:
        st.dataframe(params.reset_index().rename(columns={"param_id": "ID", "label": "계수", "value": "값", "unit": "단위",
                                                          "status": "상태", "source_id": "출처", "note": "비고"}),
                     hide_index=True, use_container_width=True)
    with t3:
        st.dataframe(board, hide_index=True, use_container_width=True)
    with st.expander("연결된 데이터 서비스와 문헌 검색"):
        st.caption(f"데이터 백엔드: {backend}")
        st.dataframe(pd.DataFrame(connector_status()), hide_index=True, use_container_width=True)
        q = st.text_input("문헌 검색 (OpenAlex)", "phytoremediation arsenic Pteris vittata field")
        if st.button("검색", help="무료 공용 한도를 아끼려고 누를 때만 검색합니다."):
            try:
                st.dataframe(pd.DataFrame([{"연도": w["publication_year"], "제목": w["display_name"],
                                             "인용": w["cited_by_count"], "DOI": w.get("doi")}
                                            for w in openalex_search(q)]), hide_index=True, use_container_width=True)
            except Exception as e:
                st.error(f"OpenAlex 호출 실패: {e}")
