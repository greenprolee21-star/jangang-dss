"""장항제련소 재자연화 로드맵 결정을 위한 모니터링–치유 연계 대시보드 (v0, 목업 데이터)."""
import math

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

from lib.connectors import SITE_LAT, SITE_LON, connector_status, open_meteo_annual_radiation, openalex_search
from lib.db import load_tables
from lib.mcda import CRITERIA, alternatives_for_zone, topsis

START_YEAR = 2027  # 재자연화 착수 가정 연도 (목업)

st.set_page_config(page_title="장항 재자연화 DSS v0", layout="wide")


@st.cache_data(ttl=300)
def load():
    return load_tables()


zones, alts, standards, backend = load()


def rect(lat, lon, half_m):
    dlat = half_m / 111320
    dlon = half_m / (111320 * math.cos(math.radians(lat)))
    return [[lon - dlon, lat - dlat], [lon + dlon, lat - dlat], [lon + dlon, lat + dlat], [lon - dlon, lat + dlat]]


def risk_color(r):
    return [int(60 + 195 * r), int(170 - 140 * r), 80, 150]


# ---- 사이드바: 결정자 입력 ----
st.sidebar.header("결정 입력")
zone_id = st.sidebar.selectbox(
    "관리 구역", zones["zone_id"], format_func=lambda z: f"{z} · {zones.set_index('zone_id').loc[z, 'name']}")
zone = zones.set_index("zone_id").loc[zone_id]

st.sidebar.subheader("평가축 가중치")
defaults = {"residual_risk": 25, "cost_100m_krw_per_ha": 15, "duration_yr": 10, "carbon_tco2e_per_ha": 15,
            "ecology_1to5": 15, "resource_1to5": 10, "acceptance_1to5": 10}
weights = {c: st.sidebar.slider(label, 0, 50, defaults[c], 5) for c, label, _ in CRITERIA}
st.sidebar.caption(f"합계 {sum(weights.values())} (계산 시 100으로 정규화)")

# ---- 헤더 ----
st.title("장항제련소 재자연화 로드맵 DSS")
st.caption("모니터링 → 치유 → 재자연화 · 결정자: 국가습지복원사업 이후 장기 관리계획 담당자(기관 확인 필요)")
st.warning("v0: 구역 위치·농도·위해도·대안 값은 모두 **목업 데이터**입니다. 실제 경계와 측정값이 아닙니다.", icon="⚠️")

# ---- 지도 ----
zones["polygon"] = [rect(r.lat, r.lon, r.half_m) for r in zones.itertuples()]
zones["fill"] = [risk_color(r) for r in zones["residual_risk"]]
map_cols = ["zone_id", "name", "residual_risk", "uncertainty", "polygon", "fill"]
st.pydeck_chart(pdk.Deck(
    layers=[pdk.Layer("PolygonLayer", zones[map_cols], get_polygon="polygon", get_fill_color="fill",
                      stroked=False, pickable=True),
            pdk.Layer("PolygonLayer", zones.loc[zones["zone_id"] == zone_id, map_cols], get_polygon="polygon",
                      filled=False, stroked=True, get_line_color=[20, 20, 20], line_width_min_pixels=4)],
    initial_view_state=pdk.ViewState(latitude=SITE_LAT - 0.001, longitude=SITE_LON + 0.009, zoom=12.6),
    tooltip={"text": "{zone_id} {name}\n잔류 위해도(목업) {residual_risk}\n불확실성(목업) {uncertainty}"},
    map_provider="carto",
    map_style=pdk.map_styles.CARTO_LIGHT,
), height=360)
st.caption("색: 잔류 위해도(목업, 빨강일수록 높음) · 굵은 테두리: 선택 구역 · 배경지도 © OpenStreetMap contributors, © CARTO")

tab1, tab2, tab3, tab4 = st.tabs(["① 모니터링", "② 치유", "③ 재자연화", "데이터 출처"])

# ---- ① 모니터링 ----
with tab1:
    st.subheader("다음에 어디를 측정할까")
    mon = zones[["zone_id", "name", "n_samples", "uncertainty", "residual_risk"]].copy()
    mon["조사 우선도"] = (mon["uncertainty"] * mon["residual_risk"]).round(3)
    mon = mon.sort_values("조사 우선도", ascending=False)
    top = mon.head(2)
    st.success(f"다음 조사 추천: **{', '.join(top['zone_id'] + ' ' + top['name'])}** "
               "(불확실성이 크고 위해도도 높은 구역)")
    st.dataframe(mon.rename(columns={"zone_id": "구역", "name": "이름", "n_samples": "시료 수",
                                     "uncertainty": "불확실성", "residual_risk": "잔류 위해도"}),
                 hide_index=True, use_container_width=True)
    st.caption("조사 우선도 = 불확실성 × 잔류 위해도 (v0 단순 규칙). 실데이터 연결 후 Kriging/GPR 예측분산으로 교체 예정.")

# ---- ② 치유 ----
with tab2:
    st.subheader(f"{zone_id} {zone['name']}: 어떤 방식으로 치유할까")
    ranked = topsis(alternatives_for_zone(alts, zone), weights)
    best = ranked.iloc[0]
    st.success(f"현재 가중치 기준 1순위: **{best['alt_id']}. {best['name']}** (TOPSIS 점수 {best['score']})")
    if zone["land_cover"] == "forest":
        st.info("숲 구역이라 대안 E(피복 + 태양광)는 제외했습니다.")
    show = ranked[["rank", "alt_id", "name", "score", "owner"] + [c for c, _, _ in CRITERIA]].copy()
    show["residual_risk"] = show["residual_risk"].round(2)
    show = show.rename(columns={"rank": "순위", "alt_id": "대안", "name": "이름", "score": "점수", "owner": "담당",
                                **{c: label for c, label, _ in CRITERIA}})
    st.dataframe(show, hide_index=True, use_container_width=True)
    st.caption("대안 값은 목업입니다. 잔류 위해도 = 구역 위해도 × (1 − 대안별 저감률).")

    st.markdown("**기준 병렬 표시** — 어느 기준을 따를지는 결정자가 판단합니다.")
    std = standards.copy()
    std["구역 최고농도(목업, mg/kg)"] = [zone[f"{s}_max"] for s in std["substance"]]
    std["우려기준 대비 배수"] = (std["구역 최고농도(목업, mg/kg)"] / std["region1_mgkg"]).round(1)
    std["위해성 기준"] = "위해성평가 결과 연결 예정"
    std = std.rename(columns={"substance": "물질", "region1_mgkg": "1지역 우려기준(mg/kg)",
                              "source": "기준 출처", "verdict": "검증 판정"})
    st.dataframe(std[["물질", "구역 최고농도(목업, mg/kg)", "1지역 우려기준(mg/kg)", "우려기준 대비 배수",
                      "위해성 기준", "검증 판정", "기준 출처"]],
                 hide_index=True, use_container_width=True)
    st.caption("검증 판정: CONFIRMED 1차 출처 확인 · NEEDS_PRIMARY 2차 출처만 확인 · REFUTED 반박됨 · 미검증. "
               "절차는 docs/VERIFICATION.md")

    if (alts["alt_id"] == "E").any():
        with st.expander("대안 E 참고: 태양광 발전량 (Open-Meteo 실데이터 + 가정값)"):
            try:
                rad = open_meteo_annual_radiation()
                eff, pr, cover = 0.20, 0.80, 0.40
                mwh_ha = rad["kwh_m2"] * 10000 * cover * eff * pr / 1000
                st.metric(f"{rad['year']}년 수평면 일사량 (Open-Meteo)", f"{rad['kwh_m2']:,} kWh/m²")
                st.metric("추정 발전량", f"{mwh_ha:,.0f} MWh/ha·년")
                st.caption(f"가정값(학생 3 검증 필요): 모듈 효율 {eff}, 성능비 {pr}, 패널 피복률 {cover}. "
                           f"일사량은 {rad['days']}일 합계, 기준점 {SITE_LAT}, {SITE_LON}.")
            except Exception as e:
                st.error(f"Open-Meteo 호출 실패: {e}")

# ---- ③ 재자연화 ----
with tab3:
    st.subheader("어느 구역부터 자연으로 돌려보낼까")
    rows = []
    for _, z in zones.set_index("zone_id").iterrows():
        r = topsis(alternatives_for_zone(alts, z), weights).iloc[0]
        after = z["residual_risk"] * (1 - r["risk_reduction"])
        phase = 1 if after < 0.15 else 2 if after < 0.25 else 3
        start = START_YEAR + (phase - 1) * 2
        rows.append({"구역": z.name, "이름": z["name"], "1순위 대안": f"{r['alt_id']}. {r['name']}",
                     "치유 후 위해도": round(after, 2), "단계": f"{phase}단계",
                     "시작": start, "완료": start + int(r["duration_yr"])})
    road = pd.DataFrame(rows).sort_values(["단계", "치유 후 위해도"])
    chart = alt.Chart(road).mark_bar(height=18).encode(
        x=alt.X("시작:Q", scale=alt.Scale(zero=False), axis=alt.Axis(format="d", title="연도")),
        x2="완료:Q",
        y=alt.Y("구역:N", sort=list(road["구역"]), title=None),
        color=alt.Color("단계:N", scale=alt.Scale(range=["#2e7d32", "#f9a825", "#c62828"])),
        tooltip=["구역", "이름", "1순위 대안", "치유 후 위해도", "시작", "완료"],
    ).properties(height=240)
    st.altair_chart(chart, use_container_width=True)
    st.dataframe(road, hide_index=True, use_container_width=True)
    st.caption(f"단계 규칙(v0 목업): 치유 후 위해도 0.15 미만 1단계, 0.25 미만 2단계, 그 외 3단계. "
               f"1단계 {START_YEAR}년 착수, 단계마다 2년씩 늦춤. 가중치를 바꾸면 1순위 대안과 순서가 바뀝니다.")

# ---- 데이터 출처 ----
with tab4:
    st.subheader("연결된 데이터")
    st.info(f"데이터 백엔드: **{backend}**")
    st.dataframe(pd.DataFrame(connector_status()), hide_index=True, use_container_width=True)
    st.caption("키는 .streamlit/secrets.toml(로컬) 또는 Streamlit Cloud Secrets에만 넣습니다. 저장소 커밋 금지.")
    st.markdown("**문헌 검색 (OpenAlex)**")
    q = st.text_input("검색어", "phytoremediation biochar heavy metal smelter soil")
    if q:
        try:
            res = openalex_search(q)
            st.dataframe(pd.DataFrame([{"연도": w["publication_year"], "제목": w["display_name"],
                                         "인용": w["cited_by_count"], "DOI": w.get("doi")} for w in res]),
                         hide_index=True, use_container_width=True)
        except Exception as e:
            st.error(f"OpenAlex 호출 실패: {e}")
