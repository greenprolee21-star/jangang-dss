# 장항 정화 견적·입찰 검토 대시보드 (v2)

**v2 (`app.py`)**: 정화업체·환경 컨설팅사의 견적·설계 담당자가, 발주처가 고시한 정화 물량을 받아 어떤 공법 조합으로 ·
얼마의 원가로 · 기한 안에 · 기준을 맞추며 처리할지 계산하고 입찰가별 손실 확률을 보는 도구. 장항(비소)을 시험 사례로 쓴다.

| 화면 | 내용 |
| --- | --- |
| ① 발주 조건 | 구역별 물량·농도 (장항은 비소 추정 지도에서 만든 시연값. 지도는 타코마 실측에서 배운 거리·바람 모양 + 장항 실측 110점·위성 숲 비율로 맞춘 회귀) |
| ⑦ 공정 시뮬레이션 | 굴착 → 야적 → 세척 → 되메움·반출, 제자리 안정화(혼합 → 양생 → 검증 → 재처리 → 실패 시 굴착·반출), 식물정화(해마다 심고 거둠)를 따라가는 몬테카를로 (장항 30년 일강수, 야적장·반출 용량). 착공 몇 개월째에 어느 블록이 정화·되메움·식재·식생 정착까지 끝나는지, 준공 시점 분포, 병목, 연도별 사업비, 지체상금·손실 확률, 정적 대 동적 비교 |
| ② 공법별 기준 달성 | 세척·식물정화·안정화·반출의 기준 달성 확률 (문헌 효율 범위 × 몬테카를로) |
| ③ 조합 비교 | 구역 × 공법 64개 조합의 원가·공기·달성 확률 (정적). 상위 5개는 ⑦ 방식으로 다시 계산해 비교 가능 |
| ④ 원가·공기·입찰가 | 원가 분포, 공정, 입찰가별 손실 확률 (지체상금 포함). 공기·원가를 정적 또는 ⑦ 동적 계산으로 선택 |
| ⑤ 공사 중 유출수 | 제안서 부가 자료 (v1 유출 경로) |
| ⑥ 근거·가정 | 모든 계수의 출처·가정 여부, 검증 기록 |

- 모든 수치의 출처·계산·가정: **[docs/DATA_PROVENANCE.md](docs/DATA_PROVENANCE.md)**
- 계수 원본: `data/v2/*.csv` · 계산: `lib/efficiency.py`, `lib/costing.py`, `lib/schedule.py`, `lib/bid.py`, `lib/estimate.py`
- 비소 추정 지도: `lib/plume.py`. 계수를 다시 맞추려면 `python scripts/fetch_analog_data.py`(원자료는 `data/external/`, 커밋 안 함) →
  `python scripts/fetch_landcover.py`(→ `data/v2/landcover_grid.npz`, ESA WorldCover 숲 비율) →
  `python scripts/fit_plume.py`(→ `data/v2/plume_params.csv`, `data/v2/wind_rose.csv`)
- 시설별 배출원 비교(교수님 피드백 3): `lib/sources.py`, 배출원 후보 `data/v2/janghang_sources.geojson`(항공사진 판독). 다시 계산: `python scripts/fit_sources.py`(→ `data/v2/source_model_compare.csv`, `source_params.csv`)
- 공정 시뮬레이션: `lib/process_sim.py`, 계수 `data/v2/process_params.csv`. 일강수를 다시 받으려면
  `python scripts/fetch_weather.py`(→ `data/v2/rain_daily_janghang.csv`, Open-Meteo ERA5)
- v1 대시보드(재자연화 로드맵)는 `app_v1.py`로 보존: `streamlit run app_v1.py`

---

## 배포 (Streamlit Community Cloud, 무료)

1. share.streamlit.io에 GitHub 계정으로 로그인한다.
2. **New app** → 저장소 `greenprolee21-star/jangang-dss`, 브랜치 `main`, 파일 `app.py`.
3. Python 버전은 3.12를 고른다. 패키지는 `requirements.txt`를 자동으로 읽는다.
4. Secrets는 **없어도 돌아간다.** `SUPABASE_URL`·`SUPABASE_ANON_KEY`를 넣지 않으면
   `data/`의 CSV를 읽는다 (`lib/db.py`). `SUPABASE_SERVICE_KEY`는 절대 넣지 않는다.

배포에 필요한 것은 전부 저장소에 들어 있다.

- 3D 인체 모형 `static/organs/*.glb` (28 MB, CC BY 4.0 — `docs/ATTRIBUTION_3D.md`)
- 정적 서빙은 `.streamlit/config.toml`의 `enableStaticServing = true`로 켜 둔다.
- three.js는 jsDelivr CDN에서 받으므로 인터넷 연결이 필요하다.

커밋하지 않는 것: `data/external/`(원자료), `verify/sources/`(문헌 발췌), `.streamlit/secrets.toml`(키).
앱은 이 셋이 없어도 동작한다.

---

## v1: 장항제련소 재자연화 로드맵 DSS

장항제련소 재자연화 로드맵 결정을 위한 모니터링–치유 연계 의사결정 지원 대시보드.
CCS자연기반해법(NbS)계획및설계 캡스톤, 한종 브라운필드 DSS 트랙.

- **결정자**: 국가습지복원사업 이후 장기 관리계획 담당자 (기관 확인 필요)
- **결정**: 잔류 오염 구역을 ① 어디서 더 측정하고 ③ 어떤 방식으로 치유하며 ④ 어느 구역부터 재자연화할지
- **단계**: 사다리 1 생성 (7주차) — 구역·대안 값은 전부 목업 데이터. 출처는 [data/README.md](data/README.md)

## 화면

| 탭 | 질문 | v0 계산 |
| --- | --- | --- |
| ① 모니터링 | 다음에 어디를 측정할까 | 불확실성 × 위해도 |
| ② 치유 | 어떤 방식으로 치유할까 | TOPSIS (가중치 7개), 우려기준 병렬 표시 |
| ③ 재자연화 | 어느 구역부터 돌려보낼까 | 치유 후 위해도로 단계 배정 |
| 데이터 출처 | 무엇이 연결됐나 | Open-Meteo·OpenAlex 실시간 호출 |

## 팀 문서

| 문서 | 내용 |
| --- | --- |
| [docs/WORKFLOW.md](docs/WORKFLOW.md) | 워크플로우, 주차별 로드맵, 서브에이전트, 파견 플랜 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | GitHub 협업 방법 |
| [docs/SUPABASE_SETUP.md](docs/SUPABASE_SETUP.md) | 데이터 백엔드 설정 |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | RAG 적대적 검증 절차와 결과 |

## 실행

```bash
pip install -r requirements.txt
streamlit run app.py
```

키가 필요한 API는 `.streamlit/secrets.toml.example`을 `secrets.toml`로 복사해 넣는다. `secrets.toml`은 커밋하지 않는다.

## 배포

GitHub 저장소를 Streamlit Community Cloud에 연결하고 `app.py`를 진입점으로 지정한다. 키는 앱 설정의 Secrets에 넣는다.
