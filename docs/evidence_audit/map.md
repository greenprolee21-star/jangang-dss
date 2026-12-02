# 근거 감사: 지도·물량·공간 알고리즘

작성: 2026-11-27 · 범위: `lib/plume.py`, `lib/sources.py`, `lib/decay_forms.py`, `lib/site_conditions.py`, `lib/plan2012.py`,
`lib/field.py`, `lib/hydro.py`(⑥ 유출수, v2 `app.py`에서 씀), 관련 스크립트(`scripts/fit_plume.py`, `fit_sources.py`,
`compare_decay_forms.py`, `digitize_plan2012.py`, `fetch_analog_data.py`), `lib/process_sim.build_units`(물량 → 작업 블록 부분만).

대상은 **알고리즘·모형 구조 선택**(함수 형태, 판정 규칙, 방법, 검증 설계)이다. 계수 값의 출처 표시는 `docs/DATA_PROVENANCE.md`와
`verify/claims.csv`에 이미 있으므로 다루지 않는다. 코드와 데이터 파일은 고치지 않았다.

**분류**
- **근거 확인**: 논문·공식 지침·표준이 이 방법을 그대로 쓰거나 권한다는 것을 원문·초록에서 확인했다.
- **부분 근거**: 방향이나 개념은 출처가 있다. 그러나 함수 형태, 문턱값, 적용 방식 중 일부는 출처가 없거나 출처와 다르다.
- **근거 없음**: 출처를 찾지 못했다. 또는 출처가 반대 방향을 가리킨다.

**출처 표기**: `SRC-…`가 `verify/sources.csv`에 있으면 기존 출처다. 이번에 새로 확인한 출처는 `docs/evidence_audit/map_sources.csv`에
같은 열 형식으로 적었다(아직 `verify/sources.csv`에 합치지 않음). 인용문은 원문 그대로이며 15단어 이하다.
"서지만 확인"은 DOI·학술지 기록으로 서지는 확인했지만 초록이나 본문을 열지 못했다는 뜻이다.

---

## 1. 요약

| 분류 | 개수 |
| --- | --- |
| 근거 확인 | 10 |
| 부분 근거 | 16 |
| 근거 없음 | 13 |
| 합계 | 39 |

**물량에 영향이 가장 큰 근거 없음 항목 다섯 개**
1. **M28 균일 깊이 0.3 m**: 장항 공식 자료는 구역마다 깊이가 다르다고 적고 있다. 오염면적 대비 오염토량의 단순 비가 0.42~0.91 m다.
2. **M08 타코마 모양 고정 이식**: 장항 자료만으로 맞추면 기울기가 거의 0이다. 문헌의 기울기도 부지마다 −0.86에서 약 −2까지 다르다.
3. **M27 구역 경계 1·2·4배**: 이 배수를 쓴 출처가 없다.
4. **M30 구역 안 농도 분포에 예측 불확실성 미반영**: 칸 중앙값만 쓴다.
5. **M17 불확실성을 모든 칸에서 같은 값으로 둠**: 그래서 구역 판정에 불확실성이 들어가지 않는다.

---

## 2. 항목표

### 2.1 비소 추정 지도 (`lib/plume.py`, `scripts/fit_plume.py`, `lib/decay_forms.py`)

| # | 알고리즘 | 코드 위치 | 분류 | 근거 | 근거가 말하는 것 | 대안 (근거 있는 방법) |
| --- | --- | --- | --- | --- | --- | --- |
| M01 | 농도를 로그로 모형화(로그정규). 지도는 exp(μ) 중앙값, 영역 평균은 exp(μ+σ²/2) | `plume.area_mean`, `plume.janghang_map`, `field.krige` | 근거 확인 | `SRC-PROUCL-TECH` (EPA ProUCL 기술지침 식 2-8·2-9) | 로그정규 LN(μ,σ²)의 평균은 "exp(µ + 0.5σ²)", 중앙값은 exp(µ). 같은 지침은 σ가 크면 로그정규 평균이 비현실적으로 커진다고 경고한다 | 현재 σ≈0.53이라 영향은 작다. 노출 평균의 UCL이 필요하면 ProUCL 권고(감마·Chebyshev·부트스트랩)를 따른다 |
| M02 | 거리 감쇠식 = 오프셋 거듭제곱 b·log(r + r0) | `plume.trend`, `decay_forms.FORMS` | 부분 근거 | `SRC-XING2019`, `SRC-SVENDSEN2007`, `SRC-HOCKING1978` (거듭제곱), `SRC-GLASS2004-TSP`, `SRC-LIU2023` (지수), `SRC-ETTLER2016` (총설) | Xing 2019: 납 제련소 총 Pb가 y = 3×10⁶ x^−1.212(거듭제곱). Svendsen 2007: "y = ax(-b)". Glass 2004·Liu 2023: 지수 감쇠. **r0 오프셋을 둔 식은 어느 문헌에도 없다** | 문헌에 있는 순수 거듭제곱 또는 지수식을 쓴다. 두 식 모두 `decay_forms`에 이미 구현돼 있다. 장항 묶음 교차검증에서는 지수식 오차가 더 작았다(0.519 < 0.565, `decay_form_compare.csv`). 물리 모형 대안은 M08 참고 |
| M03 | r0를 후보 7개(100~1,500 m) 중 우도 최대로 고르고, 정보량 기준에서는 계수 1개로 센다 | `fit_plume.R0_GRID`, `decay_forms.fit_form`·`n_params` | 부분 근거 | `SRC-AKAIKE1974`, `SRC-SCHWARZ1978` | 고른 값도 계수로 세어 AIC·BIC에 넣는 것은 정보량 기준의 정의와 맞다(Akaike는 서지만 확인). 후보 격자의 범위·간격에는 출처가 없다 | r0를 연속 계수로 두고 최우추정한다. 또는 r0 없는 문헌식(M02)을 쓴다 |
| M04 | 바람 항 β·log(그 방향으로 불어 간 상대 빈도) | `plume.trend`, `plume.dir_weight` | 부분 근거 | `SRC-GLASS2004-TSP`, `SRC-ETTLER2016` | Glass 2004: "association with wind frequencies". Ettler 2016 초록: 주풍향이 침적 분포를 크게 좌우한다(의역). **빈도의 거듭제곱 꼴은 출처가 없다** | 풍향·풍속·안정도를 쓰는 물리 확산 모형(AERMOD, M08)으로 바람 효과를 직접 계산한다 |
| M05 | 바람장미 36구간(10°)과 이웃 칸 1:2:1 평활. ERA5 한 격자점(굴뚝 남쪽 약 5.5 km 바다), 1976~1985 | `plume.wind_rose`, `fetch_analog_data.SITES` | 근거 없음 | 구간 수와 평활 방식의 출처를 찾지 못했다. 비교: `SRC-GLASS2004-TSP` | Glass 2004는 16방위(22.5°) 바람 구간으로 나눠 분석했다 | Glass 2004처럼 16방위 구간을 쓰고, 평활 유무로 민감도를 본다 |
| M06 | 타코마 굴착 구획을 "비소 ≥ 100 ppm" 하한으로 넣는 중도절단 회귀(Tobit) | `plume.fit_tobit`, `fit_plume.CENSOR_MGKG` | 부분 근거 | `SRC-TOBIN1958` (방법, 서지만 확인), `SRC-ECY-YARD`, `SRC-ECY-ACTION` | 생태부 마당 프로그램의 흙 교체 자격은 "100 parts per million for arsenic and 500 parts per million for lead"이다. 따라서 **납 때문에만 굴착한 구획은 비소가 100 미만일 수 있다**. 판정이 구획 평균인지 최대값인지는 [미확인] | 하한을 바꿔(예: 하한 없이 제외, 더 낮은 하한) 민감도를 본다. 굴착 사유(비소/납)를 생태부 자료에서 구분할 수 있으면 비소 사유 구획만 하한으로 쓴다 |
| M07 | 타코마 구획을 굴뚝 8 km 안으로 제한(주소 오류 제거 목적) | `fit_plume.MAX_R_M` | 근거 없음 | 출처 없음. 비교: `SRC-GLASS2004-TSP` | Glass 2004 조사 범위는 마일 단위 지역 규모(최대 약 20마일)다 | 반경을 바꾼 민감도를 본다. 주소 오류는 생태부 자료의 위치 품질 필드로 거른다 [미확인: 그런 필드가 있는지] |
| M08 | 타코마에서 맞춘 모양(b·r0·β)을 장항에 고정해 옮기고, 장항 실측으로는 절편과 숲 계수만 맞춘다 | `plume.design_janghang`, `plume.fit_janghang` | 근거 없음 | 이식을 정당화한 문헌이 없다. 반대 증거: `SRC-XING2019`, `SRC-HOCKING1978`, `docs/DATA_PROVENANCE.md` 3.4(4) | 같은 Xing 2019 부지 안에서도 기울기가 −0.856(DTPA-Cu)~−1.539(DTPA-Pb)로 다르다. Hocking 1978은 "approximately an inverse square"(≈−2)다. 장항 자료만으로 맞추면 b ≈ −0.05다 | (1) 장항 정밀조사 원자료로 장항 고유 기울기를 맞춘다. 2008~09 정밀조사가 있었다(`SRC-ME2012`, `SRC-ME2009-PLAN`, 정보공개청구 필요). (2) 장항 굴뚝 높이·기상으로 AERMOD 침적을 모의하고 장항 실측으로 보정한다. AERMOD는 EPA 권장 모형이고(`SRC-EPA-AERMOD`: "both surface and elevated sources"), 제련소 비소 침적 재현 사례가 있다(`SRC-VELARDE2004`, 엘패소 ASARCO, 1980년대 토양 조사와 비교) |
| M09 | 숲 비율 항 γ·f. f = WorldCover 수목(10) 칸이 5×5칸(약 45 m) 창에서 차지하는 비율 | `plume.forest_fraction`, `FOREST_WINDOW` | 부분 근거 | 지지: `SRC-GLASS2004-TSP`, `SRC-YANG2014`, `SRC-WOO2010`, `SRC-DOUAY2009`, `SRC-MICHOPOULOS2021`. 반대: `SRC-ZHOU2022`, `SRC-LIU2023`. 분류 정의: `SRC-WORLDCOVER-PUM` | Glass 2004: "higher in the forested (undisturbed) locations". Zhou 2022: "The farmland had relatively higher concentrations of As". WorldCover 수목 = 수관 피복 "10% or more". **창 크기는 출처가 없다**(1·3·9칸 민감도만 있음) | 숲 효과는 장항 실측(양경 2014 OU6 85.9 vs 34.1 mg/kg)에 기대고 있으니 "장항 실측 기반"이라고 표시한다. 창 크기는 민감도 결과를 함께 보인다 |
| M10 | 양경 2014 구역 시료 96점을 구역 중심 한 점에 두고, 숲 비율은 반경 70 m 원 평균으로 한다 | `plume.point_forest`, `OU_RADIUS_M`, `load_measured` | 근거 없음 | 출처 없음(구역 안 개별 위치를 몰라서 쓴 실용적 선택) | — | 면 자료를 점 예측에 쓰는 지지(support) 변경 방법인 **면→점 크리깅**(`SRC-KYRIAKIDIS2004`: "the spatial prediction of point values from areal data"). 또는 구역 다각형 전체 평균을 설명변수로 쓰는 블록 단위 회귀 |
| M11 | 논문 지점도 위치 맞춤: 기준점 4~5개로 닮음(Helmert) 변환을 최소제곱으로 맞추고, 하나 빼기 잔차를 보고한다 | `plume.fit_georef`, `data/v2/figure_gcps.csv` | 근거 확인 | `SRC-QGIS-GEOREF` | QGIS Helmert: "also allows rotation". 기준점이 최소보다 많으면 "overall residual error is minimized". 잔차를 보고한다 | — (우상덕 2010 그림은 약도라 잔차가 크다는 한계는 문서에 적혀 있다) |
| M12 | 양경 2014 위치: 축척 막대와 기준점 1개(굴뚝)로 이동·축척만 하고 회전은 0으로 둔다 | `plume._to_latlon` (scale_bar) | 부분 근거 | `SRC-QGIS-GEOREF` | Helmert도 기준점이 최소 2개 필요하다. 이 방법은 회전을 가정으로 고정했다. 동심원 0.5·1 km로 축척을 검산한 것은 확인 절차다 | 그림에 보이는 동심원 중심과 해안선·도로 교차점으로 기준점을 2개 이상 잡아 Helmert로 맞추고 잔차를 보고한다(M11과 같은 방법) |
| M13 | 잔차 베리오그램: 구면 모형, 쌍 수 n만으로 가중한 최소제곱(σ = 1/√n) | `plume.fit_variogram` | 부분 근거 | `SRC-CRESSIE1985` (서지), `SRC-SAS-VARIOGRAM` | WLS 가중치는 경험 반분산의 분산 근사의 역수이고, 여기에 N(h) "the number of pairs of points"가 들어간다. 코드는 쌍 수만 쓰고 γ(h) 항을 뺐다 | Cressie 가중(쌍 수와 반분산을 함께 쓰는 역분산 가중)으로 맞춘다 |
| M14 | 너깃을 측정오차로 다루는 비정확 크리깅(대각선에만 너깃을 더함) | `plume.krige`, `plume.cov` | 근거 확인 | `SRC-PYKRIGE-DOC` | exact_values=False일 때 너깃이 "interpreted as measurement error"이다. 그러면 입력 위치에서도 정확 보간을 하지 않는다 | — (참고: 코드 주석의 "PyKrige는 정확 보간"은 기본값 기준이며, PyKrige에도 이 선택지가 있다) |
| M15 | 회귀-크리깅(추세 + 잔차 단순 크리깅) 후보를 교차검증 오차로 판단하고, 오차가 줄지 않아 지도에서 뺀다 | `plume.grouped_cv` (forest_rk), `fit_plume` 3단계 | 근거 확인 | `SRC-HENGL2004-RK` | Hengl 2004는 회귀 뒤 "residuals interpolated using kriging"를 쓰고, 검증점의 평균오차·RMSE로 효율을 평가했다 | — |
| M16 | 타코마에서 맞춘 베리오그램을 장항 잔차 크리깅(교차검증 후보)에 그대로 쓴다 | `plume.grouped_cv` → `krige(p)` | 근거 없음 | 출처 없음 | — | 장항 잔차로 베리오그램을 직접 추정한다. 다만 지도에는 쓰지 않으므로 영향은 교차검증 비교에만 있다 |
| M17 | 지도 불확실성 = 장항 잔차 표준편차 하나를 모든 칸에 같게 둔다 | `plume.janghang_map` (`sd = np.full`) | 근거 없음 | 출처 없음. 비교: `SRC-HENGL2004-RK`, `SRC-METAHNI2019` | Hengl 2004는 예측과 불확실성을 함께 시각화했다. 회귀-크리깅 분산은 자료와 멀수록 커진다. Metahni 2019의 SGS는 "probabilities of exceeding regulatory cut-offs" 계산을 가능하게 했다 | 회귀 예측분산(계수 불확실성 포함)을 칸마다 계산한다. 또는 조건부 모의(SGS)로 칸별 분포를 만든다. 굴뚝 500 m 안처럼 외삽이 큰 곳에서 분산이 커져야 한다 |
| M18 | 장항 교차검증 묶음 = 논문 지점 1개 또는 양경 구역 1개(16점 통째) | `plume.grouped_cv`, `sources.cv_groups`, `decay_forms.cv_groups` | 근거 확인 | `SRC-ROBERTS2017` | "block cross-validation is nearly universally more appropriate than random cross-validation" | — |
| M19 | 타코마 공간 블록 교차검증: 500 m 블록, 20% 떼기(`fit_plume`), 5겹(`decay_forms`) | `fit_plume.main` 3), `decay_forms.block_cv_tacoma` | 부분 근거 | `SRC-ROBERTS2017` | 블록 교차검증은 지지된다. 단 "the blocking strategy must be carefully considered"이다. 500 m를 고른 출처는 없다 | 블록 크기를 잔차 상관거리(VARIO_RANGE_M) 이상으로 정하고, 크기별 민감도를 본다 |
| M20 | 감쇠식 비교: 타코마 Tobit 음의 로그우도에 AIC·BIC를 쓴다 | `decay_forms.info_criteria` | 근거 확인 | `SRC-AKAIKE1974` (서지만), `SRC-SCHWARZ1978` | Schwarz 1978은 차원이 다른 모형 중 고르는 대표본 기준(BIC)을 유도한다 | — |

### 2.2 시설별 배출원 모형 (`lib/sources.py`, `scripts/fit_sources.py`)

| # | 알고리즘 | 코드 위치 | 분류 | 근거 | 근거가 말하는 것 | 대안 (근거 있는 방법) |
| --- | --- | --- | --- | --- | --- | --- |
| M21 | 낮은 배출원 (L, b)를 후보 15개 중 묶음 교차검증 오차 최소로 고르고, 같은 교차검증 오차를 성능으로 보고한다 | `sources.select_ground_shape`, `fit_sources` | 부분 근거 | `SRC-CAWLEY2010`, `SRC-ROBERTS2017` | 교차검증으로 고르는 것은 표준이다. 그러나 고른 그 교차검증으로 성능을 보고하면 "susceptible to a form of selection bias"이다 | 고르기와 평가를 나눈다(바깥 묶음으로 평가하는 중첩 교차검증). 중첩 CV를 권고하는지는 본문 [미확인] |
| M22 | 더하기 꼴 다중 배출원: C = e^(γf)·[배경 + Σ Q·(L/(r+L))^b·w^β]. 면 배출원은 25 m 점 평균 | `sources.kernel`, `design`, `fit` | 부분 근거 | `SRC-EPA-AERMOD`, `SRC-XING2020-JEQ`, `SRC-LIU2023`, `SRC-ME2009-PLAN` | AERMOD는 "both surface and elevated sources"를 다룬다(배출원을 나눠 더하는 개념). Xing 2020: 폐쇄 제련소 주변 침적은 주로 금속이 붙은 흙의 재비산이었다(의역). Liu 2023: 고농도는 생산구역·유출수 구역·주풍향 쪽. **핵 함수 (L/(r+L))^b는 출처가 없다** | 면·체적 배출원을 지원하는 AERMOD로 시설별 침적 패턴을 계산한 뒤 세기만 실측에 맞춘다 |
| M23 | 배경 농도: 맞춤값, 또는 출처 없는 5·10 mg/kg 고정(민감도) | `sources.fit` (`bg_fixed`), `fit_sources.BG_FIXED` | 근거 없음 | 5·10의 출처가 없다. 쓸 수 있는 기존 출처: `SRC-YOON2009-BG` | `SRC-YOON2009-BG`는 국내 주요 지질단위 산림 표토 중금속 배경농도 논문이다(값은 이번에 다시 열지 않음) | 배경 고정값을 `SRC-YOON2009-BG`의 해당 지질단위 비소 배경농도로 바꾼다 |

### 2.3 2012 오염분포도 검증 (`lib/plan2012.py`, `scripts/digitize_plan2012.py`)

| # | 알고리즘 | 코드 위치 | 분류 | 근거 | 근거가 말하는 것 | 대안 (근거 있는 방법) |
| --- | --- | --- | --- | --- | --- | --- |
| M24 | 분포도 디지타이징: 동심원으로 중심·축척을 정하고, 회전 0, 색 임계값, ±5 px 창 40% 다수결 | `digitize_plan2012.main` | 부분 근거 | `SRC-QGIS-GEOREF`, `SRC-ME2012-PLAN` | 이동·축척은 동심원(출처 지도에 그려진 것)으로 정했다. 회전 0과 색 임계값·40% 규칙은 출처가 없다 | 해안선·도로 교차 등 기준점 2개 이상으로 Helmert를 맞추고 잔차를 보고한다. 임계값·비율을 바꾼 민감도를 본다 |
| M25 | 범주 순서 검증: 빨강(대책 초과) 칸 vs 노랑(우려 초과) 칸 AUC = Mann–Whitney U/(n₁n₂). 값은 비교하지 않는다(1N HCl vs 왕수). 부가 지표로 균형 정확도 최대 분할을 쓴다 | `plan2012.auc_red_over_yellow`, `best_split` | 근거 확인 | `SRC-HANLEY1982`, `SRC-WOO2010` | AUC는 무작위 양성이 무작위 음성보다 높게 매겨질 확률이고 Wilcoxon 통계량과 같다. 우상덕 2010 Table 2에서 왕수/염산 비가 3.1~20.5배라 값 직접 비교를 피한 것이 맞다. 균형 정확도 분할의 출처는 [미확인] | — |

### 2.4 구역·물량 (`lib/site_conditions.py`, `lib/process_sim.build_units`)

| # | 알고리즘 | 코드 위치 | 분류 | 근거 | 근거가 말하는 것 | 대안 (근거 있는 방법) |
| --- | --- | --- | --- | --- | --- | --- |
| M26 | 비교 지도: 로그 농도 정규 크리깅(PyKrige, 구면, nlags 10, 기본 비가중 맞춤)과 한 점 빼기 교차검증 (v1 가상 시료) | `field.krige`, `field.loocv` | 부분 근거 | `SRC-PYKRIGE-DOC`, `SRC-ROBERTS2017` | 정규 크리깅 자체는 표준이다. PyKrige weight 기본값은 False(가중 없음)다. Roberts 2017은 구조가 있는 자료에서 무작위 교차검증이 오차를 과소평가한다고 본다. 입력이 가상 시료라는 점은 문서에 표시돼 있다 | 가상 시료 지도는 "목업" 표시를 유지한다. 교차검증은 공간 블록으로 바꾼다 |
| M27 | 구역 = 예측 **중앙값**이 우려기준을 넘는 칸. 구간은 기준 1~2배, 2~4배, 4배 초과 | `site_conditions.BANDS`, `zones_from_kriging` | 근거 없음 | 1·2·4배 경계의 출처가 없다. 중앙값 > 기준은 초과확률 50% 규칙과 같지만, 그 확률 문턱의 출처도 없다 | Metahni 2019: SGS로 기준 초과확률을 구해 오염 체적을 산정한다. 장항 실제 사업 구역은 정밀조사와 위해성평가로 굴착정화·대안공법 구역을 나눴다(`SRC-KECO2017` 표) | 칸별 초과확률(M17의 불확실성 포함)로 구역을 정하고 확률 문턱을 명시한다(`SRC-METAHNI2019`). 공법 구간은 배수 대신 공법별 처리 가능 농도(효율 자료)로 정한다 |
| M28 | 물량 = 구역 면적 × **균일 깊이 0.3 m**(가정) | `site_conditions.zones_from_kriging`, `process_sim.build_units` | 근거 없음 | 반대 증거: `SRC-ME2012`, `SRC-KECO2017`, `SRC-ETTLER2016`. 참고: `SRC-DNEWS-JH2012` | ME2012: 1.5 km 안은 "심토까지 오염"이다. 오염면적 2,239천㎡에 오염토량 943천㎥. KECO2017 표: 비매입구역 225,784㎡·206,172㎥, 매입구역 897,889㎡·498,430㎥. **단순 비(검증 전)는 0.42, 0.91, 0.56 m로 구역마다 다르고 모두 0.3 m보다 깊다**. Ettler 2016 초록: 표층이 가장 높지만 아래로 이동한 부지가 많다(의역) | (1) 심도별 시료로 3차원 보간 또는 SGS를 해서 체적을 산정한다(`SRC-METAHNI2019`). (2) 그 자료가 없으면 구역별 깊이를 공식 자료(ME2012·KECO2017의 면적·토량)에서 가져와 "공식 자료 기반 가정"으로 표시한다. 계산은 코드로 하고 claims.csv에 등록한다 |
| M29 | 토지피복 시가지(50)·수면(80) 칸을 정화 물량에서 뺀다(사이드바 선택) | `site_conditions.cover_excluded`, `COVER_EXCLUDE` | 부분 근거 | `SRC-EPA-EC2010`, `SRC-WORLDCOVER-PUM` | EPA: "Paved areas such as parking lots and roadways can be used as caps"이다. 단 제도적 관리(IC)와 장기 관리가 함께 있어야 한다. WorldCover 50 = "buildings, roads and other man-made structures", 80 = 9개월 넘게 물에 덮인 곳. 국내 법령이 포장 피복을 정화 대신 인정하는지는 [미확인] | "제외"를 "피복 관리 구역(정화 대신 덮개·제도 관리)"으로 이름을 바꾸고, 위해성평가 기반 관리 대상이라고 표시한다 |
| M30 | 구역 안 농도 분포 = 그 구역 칸들의 예측 중앙값(예측 불확실성 미반영). 이것으로 기준 달성 확률·세척 불합격 비율을 계산한다 | `Zone.conc_mgkg`, `process_sim.build_units` (`eff.wash_fail_fraction`) | 근거 없음 | 출처 없음. 비교: `SRC-METAHNI2019` | SGS 실현값 300개로 체적과 초과확률을 계산한 사례가 있다 | 조건부 모의 실현값에서 구역 안 농도 분포를 뽑는다. 최소한 칸마다 로그정규 분산(M17)을 더해 분포를 넓힌다 |
| M31 | 작업 블록 = 5×5칸(50 m × 50 m). 굴착 순서는 구역 순서 + 굴뚝 거리 | `process_sim.build_units` (`block_cells=5`, `order`) | 근거 없음 | 블록 크기·순서 규칙의 출처를 찾지 못했다 [미확인]. 공정 영역 감사와 겹친다 | — | 정밀조사 격자 크기나 발주 공구 단위를 쓴다(`SRC-KECO2017`에 1~3공구 표기가 있음, 공구 크기는 [미확인]) |

### 2.5 좌표·지형·유출수 (`lib/field.py`, `lib/hydro.py`, ⑥ 화면)

| # | 알고리즘 | 코드 위치 | 분류 | 근거 | 근거가 말하는 것 | 대안 (근거 있는 방법) |
| --- | --- | --- | --- | --- | --- | --- |
| M32 | 분석 좌표: 위경도 등장방형 국지 평면 근사(EPSG:5186 아님) | `field.to_xy`, `plume.polar`, `sources._area_points` | 부분 근거 | `SRC-EPSG5186`, 조별 `CLAUDE.md` 규칙 | EPSG:5186은 횡메르카토르(원점 38°N, 127°E)다. 2 km 범위에서 차이가 약 1 m라는 주장은 계산으로 검증되지 않았다 [미확인] | EPSG:5186으로 투영해 계산한다. pyproj는 requirements.txt에 없으므로 추가하려면 PyPI 확인 규칙을 따른다 |
| M33 | 바다 판정 = 표고 ≤ 0.5 m | `hydro.SEA_M`, `app.land` | 근거 없음 | 0.5 m의 출처가 없다 | — | WorldCover 80(물, `SRC-WORLDCOVER-PUM`)이나 OSM 해안선(이미 기준점에 씀)으로 육지·바다를 나눈다 |
| M34 | 웅덩이 메우기: 가장자리·바다에서 들어가는 Priority-Flood + ε | `hydro.fill` | 근거 확인 | `SRC-BARNES2014-PF` | 우선순위 큐로 가장자리부터 채워 모든 칸이 빠지도록 하는 방법이다(초록 의역) | — |
| M35 | 흐름 방향 D8: 이웃 8칸 중 가장 가파른 아래쪽 한 칸 | `hydro.flow_dir` | 근거 확인 | `SRC-OCALLAGHAN1984` (서지), `SRC-TARBOTON1991`, `SRC-TARBOTON1997` | Tarboton 1991: 흐름 포인터는 "Usually pointers are in the direction of steepest slope". 한계: Tarboton 1997은 8방향 방법의 격자 편향을 지적한다 | 넓게 퍼지는 유출은 D∞(`SRC-TARBOTON1997`)로 보완한다 |
| M36 | 누적 칸 수 > 300(약 3 ha)이면 물길로 표시 | `hydro.accumulation`, `app.py` (`acc > 300`) | 부분 근거 | `SRC-TARBOTON1991` | 누적면적 임계로 물길을 정의하는 것은 O'Callaghan & Mark 1984 방법이다. Tarboton 1991은 임계를 고르는 기준을 제시한다. 300이라는 값은 출처가 없다 | Tarboton 1991 기준(하천망 척도 법칙을 만족하는 가장 조밀한 망)으로 임계를 정한다 |
| M37 | 유출 경로가 지나는 칸의 기준 대비 배수로 2차 오염을 평가한다(초과 구간 길이 등) | `hydro.path_report` | 부분 근거 | `SRC-LIU2023` | Liu 2023: 고농도 지점이 제련 생산구역, 유출수 오염구역, 주풍향 쪽에 분포한다. 유출수 경로가 오염을 옮긴다는 방향은 맞다. 경로 지표(초과 구간 길이)는 출처가 없다 | 화면에 "지표는 설명용"이라고 표시한다. 정량 평가가 필요하면 토사 유출 모형을 쓴다 [미확인: 이번에 출처 확인 안 함] |
| M38 | SRTM 기반 약 30 m 표고를 10 m 격자로 재표본해 경로를 추적한다 | `scripts/make_field_data.py`, `hydro.*` | 근거 없음 | 재표본으로 해상도를 높인 근거가 없다. 원자료 해상도는 `DATA_PROVENANCE.md` 2절에 적혀 있다 | — | 더 세밀한 국내 DEM을 쓴다 [미확인: 이용 가능 자료와 이용 조건은 이번에 확인 안 함] |

### 2.6 자료 판독 품질 확인

| # | 알고리즘 | 코드 위치 | 분류 | 근거 | 근거가 말하는 것 | 대안 |
| --- | --- | --- | --- | --- | --- | --- |
| M39 | 양경 2014 막대 판독값을 논문 표 통계(평균·최대·최소·구역별 개수)와 대조한다 | `tests/test_v2_models.py`, `DATA_PROVENANCE.md` 3.4(2) | 근거 확인 | `SRC-YANG2014` (Table 2·3) | 판독 평균 43.0 vs 논문 42.7, 최대 170.0 vs 169.8, 구역별 시료 수 일치(문서에 기록된 대조) | — |

---

## 3. 근거 없음 항목과 바꿀 방법 (요약)

| # | 지금 | 바꿀 방법 (출처) |
| --- | --- | --- |
| M05 | 바람장미 36구간, 1:2:1 평활 | 16방위 구간 (`SRC-GLASS2004-TSP`) + 평활 민감도 |
| M07 | 타코마 8 km 제한 | 반경 민감도. 지역 규모 범위는 `SRC-GLASS2004-TSP` 참고 |
| M08 | 타코마 모양 고정 이식 | 장항 정밀조사 원자료로 고유 적합(`SRC-ME2012`, 정보공개청구), 또는 AERMOD 침적 모의 + 장항 보정(`SRC-EPA-AERMOD`, `SRC-VELARDE2004`) |
| M10 | 구역 시료를 중심 한 점에 둠 | 면→점 크리깅·블록 회귀 (`SRC-KYRIAKIDIS2004`) |
| M16 | 타코마 베리오그램 이식 | 장항 잔차로 직접 추정 (지도 영향 없음) |
| M17 | 불확실성을 모든 칸에서 같게 둠 | 회귀-크리깅 예측분산 또는 SGS (`SRC-HENGL2004-RK`, `SRC-METAHNI2019`) |
| M23 | 배경 5·10 mg/kg | `SRC-YOON2009-BG` 배경농도 |
| M27 | 중앙값 > 기준, 1·2·4배 구간 | 초과확률 지도와 명시한 확률 문턱 (`SRC-METAHNI2019`) |
| M28 | 균일 깊이 0.3 m | 심도별 3차원 보간·SGS 체적(`SRC-METAHNI2019`). 자료가 없으면 구역별 깊이를 `SRC-ME2012`·`SRC-KECO2017` 면적·토량에서 가져옴 |
| M30 | 구역 농도 분포 = 칸 중앙값 | 조건부 모의 실현값 (`SRC-METAHNI2019`) |
| M31 | 작업 블록 50 m | 정밀조사 격자·공구 단위 [미확인] |
| M33 | 바다 = 표고 ≤ 0.5 m | WorldCover 80 또는 OSM 해안선 (`SRC-WORLDCOVER-PUM`) |
| M38 | 30 m DEM을 10 m로 재표본 | 더 세밀한 DEM [미확인] |

---

## 4. 외부 검산 제안 (공식 수치와 지도 결과 비교)

지도 결과를 장항 공식 수치와 비교할 수 있다. 아래 수치는 출처 원문 그대로이며 지도 범위와 기준이 서로 다르다.
- `SRC-ME2012`: 반경 4 km 안 오염면적 약 2,239천㎡, 오염토량 약 943천㎥ (2008~09 정밀조사, 1N HCl 기준)
- `SRC-KECO2017`: 정화 대상 오염면적 1,123,673㎡, 정화대상토량 704,602㎥ (굴착정화 + 위해성평가 대안공법)
- 지도(숲 반영, 깊이 0.3 m): 분석 격자(굴뚝 약 1.7 km) 안에서 355.6 ha, 106.7만 m³ (`DATA_PROVENANCE.md` 3.2)

지도는 더 좁은 범위에서 공식 오염면적보다 넓은 면적을 낸다. 다만 측정법(왕수 vs 1N HCl), 기준값, 범위, 사업 단계가 달라 바로
"과대"라고 판정할 수는 없다. 같은 범위·같은 기준으로 맞춘 비교는 코드로 계산하고 `verify/claims.csv`에 등록해야 한다.

→ 계산 결과: `docs/evidence_audit/area_compare.md` (`scripts/compare_area_official.py`, 2026-11-27). 위의 "1N HCl 기준"과 당시 기준값(우려 6·대책 15)은
등록 출처 발췌에서 확인되지 않았다 [미확인].

---

## 5. 확인 방법과 한계

- 새 출처는 모두 이번 작업에서 페이지·초록·PDF를 직접 열어 확인했다. 열지 못한 것은 표에 "서지만"으로 적었다.
  - Akaike 1974, Tobin 1958: DOI 서지만 확인
  - O'Callaghan 1984: 서지와 Tarboton 1991 본문의 서술로 확인
  - Cressie 1985: 서지와 SAS 문서 설명으로 확인
- 원문 전체를 확인한 것: ProUCL 식 2-8·2-9, EPA 2010 EC 안내서, WorldCover PUM 분류 정의, Metahni 2019 초록, Tarboton 1991 본문 앞부분.
  내려받은 파일은 작업 폴더(`scratchpad/audit_dl/map/`)에만 두었고 저장소에는 넣지 않았다.
- Ettler 2016은 출판사 페이지가 막혀 Semantic Scholar의 초록 기록으로만 확인했다(인용문 없음, 의역).
- 한국 「토양정밀조사의 세부방법에 관한 규정」(환경부 고시)의 격자·심도·체적 산정 기준은 원문 PDF에서 한글 글꼴이 추출되지 않아 확인하지 못했다 [미확인].
  M27·M28·M31의 국내 기준 근거로 가장 먼저 확인해야 할 문서다.
- 기존 출처(`SRC-XING2019` 등)의 내용은 `verify/sources/src_*.txt` 발췌를 읽고 인용했다. 원문을 다시 열지는 않았다.
  예외로 `SRC-ME2009-PLAN`은 KDI 페이지에서 오염면적 2,239천㎡를 다시 확인했다.
- M28의 깊이 비(0.42·0.91·0.56 m)는 출처의 면적과 토량을 나눈 감사용 참고치다. 데이터로 쓰려면 코드로 계산하고 `claims.csv`에 등록해 검증해야 한다.
