# 작업 체계: 워크플로우 · 서브에이전트 · 파견 플랜

장항 재자연화 DSS 팀(5명)이 7~15주차에 같은 방식으로 일하기 위한 규칙이다.

## 1. 원칙 세 가지

1. **결정이 먼저다.** 모든 작업은 "결정자가 어떤 결정을 더 잘 내리게 되는가"로 시작한다. 그 답이 없는 기능은 만들지 않는다.
2. **수치는 원자료와 모형에서만 나온다.** LLM과 서브에이전트는 추출·코딩·설명만 한다. 화면의 모든 수치는 `claims` 레지스트리에 출처와 함께 등록된다.
3. **만든 사람과 검증하는 사람은 다르다.** 수치를 만든 에이전트(또는 사람)는 그 수치를 검증하지 않는다. 검증은 별도 컨텍스트의 `adversarial-verifier`가 반박을 시도하는 방식으로 한다.

## 2. 한 작업의 흐름

```mermaid
flowchart LR
    I[GitHub 이슈] --> B[작업 브랜치]
    B --> W[서브에이전트 작업]
    W --> E[출처 적재<br/>evidence-librarian]
    E --> D[결정적 검증<br/>verify.check]
    D --> A[적대적 검증<br/>adversarial-verifier]
    A -->|REFUTED| W
    A -->|CONFIRMED 또는 목업 표시| P[Pull Request]
    P --> C[CI: 테스트 · 검증 게이트 · 키 스캔]
    C --> R[담당 영역 리뷰<br/>CODEOWNERS]
    R --> M[main 병합]
    M --> S[Streamlit 자동 배포]
```

- 이슈 하나 = 브랜치 하나 = PR 하나. 브랜치 이름은 `모듈/짧은설명` (예: `mcda/biochar-cost`).
- `main`에는 직접 푸시하지 않는다. CI 통과와 리뷰 1명 이상이 병합 조건이다.
- 매주 금요일 수업 종료 전 `week-NN` 태그를 단다 (예: `week-07`). 제출 시점 커밋이 된다.

## 3. 주차별 로드맵

| 주차 | 사다리 | 산출물 | 통과 기준 |
| --- | --- | --- | --- |
| 7 | 1 생성 | 문제정의서, 목업 v0, 배포 URL | 화면에 목업 표시, 키 미포함 |
| 8 | 2 데이터 | 실데이터 2종 연결 v1, 데이터 출처표 | 연결 수치 전부 claims 등록 |
| 9 | 3 계산 | 대안 평가축 값을 문헌값으로 교체, 보간 파일럿 | 결정적 검증 통과 |
| 10 | 3 계산 | 갤러리 워크 발표, 민감도 분석 | 가중치 ±20%에서 1순위 안정성 보고 |
| 11–12 | 4 결정 화면 | 3단계 연동 화면, 기준 병렬 표시 완성 | 결정자 관점 시나리오 3개 시연 |
| 13–14 | 5 검증·배포 | LOOCV, 전체 적대적 검증, 최종 배포 | REFUTED 0건, 미검증 수치 0건 |
| 15 | 6 평가 | 최종 발표, 보고서 | 검증 리포트 첨부 |

## 4. 서브에이전트

정의 파일은 `.claude/agents/`에 있다. Claude Code에서 "`data-extractor`로 이 PDF 표를 뽑아줘"처럼 이름을 불러 쓴다.

| 에이전트 | 하는 일 | 하지 않는 일 | 사람 담당 |
| --- | --- | --- | --- |
| `data-extractor` | PDF 표·도면 → CSV, 이중 추출 중 1회분 | 값 보정·추정 | 학생 2 |
| `evidence-librarian` | 출처 등록, RAG 적재, claims 등록 | 수치 판정 | 학생 4 |
| `spatial-analyst` | 좌표계 통일, 보간·LOOCV 코드 | 결과 해석 단정 | 학생 3 |
| `mcda-modeler` | 평가축 값 문헌 조사, TOPSIS·민감도 코드 | 근거 없는 점수 입력 | 학생 1·5 |
| `landscape-planner` | 재자연화 시나리오, 구역 구상 서술 | 위해도 판정 | 학생 4 |
| `dashboard-builder` | Streamlit 화면 수정 | 데이터 값 수정 | 학생 3 |
| `adversarial-verifier` | 수치 반박 시도, 판정 기록 | 파일 수정, 수치 생성 | 학생 2 (최종 승인) |

## 5. 파견 플랜

### 파견 규칙
- **병렬**: 서로 다른 파일을 만지는 작업만 동시에 보낸다. 이중 추출의 두 회분은 반드시 병렬·독립으로 보낸다.
- **직렬**: 데이터가 바뀌면 항상 `evidence-librarian` → `verify.check` → `adversarial-verifier` 순서로 끝낸다.
- **분리**: `adversarial-verifier`는 생산 작업을 한 대화와 다른 새 대화(또는 서브에이전트 컨텍스트)에서 부른다.

### 상황별 파견 순서

| 상황 | 1단계 (병렬) | 2단계 | 3단계 | 사람 확인 |
| --- | --- | --- | --- | --- |
| 정보공개청구 PDF 도착 | `data-extractor` ×2 독립 추출 | `python -m verify.diff`로 두 결과 대조 | `evidence-librarian` 적재 → 검증 | 불일치 셀 + 10% 표본 (학생 2) |
| 대안 평가축 값 갱신 | `mcda-modeler` 문헌 조사 | `evidence-librarian` claims 등록 | `adversarial-verifier` | 학생 1·5 |
| 보간 모형 추가 | `spatial-analyst` | 테스트 + LOOCV 리포트 | `adversarial-verifier` (입력 데이터·지표 점검) | 학생 3 |
| 재자연화 시나리오 | `landscape-planner` | `mcda-modeler`가 점수 연결 | `adversarial-verifier` | 학생 4 |
| 화면 수정 | `dashboard-builder` | 로컬 실행 확인 | PR 리뷰 | 학생 3 |

## 6. 데이터와 검증의 위치

- **Supabase**: 공유 데이터의 원본 저장소. 출처(`sources`), 출처 본문 조각(`source_chunks`), 측정값(`samples`), 기준(`standards`), 대안 점수, 수치 레지스트리(`claims`), 검증 판정(`verifications`). 설정은 [SUPABASE_SETUP.md](SUPABASE_SETUP.md).
- **로컬 모드**: Supabase 키가 없으면 `verify/`가 로컬 SQLite로 같은 검증을 돌린다.
- **저장소**: 코드, 목업 데이터, 수치 레지스트리(`verify/claims.csv`), 판정 로그(`verify/verdicts.jsonl`). 원문 PDF는 커밋하지 않는다.
- 적대적 검증 절차는 [VERIFICATION.md](VERIFICATION.md).
