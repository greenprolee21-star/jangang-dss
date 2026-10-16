"""장항제련소 재자연화 로드맵 결정을 위한 모니터링–치유 연계 대시보드.

과제 최종 목표: 토양오염 현황 대시보드 + 오염복원 토지이용 구상을 하나의 결정 흐름으로 묶는다.
결정자: 국가습지복원사업 이후 장기 관리계획 담당자 / 결정 단위: 관리 구역
"""
import contextlib
import io
import math

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

from lib.connectors import OPEN_METEO_CREDIT, connector_status, open_meteo_annual_radiation, openalex_search
from lib.db import claim_board, load_plans, load_tables
from lib.mcda import CRITERIA, PRESETS, alternatives_for_zone, rank_stability, topsis
from lib.site3d import DEPTH_SCALE, basemaps, core_blocks, credit_html, deck as site_deck, load_site, zone_slabs
from verify import gate

START_YEAR = 2027      # 재자연화 착수 가정 연도 (목업)
OPEN_LIMIT = 0.25      # 치유 후 위해도가 이 값 이상이면 일반 개방 제한 (목업 규칙)

st.set_page_config(page_title="장항 재자연화 DSS", layout="wide")


@st.cache_data(ttl=300)
def load():
    return (*load_tables(), *load_plans())


zones, alts, standards, backend, scenarios, landuse = load()
cores, refs = load_site()
Z = zones.set_index("zone_id")
SUBS = list(standards["substance"])
STD = dict(zip(standards["substance"], standards["region1_mgkg"]))
LU = landuse.set_index("land_use")


# ---------- 계산 ----------
@st.cache_data
def zone_results(wkey: tuple) -> pd.DataFrame:
    w = dict(wkey)
    rows = []
    for zid, z in Z.iterrows():
        ranked = topsis(alternatives_for_zone(alts, z), w)
        b = ranked.iloc[0]
        after = z["residual_risk"] * (1 - b["risk_reduction"])
        phase = 1 if after < 0.15 else 2 if after < OPEN_LIMIT else 3
        start = START_YEAR + (phase - 1) * 2
        ratios = {s: z[f"{s}_max"] / STD[s] for s in SUBS}
        rows.append({"zone_id": zid, "이름": z["name"], "1순위 공법": f"{b['alt_id']}. {b['name']}", "alt_id": b["alt_id"],
                     "TOPSIS": b["score"], "치유 전 위해도": z["residual_risk"], "치유 후 위해도": after,
                     "단계": phase, "시작": start, "완료": start + int(b["duration_yr"]),
                     "최대 배수": round(max(ratios.values()), 1),
                     "최대 배수 물질": max(ratios, key=ratios.get)})
    return pd.DataFrame(rows).set_index("zone_id")


@st.cache_data
def stability(zone_id: str, wkey: tuple) -> pd.Series:
    return rank_stability(alternatives_for_zone(alts, Z.loc[zone_id]), dict(wkey))


def scenario_table(res: pd.DataFrame) -> pd.DataFrame:
    df = scenarios.merge(zones[["zone_id", "area_ha"]], on="zone_id").merge(landuse, on="land_use")
    df["after"] = df["zone_id"].map(res["치유 후 위해도"])
    df["개방 가능"] = (df["public_access"] == "yes") & (df["after"] < OPEN_LIMIT)
    out = []
    for (sid, name), g in df.groupby(["scenario_id", "scenario"]):
        a = g["area_ha"].sum()
        out.append({"scenario_id": sid, "시나리오": name,
                    "탄소저장(tC)": round((g["area_ha"] * g["carbon_tc_per_ha"]).sum()),
                    "서식지 질(0~1)": round((g["area_ha"] * g["habitat_0to1"]).sum() / a, 2),
                    "유출 저감(%)": round((g["area_ha"] * g["runoff_reduction_pct"]).sum() / a, 1),
                    "유지관리 부담(1~5)": round((g["area_ha"] * g["maintenance_1to5"]).sum() / a, 1),
                    "개방 가능 면적(ha)": round(g.loc[g["개방 가능"], "area_ha"].sum(), 1)})
    return pd.DataFrame(out)


# ---------- 지도 ----------
def rect(lat, lon, half_m):
    dlat = half_m / 111320
    dlon = half_m / (111320 * math.cos(math.radians(lat)))
    return [[lon - dlon, lat - dlat], [lon + dlon, lat - dlat], [lon + dlon, lat + dlat], [lon - dlon, lat + dlat]]


def hex_rgb(h, a=170):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [a]


def ratio_color(r):
    if r <= 1:
        return [46, 125, 50, 170]
    t = min(math.log10(r) / math.log10(30), 1)       # 1배 노랑 → 30배 이상 빨강
    return [int(249 - 51 * t), int(168 - 128 * t), int(37 + 3 * t), 190]


def zone_map(colors: dict, tip: dict, selected: str, height=330):
    df = zones[["zone_id", "name", "lat", "lon", "half_m"]].copy()
    df["polygon"] = [rect(r.lat, r.lon, r.half_m) for r in df.itertuples()]
    df["fill"] = df["zone_id"].map(colors)
    df["tip"] = df["zone_id"].map(tip)
    cols = ["zone_id", "name", "polygon", "fill", "tip"]
    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer("PolygonLayer", df[cols], get_polygon="polygon", get_fill_color="fill",
                          stroked=False, pickable=True),
                pdk.Layer("PolygonLayer", df.loc[df["zone_id"] == selected, cols], get_polygon="polygon",
                          filled=False, stroked=True, get_line_color=[20, 20, 20], line_width_min_pixels=4)],
        initial_view_state=pdk.ViewState(latitude=36.0110, longitude=126.6700, zoom=13.8),
        tooltip={"text": "{zone_id} {name}\n{tip}"},
        map_provider="carto", map_style=pdk.map_styles.CARTO_LIGHT,
    ), height=height)


# ---------- 사이드바: 결정 입력 ----------
def apply_preset():
    for c, v in PRESETS[st.session_state.preset].items():
        st.session_state[f"w_{c}"] = v


if "w_residual_risk" not in st.session_state:
    for c, v in PRESETS["전문가 기본값"].items():
        st.session_state[f"w_{c}"] = v

# 3D 뷰에서 구역이나 코어를 클릭하면 대시보드 전체의 선택 구역을 그 구역으로 바꾼다 (새 클릭일 때만)
picked = (st.session_state.get("site3d") or {}).get("selection", {}).get("objects", {})
picked_obj = next((objs[0] for lid, objs in picked.items() if lid in ("zones", "cores") and objs), None)
if picked_obj and picked_obj.get("zone_id") in Z.index and st.session_state.get("_last_pick") != picked_obj.get("label"):
    st.session_state["zone_sel"] = picked_obj["zone_id"]
    st.session_state["_last_pick"] = picked_obj.get("label")

st.sidebar.header("결정 입력")
zone_id = st.sidebar.selectbox("관리 구역", list(Z.index), key="zone_sel",
                               format_func=lambda z: f"{z} · {Z.loc[z, 'name']}")
scen_id = st.sidebar.selectbox("토지이용 시나리오", sorted(scenarios["scenario_id"].unique()),
                               format_func=lambda s: f"{s} · {scenarios.loc[scenarios.scenario_id == s, 'scenario'].iloc[0]}")
st.sidebar.subheader("평가축 가중치")
st.sidebar.selectbox("관점 프리셋", list(PRESETS), key="preset", on_change=apply_preset,
                     help="주민·재정·탄소중립 관점은 팀이 정한 예시값이며 설문 결과가 아닙니다.")
weights = {c: st.sidebar.slider(label, 0, 50, step=5, key=f"w_{c}") for c, label, _ in CRITERIA}
st.sidebar.caption(f"합계 {sum(weights.values())} (계산 시 100으로 정규화)")
wkey = tuple(sorted(weights.items()))

res = zone_results(wkey)
r = res.loc[zone_id]
z = Z.loc[zone_id]
stab = stability(zone_id, wkey)
plan = scenarios[scenarios.scenario_id == scen_id].set_index("zone_id")
use = plan.loc[zone_id, "land_use"]
scen_name = plan["scenario"].iloc[0]
can_open = LU.loc[use, "public_access"] == "yes" and r["치유 후 위해도"] < OPEN_LIMIT
board = claim_board()

# ---------- 헤더 ----------
st.title("장항제련소 재자연화 로드맵 DSS")
st.caption("결정자: 국가습지복원사업 이후 장기 관리계획 담당자(기관 확인 필요) · "
           "결정: 관리 구역별로 ① 어디를 더 측정하고 ② 어떻게 치유하며 ③ 무엇으로 재자연화할지")
st.warning("구역 위치·농도·위해도·공법 점수·토지이용 계수는 **목업 데이터**입니다. "
           "우려기준만 문헌값이며, 검증 상태는 '검증·데이터' 탭에 있습니다.", icon="⚠️")

n_exceed = int((res["최대 배수"] > 1).sum())
n_real = int((board["적대적"] != "MOCK").sum())
n_conf = int((board["적대적"] == "CONFIRMED").sum())
k1, k2, k3, k4 = st.columns(4)
k1.metric("우려기준 초과 구역", f"{n_exceed} / {len(res)}", help="구역 최고농도가 1지역 우려기준을 넘는 구역 수 (목업 농도)")
k2.metric("1단계 재자연화 가능", f"{int((res['단계'] == 1).sum())}개 구역", help="현재 가중치의 1순위 공법 적용 후 위해도 0.15 미만")
k3.metric(f"{zone_id} 1순위 공법 안정성", f"{stab.iloc[0]:.0%}", help="가중치를 각각 ±20% 흔든 500회 중 같은 공법이 1순위인 비율")
k4.metric("1차 출처로 확인된 수치", f"{n_conf} / {n_real}", help="적대적 검증에서 CONFIRMED 받은 실제 수치 / 목업이 아닌 전체 수치")

t0, t3d, t1, t2, t3, t4 = st.tabs(["결정 요약", "3D 현장 뷰", "① 오염 현황·모니터링", "② 치유 공법",
                                   "③ 토지이용 구상", "검증·데이터"])

# ---------- 3D 현장 뷰 ----------
with t3d:
    st.subheader("3D 현장 뷰 — 실제 지형·위성영상 위의 구역과 시료 코어")
    bms = basemaps()
    c1, c2, c3, c4 = st.columns(4)
    bm = c1.selectbox("배경", list(bms))
    sub3 = c2.selectbox("물질", SUBS, key="sub3d")
    zmode = c3.selectbox("구역 높이", ["우려기준 대비 배수", "치유 후 위해도", "구역 숨기기"])
    exag = c4.slider("지형 과장(배)", 1, 5, 3)
    show_cores = st.toggle("시료 코어 표시", value=True)

    ratio3 = (Z[f"{sub3}_max"] / STD[sub3]).round(1)
    if zmode == "치유 후 위해도":
        heights = {k: v * 300 for k, v in res["치유 후 위해도"].items()}
        fills = {k: ratio_color(1 + v * 40) for k, v in res["치유 후 위해도"].items()}
        labels = {k: f"{k} {Z.loc[k, 'name']} · 치유 후 위해도 {v:.2f} (목업)" for k, v in res["치유 후 위해도"].items()}
    else:
        heights = {k: v * 12 for k, v in ratio3.items()}
        fills = {k: ratio_color(v) for k, v in ratio3.items()}
        labels = {k: f"{k} {Z.loc[k, 'name']} · {sub3} 최고 {Z.loc[k, f'{sub3}_max']:g} mg/kg, 기준 {v}배 (목업)"
                  for k, v in ratio3.items()}
    fills = {k: (v[:3] + [235] if k == zone_id else v[:3] + [120]) for k, v in fills.items()}
    zdf = zone_slabs(zones, heights, exag, fills, labels)
    cdf = core_blocks(cores, sub3, STD[sub3], exag, ratio_color)

    event = st.pydeck_chart(site_deck(bms[bm][0], exag, zdf, cdf, refs, show_zones=zmode != "구역 숨기기",
                                      show_cores=show_cores),
                            on_select="rerun", selection_mode="single-object", key="site3d", height=560)
    st.markdown(credit_html(bms[bm][1]), unsafe_allow_html=True)
    st.caption(f"드래그: 이동 · 우클릭(또는 Ctrl) 드래그: 회전·기울기 · 휠: 확대 · 코어 기둥을 클릭하면 아래 단면과 사이드바 구역이 "
               f"바뀝니다 (코어 표시를 끄면 구역 블록을 클릭). 코어 기둥은 깊이 1 m를 높이 {DEPTH_SCALE} m로 과장했고 표층이 맨 위입니다. "
               f"지형·위성영상과 흰 선(송림산림욕장)·회색 기둥(전망산)만 실제이고, 구역·코어·농도는 목업입니다.")

    objs = (event.selection.get("objects", {}) if event else {}) or {}
    core_pick = (objs.get("cores") or [None])[0]
    zone_cores = list(cores.loc[cores["zone_id"] == zone_id, "core_id"].unique())
    if core_pick and core_pick["core_id"] in zone_cores and st.session_state.get("_last_core") != core_pick["label"]:
        st.session_state["core_sel"] = core_pick["core_id"]
        st.session_state["_last_core"] = core_pick["label"]
    if st.session_state.get("core_sel") not in zone_cores:
        st.session_state["core_sel"] = zone_cores[0]
    core_id = st.selectbox(f"{zone_id} 시료 코어 (3D에서 기둥을 클릭해도 바뀜)", zone_cores, key="core_sel")
    prof = cores[cores["core_id"] == core_id].copy()
    st.markdown(f"**시료 코어 {core_id}** (목업)")
    left, right = st.columns([3, 2])
    long = prof.melt(id_vars=["depth_top_m", "depth_bottom_m"], value_vars=[f"{s}_mgkg" for s in SUBS],
                     var_name="물질", value_name="농도")
    long["물질"] = long["물질"].str.replace("_mgkg", "")
    long["기준 대비 배수"] = [v / STD[s] for s, v in zip(long["물질"], long["농도"])]
    long["깊이(m)"] = (long["depth_top_m"] + long["depth_bottom_m"]) / 2
    with left:
        base = alt.Chart(long).encode(
            x=alt.X("기준 대비 배수:Q", scale=alt.Scale(type="log"), title="1지역 우려기준 대비 배수 (로그)"),
            y=alt.Y("깊이(m):Q", scale=alt.Scale(reverse=True, domain=[0, 2])),
            color=alt.Color("물질:N"), tooltip=["물질", "농도", alt.Tooltip("기준 대비 배수:Q", format=".1f"), "깊이(m)"])
        rule = alt.Chart(pd.DataFrame({"x": [1]})).mark_rule(color="#c62828", strokeDash=[4, 3]).encode(x="x:Q")
        st.altair_chart((base.mark_line(point=True) + rule).properties(height=230), use_container_width=True)
        st.caption("빨간 점선 = 우려기준(1배). 오른쪽일수록 초과가 큽니다.")
    with right:
        tbl = prof[["depth_top_m", "depth_bottom_m"] + [f"{s}_mgkg" for s in SUBS]].copy()
        tbl.insert(0, "깊이", [f"{t:g}–{b:g} m" for t, b in zip(tbl.pop("depth_top_m"), tbl.pop("depth_bottom_m"))])
        tbl.columns = ["깊이"] + [f"{s} (mg/kg)" for s in SUBS]
        st.dataframe(tbl, hide_index=True, use_container_width=True)
        exceed = [s for s in SUBS if (prof[f"{s}_mgkg"] > STD[s]).any()]
        deepest = {s: prof.loc[prof[f"{s}_mgkg"] > STD[s], "depth_bottom_m"].max() for s in exceed}
        st.markdown("초과 물질: " + (", ".join(f"**{s}** ({deepest[s]:g} m까지)" for s in exceed) if exceed else "없음"))

# ---------- 결정 요약 ----------
with t0:
    left, right = st.columns([3, 2])
    with left:
        st.subheader(f"{zone_id} {z['name']}")
        st.markdown(
            f"현재 가중치에서는 **{r['1순위 공법']}**로 치유한 뒤, "
            f"**{r['단계']}단계** ({r['시작']}–{r['완료']}년)에 **{use}** ({scen_name})로 재자연화하는 안이 가장 적합합니다.")
        c1, c2, c3 = st.columns(3)
        c1.metric("최고 우려기준 대비", f"{r['최대 배수']}배", r["최대 배수 물질"], delta_color="off")
        c2.metric("위해도 (치유 전→후)", f"{r['치유 후 위해도']:.3f}", f"{r['치유 후 위해도'] - r['치유 전 위해도']:+.3f}",
                  delta_color="inverse")
        c3.metric("일반 개방", "가능" if can_open else "제한",
                  "위해도·용도 기준 충족" if can_open else ("용도상 비개방" if LU.loc[use, "public_access"] != "yes"
                                                    else f"치유 후 위해도 {OPEN_LIMIT} 이상"), delta_color="off")
        st.markdown("**판단을 흔들 수 있는 것**")
        st.markdown(
            f"- 가중치 ±20% 변화에서 1순위 유지 비율 **{stab.iloc[0]:.0%}**. "
            + ("순위가 안정적입니다." if stab.iloc[0] >= 0.8 else "가중치 합의가 결과를 바꿀 수 있습니다.")
            + f"\n- 이 구역 시료 **{int(z['n_samples'])}개**, 불확실성 **{z['uncertainty']:.2f}**. "
            + ("추가 조사 전 확정을 미루는 편이 안전합니다." if z["uncertainty"] >= 0.6 else "")
            + f"\n- 실제 수치 {n_real}건 중 1차 출처 확인 {n_conf}건. 판정별: "
            + ", ".join(f"{k} {v}건" for k, v in board.loc[board["적대적"] != "MOCK", "적대적"].value_counts().items())
            + ". 나머지 값은 목업입니다.")
    with right:
        st.markdown("**공법별 1순위 비율** (가중치 ±20%, 500회)")
        sdf = stab.rename_axis("대안").reset_index()
        sdf["이름"] = sdf["대안"].map(dict(zip(alts["alt_id"], alts["name"])))
        st.altair_chart(alt.Chart(sdf).mark_bar().encode(
            x=alt.X("1순위 비율:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
            y=alt.Y("이름:N", sort="-x", title=None),
            color=alt.condition(alt.datum["대안"] == stab.index[0], alt.value("#2e7d32"), alt.value("#9e9e9e")),
            tooltip=["대안", "이름", alt.Tooltip("1순위 비율:Q", format=".0%")]).properties(height=180),
            use_container_width=True)
    st.markdown("**전체 구역 로드맵**")
    st.dataframe(res.reset_index()[["zone_id", "이름", "최대 배수", "1순위 공법", "치유 후 위해도", "단계", "시작", "완료"]]
                 .assign(용도=lambda d: d["zone_id"].map(plan["land_use"]),
                         **{"치유 후 위해도": lambda d: d["치유 후 위해도"].round(2)})
                 .rename(columns={"zone_id": "구역"}), hide_index=True, use_container_width=True)

# ---------- ① 오염 현황 ----------
with t1:
    st.subheader("토양오염 현황")
    sub = st.radio("물질", SUBS + ["최대값"], horizontal=True)
    if sub == "최대값":
        ratio = res["최대 배수"]
    else:
        ratio = (Z[f"{sub}_max"] / STD[sub]).round(1)
    zone_map({k: ratio_color(v) for k, v in ratio.items()},
             {k: f"{sub} 우려기준 대비 {v}배 (목업)" for k, v in ratio.items()}, zone_id)
    st.caption("색: 1지역 우려기준 대비 배수 · 초록 기준 이하, 노랑→빨강 1배→30배 이상 · 농도는 목업 · "
               "배경지도 © OpenStreetMap contributors, © CARTO")
    tbl = pd.DataFrame({"구역": Z.index, "이름": Z["name"]})
    for s in SUBS:
        tbl[f"{s} (mg/kg)"] = Z[f"{s}_max"].values
        tbl[f"{s} 배수"] = (Z[f"{s}_max"] / STD[s]).round(1).values
    st.dataframe(tbl, hide_index=True, use_container_width=True)

    st.subheader("다음에 어디를 측정할까")
    mon = zones[["zone_id", "name", "n_samples", "uncertainty", "residual_risk"]].copy()
    mon["조사 우선도"] = (mon["uncertainty"] * mon["residual_risk"]).round(3)
    mon = mon.sort_values("조사 우선도", ascending=False)
    top = mon.head(2)
    st.success(f"다음 조사 추천: **{', '.join(top['zone_id'] + ' ' + top['name'])}**")
    st.dataframe(mon.rename(columns={"zone_id": "구역", "name": "이름", "n_samples": "시료 수",
                                     "uncertainty": "불확실성", "residual_risk": "잔류 위해도"}),
                 hide_index=True, use_container_width=True)
    st.caption("조사 우선도 = 불확실성 × 잔류 위해도 (v0 규칙). 실데이터 연결 후 Kriging/GPR 예측분산과 LOOCV로 교체.")

# ---------- ② 치유 공법 ----------
with t2:
    st.subheader(f"{zone_id} {z['name']}: 어떤 방식으로 치유할까")
    ranked = topsis(alternatives_for_zone(alts, z), weights)
    if z["land_cover"] == "forest":
        st.info("숲 구역이라 대안 E(피복 + 태양광)는 제외했습니다.")
    show = ranked[["rank", "alt_id", "name", "score", "owner"] + [c for c, _, _ in CRITERIA]].copy()
    show["residual_risk"] = show["residual_risk"].round(2)
    show["1순위 비율(±20%)"] = show["alt_id"].map(stab).fillna(0).map("{:.0%}".format)
    show = show.rename(columns={"rank": "순위", "alt_id": "대안", "name": "이름", "score": "점수", "owner": "담당",
                                **{c: label for c, label, _ in CRITERIA}})
    st.dataframe(show, hide_index=True, use_container_width=True)
    st.caption("대안 평가축 값은 목업입니다. 잔류 위해도 = 구역 위해도 × (1 − 대안별 저감률).")

    st.markdown("**기준 병렬 표시** — 어느 기준을 따를지는 결정자가 판단합니다.")
    std = standards.copy()
    std["구역 최고농도(목업, mg/kg)"] = [z[f"{s}_max"] for s in std["substance"]]
    std["우려기준 대비 배수"] = (std["구역 최고농도(목업, mg/kg)"] / std["region1_mgkg"]).round(1)
    std["위해성 기준"] = "위해성평가 결과 연결 예정"
    std = std.rename(columns={"substance": "물질", "region1_mgkg": "1지역 우려기준(mg/kg)", "verdict": "검증 판정",
                              "source": "기준 출처"})
    st.dataframe(std[["물질", "구역 최고농도(목업, mg/kg)", "1지역 우려기준(mg/kg)", "우려기준 대비 배수",
                      "검증 판정", "위해성 기준", "기준 출처"]], hide_index=True, use_container_width=True)

    with st.expander("대안 E 참고: 태양광 발전량 (Open-Meteo 실데이터 + 가정값)"):
        try:
            rad = open_meteo_annual_radiation()
            eff, pr, cover = 0.20, 0.80, 0.40
            st.metric(f"{rad['year']}년 수평면 일사량 (Open-Meteo)", f"{rad['kwh_m2']:,} kWh/m²")
            st.metric("추정 발전량", f"{rad['kwh_m2'] * 10000 * cover * eff * pr / 1000:,.0f} MWh/ha·년")
            st.caption(f"가정값(학생 3 검증 필요): 모듈 효율 {eff}, 성능비 {pr}, 패널 피복률 {cover}.")
            st.markdown(OPEN_METEO_CREDIT, unsafe_allow_html=True)
        except Exception as e:
            st.error(f"Open-Meteo 호출 실패: {e}")

# ---------- ③ 토지이용 구상 ----------
with t3:
    st.subheader(f"오염복원 토지이용 구상 — {scen_id} {scen_name}")
    left, right = st.columns([3, 2])
    with left:
        zone_map({k: hex_rgb(LU.loc[v, "color"]) for k, v in plan["land_use"].items()},
                 {k: f"{v} · 치유 후 위해도 {res.loc[k, '치유 후 위해도']:.2f}" for k, v in plan["land_use"].items()},
                 zone_id, height=300)
    with right:
        legend = plan.reset_index()[["zone_id", "land_use"]].rename(columns={"zone_id": "구역", "land_use": "용도"})
        legend["단계"] = legend["구역"].map(res["단계"])
        legend["개방"] = [("가능" if LU.loc[u, "public_access"] == "yes" and res.loc[k, "치유 후 위해도"] < OPEN_LIMIT
                         else "제한") for k, u in zip(legend["구역"], legend["용도"])]
        st.dataframe(legend, hide_index=True, use_container_width=True)
        st.caption("색은 용도 · 개방은 용도와 치유 후 위해도(0.25 미만)로 판정 (목업 규칙)")

    st.markdown("**시나리오 비교** (생태계서비스 계수는 목업, InVEST로 교체 예정)")
    sc = scenario_table(res)
    st.dataframe(sc.drop(columns="scenario_id"), hide_index=True, use_container_width=True)
    long = sc.melt(id_vars=["scenario_id", "시나리오"], var_name="지표", value_name="값")
    long["상대값"] = long.groupby("지표")["값"].transform(lambda s: s / s.max() if s.max() else s)
    st.altair_chart(alt.Chart(long).mark_bar().encode(
        x=alt.X("상대값:Q", title="시나리오 중 최댓값 대비", axis=alt.Axis(format="%")),
        y=alt.Y("지표:N", title=None, axis=alt.Axis(labelLimit=200)),
        yOffset="scenario_id:N",
        color=alt.Color("scenario_id:N", title="시나리오",
                        scale=alt.Scale(domain=sorted(sc["scenario_id"]),
                                        range=["#2e7d32" if s == scen_id else c for s, c in
                                               zip(sorted(sc["scenario_id"]), ["#9e9e9e", "#bdbdbd", "#757575"])])),
        tooltip=["시나리오", "지표", "값"]).properties(height=330), use_container_width=True)
    st.caption("유지관리 부담은 낮을수록 좋습니다. 나머지 지표는 높을수록 좋습니다.")

    st.markdown("**재자연화 로드맵**")
    road = res.reset_index().assign(용도=lambda d: d["zone_id"].map(plan["land_use"]),
                                    **{"치유 후 위해도": lambda d: d["치유 후 위해도"].round(2)},
                                    단계=lambda d: d["단계"].map(lambda p: f"{p}단계"))
    st.altair_chart(alt.Chart(road).mark_bar(height=16).encode(
        x=alt.X("시작:Q", scale=alt.Scale(zero=False), axis=alt.Axis(format="d", title="연도")), x2="완료:Q",
        y=alt.Y("zone_id:N", sort=list(road.sort_values(["단계", "치유 후 위해도"])["zone_id"]), title=None),
        color=alt.Color("단계:N", scale=alt.Scale(range=["#2e7d32", "#f9a825", "#c62828"])),
        tooltip=["zone_id", "이름", "1순위 공법", "용도", "치유 후 위해도", "시작", "완료"]).properties(height=220),
        use_container_width=True)

# ---------- 검증·데이터 ----------
with t4:
    st.subheader("이 화면의 수치는 얼마나 믿을 수 있나")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        gate_ok = gate.run(strict=False) == 0
    st.markdown(f"검증 게이트: **{'PASS' if gate_ok else 'FAIL'}** · {buf.getvalue().strip().splitlines()[-1]}")
    st.dataframe(board, hide_index=True, use_container_width=True)
    st.caption("CONFIRMED 1차 출처 확인 · NEEDS_PRIMARY 2차 출처만 · REFUTED 반박됨 · MOCK 목업. 절차: docs/VERIFICATION.md")

    st.markdown("**성과지표 (자료 B 평가기준)**")
    st.dataframe(pd.DataFrame([
        {"지표": "보간 정확도", "산정": "LOOCV RMSE", "현재": "실데이터 대기 (8주차~)"},
        {"지표": "정화체적 추정 오차", "산정": "실제 정화량 대비 %", "현재": "실데이터 대기"},
        {"지표": "공법 순위 안정성", "산정": "가중치 ±20% 민감도", "현재": f"{zone_id} {stab.iloc[0]:.0%} (목업 점수 기준)"},
        {"지표": "시나리오 설득력", "산정": "전문가·시민 평가", "현재": "10주차 갤러리 워크에서 평가"},
        {"지표": "데이터 재현성", "산정": "검증 게이트·CI", "현재": "PASS" if gate_ok else "FAIL"},
    ]), hide_index=True, use_container_width=True)

    st.markdown("**연결된 데이터**")
    st.info(f"데이터 백엔드: **{backend}**")
    st.dataframe(pd.DataFrame(connector_status()), hide_index=True, use_container_width=True)
    q = st.text_input("문헌 검색 (OpenAlex)", "phytoremediation biochar heavy metal smelter soil")
    if q:
        try:
            st.dataframe(pd.DataFrame([{"연도": w["publication_year"], "제목": w["display_name"],
                                         "인용": w["cited_by_count"], "DOI": w.get("doi")} for w in openalex_search(q)]),
                         hide_index=True, use_container_width=True)
        except Exception as e:
            st.error(f"OpenAlex 호출 실패: {e}")
