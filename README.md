# 장항제련소 재자연화 로드맵 DSS (v0)

장항제련소 재자연화 로드맵 결정을 위한 모니터링–치유 연계 의사결정 지원 대시보드.
CCS자연기반해법(NbS)계획및설계 캡스톤, 한종 브라운필드 DSS 트랙.

- **결정자**: 국가습지복원사업 이후 장기 관리계획 담당자 (기관 확인 필요)
- **결정**: 잔류 오염 구역을 ① 어디서 더 측정하고 ② 어떤 방식으로 치유하며 ③ 어느 구역부터 재자연화할지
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
