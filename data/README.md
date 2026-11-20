# 데이터 출처와 상태

| 파일 | 내용 | 상태 |
| --- | --- | --- |
| `mock_zones.csv` | 관리 구역 6개의 위치·위해도·불확실성·농도 | **전부 목업.** 이름은 실제 지명과 섞이지 않게 '목업 구역 1~6'으로 둔다. 실제 전망산·송림산림욕장 주변 육지에 임의로 둔 사각형이며 실제 관리 경계가 아님. 농도도 임의값. 지면 표고(`ground_m`)만 실측 |
| `mock_alternatives.csv` | 대안 A~E의 평가축 값 | **전부 목업.** 근거 없음. 9주차 이후 문헌·계산값으로 교체 |
| `mock_scenarios.csv` | 시나리오 3개(S1 습지·생태숲 연계형, S2 산업유산 보존형, S3 탄소흡수원·에너지 혼합형)의 구역별 용도 | **전부 목업.** 학생 4가 구상안으로 교체 |
| `mock_landuse.csv` | 용도별 탄소저장·서식지 질·유출 저감·유지관리 계수 | **전부 목업.** InVEST 결과로 교체 예정 |
| `mock_boreholes.csv` | 시료 코어 16개 × 깊이 3구간 농도 | **농도·위치 목업.** 지면 표고(`ground_m`)만 AWS Terrain Tiles 실측값. `scripts/make_site_data.py`로 생성 |
| `reference_features.geojson` | 전망산(구 제련소 굴뚝) 위치, 장항송림산림욕장 경계 | **실제 위치** (OpenStreetMap, ODbL) |
| `mock_samples.csv` | 표층 시료 80점 (As·Cd·Pb·Cu) | **가상 (보정).** 굴뚝(전망산) 거리 감쇠 + 북서풍 풍하 방향 강화 가정으로 생성하고, 반경 1.5 km 비소 평균·최댓값을 실제 표토 조사(양경 외 2014 Table 2, 0~15 cm 96점: 평균 42.7, 최대 169.8 mg/kg)에 맞췄다. 공간 분포 모양은 가정이다 |
| `v2/janghang_measured_as.csv` | 장항 실측 14점 비소 (우상덕 외 2010 8점, 안진성 외 2017 6점) | **값 실측** (논문 표). 위치는 논문 지점도의 픽셀·축척·기준점으로 계산한 근사 |
| `v2/plume_params.csv` | 추정 지도 계수 (거리 감소·바람·베리오그램)와 검증 결과 | **계산값.** 타코마 ASARCO 실측으로 `scripts/fit_plume.py`가 맞춤. 원자료는 `data/external/`(커밋 안 함) |
| `v2/wind_rose.csv` | 타코마·장항 바람이 불어 가는 방향별 상대 빈도 (10° 간격) | **실제** ERA5 재분석 1976~1985 (Open-Meteo, CC BY 4.0) |
| `dem_grid.npz` | 10 m 지형 표고 격자 | **실제.** AWS Terrain Tiles (USGS SRTM·GMTED2010, NOAA ETOPO1) |
| `model_params.csv` | 치유·에너지 모형 계수 | `status`가 `sourced`면 출처 확인, `assumption`이면 가정 |
| `standards.csv` | 토양오염우려기준 1지역 | 자료 B(한국종합기술 발표자료) 24쪽에서 옮김. 적대적 검증 결과 NEEDS_PRIMARY: 법령 원문 적재 후 재검증 필요 |

8주차에 실데이터 2종으로 교체할 때 이 표를 함께 갱신한다.
