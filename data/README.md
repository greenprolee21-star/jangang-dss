# 데이터 출처와 상태

| 파일 | 내용 | 상태 |
| --- | --- | --- |
| `mock_zones.csv` | 관리 구역 6개의 위치·위해도·불확실성·농도 | **전부 목업.** 이름은 실제 지명과 섞이지 않게 '목업 구역 1~6'으로 둔다. 실제 전망산·송림산림욕장 주변 육지에 임의로 둔 사각형이며 실제 관리 경계가 아님. 농도도 임의값. 지면 표고(`ground_m`)만 실측 |
| `mock_alternatives.csv` | 대안 A~E의 평가축 값 | **전부 목업.** 근거 없음. 9주차 이후 문헌·계산값으로 교체 |
| `mock_scenarios.csv` | 시나리오 3개(S1 습지·생태숲 연계형, S2 산업유산 보존형, S3 탄소흡수원·에너지 혼합형)의 구역별 용도 | **전부 목업.** 학생 4가 구상안으로 교체 |
| `mock_landuse.csv` | 용도별 탄소저장·서식지 질·유출 저감·유지관리 계수 | **전부 목업.** InVEST 결과로 교체 예정 |
| `mock_boreholes.csv` | 시료 코어 16개 × 깊이 3구간 농도 | **농도·위치 목업.** 지면 표고(`ground_m`)만 AWS Terrain Tiles 실측값. `scripts/make_site_data.py`로 생성 |
| `reference_features.geojson` | 전망산(구 제련소 굴뚝) 위치, 장항송림산림욕장 경계 | **실제 위치** (OpenStreetMap, ODbL). 굴뚝은 2026-11-20에 OSM 봉우리 점에서 굴뚝 구조물(man_made=chimney)로 수정 |
| `mock_samples.csv` | 표층 시료 80점 (As·Cd·Pb·Cu) | **가상 (보정).** 굴뚝(전망산) 거리 감쇠 + 북서풍 풍하 방향 강화 가정으로 생성하고, 반경 1.5 km 비소 평균·최댓값을 실제 표토 조사(양경 외 2014 Table 2, 0~15 cm 96점: 평균 42.7, 최대 169.8 mg/kg)에 맞췄다. 공간 분포 모양은 가정이다 |
| `v2/janghang_measured_as.csv` | 장항 실측 14점 비소 (우상덕 외 2010 8점, 안진성 외 2017 6점) | **값 실측** (논문 표). 위치는 논문 지점도의 픽셀을 기준점 여러 개(`figure_gcps.csv`)로 맞춘 근사 (수십 m~100 m 오차) |
| `v2/energy_params.csv`, `v2/energy_tariff.csv` | 에너지·탄소·전기요금 계수 (세척 전력 원단위, 장비별 시간당 경유, 배출계수, 한전 산업용(을) 고압A 선택Ⅱ 계절·시간대 요금) | `status`로 sourced·derived·assumption 구분. 근거는 docs/DATA_PROVENANCE.md 7.4절 |
| `v2/fleet_params.csv` | 계획 간 차액 계수 (표준품셈 기계가격·손료계수·연간표준가동시간 → 집행기준 제73조⑤ 유휴비, 덤프 왕복, 세척 플랜트 임대료, 제73조① 간접노무 인원·임금) | 장비 가격·계수는 표준품셈 [출처 확인], 플랜트 임대료·간접노무·반출 거리는 가정 |
| `v2/depth_references.csv` | 장항 공식 오염면적·오염토량 (매입·비매입·합계, 2009 종합대책 반경 4 km) → 정화 깊이 기본값(토량 ÷ 면적, 코드 계산) | **값 공식 자료** [출처 확인] (한국환경공단 2017, 환경부 2012). claims `V2-DEPTH-*` |
| `v2/plan2012_as_class.npz` | 2012 정화계획 고시 오염분포도의 필지별 비소 범주를 10 m 분석 격자로 옮긴 것 (−1 지도 밖, 0 색 없음, 1 우려 초과, 2 대책 초과) | **디지타이징.** 2008~09 정밀조사(1N 염산법) 범주라 값으로 쓰지 않고 순서 검증에만 씀. `scripts/digitize_plan2012.py`가 원본 이미지(저장소 밖)에서 만듦 |
| `v2/figure_gcps.csv` | 논문 지점도 기준점 (그림 픽셀 ↔ 굴뚝 기준 동·북 m): 우상덕 2010 4개, 안진성 2017 5개 | 실제 좌표는 OSM 굴뚝·해안선·도로 노드, DEM 언덕 정상, 논문 캡션 좌표. 그림 픽셀은 확대해 눈으로 읽음(±3~4 px). `lib/plume.py`가 닮음 변환을 맞춰 14점 위치를 계산 |
| `v2/janghang_yang2014_as.csv` | 장항 매입구역 표토 96점 비소 (양경 외 2014, 6개 구역 OU1~6) | **값은 그림 판독** (Fig.3 막대, 논문 통계로 검산). 위치는 Fig.1 구역 중심 (구역 안 개별 위치 미상) |
| `v2/landcover_grid.npz` | 분석 격자 칸별 토지피복 분류 (숲 비율 계산용) | **실제** ESA WorldCover 2021 (CC BY 4.0). `scripts/fetch_landcover.py`로 생성 |
| `v2/plume_params.csv` | 추정 지도 계수 (거리 감소·바람·베리오그램, 장항 수준·숲 계수)와 검증 결과 | **계산값.** 타코마 ASARCO 실측과 장항 실측 110점으로 `scripts/fit_plume.py`가 맞춤. 타코마 원자료는 `data/external/`(커밋 안 함) |
| `v2/janghang_sources.geojson` | 구 장항제련소 배출원 후보 (굴뚝, 공장 핵심부, 원광 하역·야적장, 슬래그 후보) | **판독 추정.** 국토지리정보원 국토정보맵 항공사진(1954·1984·1989·2025)에서 굴뚝 기준 방위·거리로 읽음. 오차 ±50 m 이상. 공식 배치도 아님 |
| `v2/area_compare.csv` | 추정 지도 기준 초과 면적 vs 장항 공식 오염면적(ME2012·KECO2017·2012 오염분포도)을 같은 범위·피복·기준으로 맞춘 비교, 내재 문턱, 차이 분해 | **계산값 (진단용).** `scripts/compare_area_official.py`. 해설은 `docs/evidence_audit/area_compare.md`. 옛 1N HCl 기준값은 [미확인] 조건부 |
| `v2/source_model_compare.csv`, `v2/source_params.csv` | 시설별 배출원 모형 비교 결과와 지도용 계수 | **계산값.** `scripts/fit_sources.py`가 장항 실측 110점 묶음 교차검증으로 계산 |
| `v2/wind_rose.csv` | 타코마·장항 바람이 불어 가는 방향별 상대 빈도 (10° 간격) | **실제** ERA5 재분석 1976~1985 (Open-Meteo, CC BY 4.0) |
| `v2/rain_daily_janghang.csv` | 장항 일강수·일최저기온 1995~2024 (공정 시뮬레이션의 날씨) | **실제** ERA5 재분석 (Open-Meteo, CC BY 4.0). `scripts/fetch_weather.py`로 생성. 지점 관측이 아니라 약 25 km 격자값 |
| `v2/process_params.csv` | 공정 시뮬레이션 계수 (굴착 속도, 야적장·반출 대기장 용량, 강우 중단 기준, 되메움·식재 기간, 안정화 양생·시험 기간·합격선·재처리 한도, 식물정화 식재 기간·식재 조 능력, 식생 정착 기간 등) | `status`가 `assumption`인 값이 대부분. 근거는 docs/DATA_PROVENANCE.md 7.4절 |
| `dem_grid.npz` | 10 m 지형 표고 격자 | **실제.** AWS Terrain Tiles (USGS SRTM·GMTED2010, NOAA ETOPO1) |
| `model_params.csv` | 치유·에너지 모형 계수 | `status`가 `sourced`면 출처 확인, `assumption`이면 가정 |
| `standards.csv` | 토양오염우려기준 1지역 | 자료 B(한국종합기술 발표자료) 24쪽에서 옮김. 적대적 검증 결과 NEEDS_PRIMARY: 법령 원문 적재 후 재검증 필요 |

8주차에 실데이터 2종으로 교체할 때 이 표를 함께 갱신한다.
