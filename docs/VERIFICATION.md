# RAG 적대적 검증

화면에 나오는 모든 수치는 출처 원문에서 증거를 찾아 **반박을 시도한 뒤** 살아남아야 쓴다. 수업의 AI 산출물 불신 원칙(엔드포인트·패키지·수치)과 검증 기록 배점(15%)을 이 절차로 채운다.

## 흐름

```mermaid
flowchart TB
    S[출처 등록<br/>verify/sources.csv] --> G[적재<br/>verify.ingest]
    C[수치 등록<br/>verify/claims.csv] --> D
    G --> D[1단계 결정적 검증<br/>verify.check]
    D --> A[2단계 적대적 검증<br/>adversarial-verifier]
    A --> R[판정 기록<br/>verify.record]
    R --> L[(verdicts.jsonl<br/>Supabase verifications)]
    L --> T[3단계 CI 게이트<br/>verify.gate]
    L --> UI[대시보드 '검증 판정' 열]
```

## 1단계: 결정적 검증 (`python -m verify.check`)
코드만으로 확인한다. LLM이 끼지 않는다.
- 인용 출처·쪽에 핵심어와 숫자가 160자 안에 함께 있는가 → `SUPPORTED` / `NOT_FOUND`
- 데이터 파일 값과 레지스트리 값이 같은가 (어긋나면 `NOT_FOUND`로 내림)

한계: 숫자가 우연히 근처에 있어도 통과한다 (예: "Cd" 옆의 "4"). 그래서 2단계가 필요하다.

## 2단계: 적대적 검증 (`adversarial-verifier`)
수치를 만든 대화와 **다른 컨텍스트**에서 부른다. 목표는 수치가 틀렸음을 보이는 것이다.

| 공격 | 질문 |
| --- | --- |
| 값 | 인용 출처에 그 숫자가 실제로 있나, 표 열 순서가 맞나 |
| 단위 | mg/kg, pg-TEQ/g, ㎡ 등이 같나 |
| 범위 | 1지역/2지역, 기준/측정값, 최고/평균이 섞이지 않았나 |
| 시점 | 더 최신 개정·조사가 있나 |
| 출처 위계 | 2차 자료만으로 확인했나 |
| 충돌 | 다른 출처에 다른 숫자가 있나 |

판정: `CONFIRMED`(1차 출처 확인) · `NEEDS_PRIMARY`(2차 출처만) · `REFUTED`(반박됨) · `UNVERIFIABLE`(증거 없음)

## 환각 방지 장치
`verify.record`와 Supabase 트리거가 기계적으로 막는다. 에이전트의 말을 믿지 않는다.
- 인용문이 증거 조각 원문에 글자 그대로 없으면 기록 거부
- 1차 출처가 아닌 조각으로는 `CONFIRMED` 거부
- 판정 로그는 추가만 가능 (Supabase에서 수정·삭제 정책 없음)

## 3단계: CI 게이트 (`python -m verify.gate`)
PR마다 자동 실행된다.
- **실패**: 데이터–레지스트리 불일치, 등록 안 된 수치, `REFUTED`, 인용 없는 판정
- **경고**: 적대적 검증 미완료, `NEEDS_PRIMARY`, `UNVERIFIABLE`
- 13주차부터 `--strict`로 바꿔 경고도 실패로 처리한다.

## 첫 실행 결과 (2026-10-16)

| 수치 | 결정적 | 적대적 | 이유 |
| --- | --- | --- | --- |
| 1지역 As 25 mg/kg | SUPPORTED | NEEDS_PRIMARY | 자료 B 24쪽(2차)만 적재됨 |
| 1지역 Cd 4 mg/kg | SUPPORTED | NEEDS_PRIMARY | 같음. 표 열 순서는 맞으나 PDF 추출로 표가 평탄화됨 |
| 1지역 Pb 200 mg/kg | SUPPORTED | NEEDS_PRIMARY | 같음 |
| 1지역 Cu 150 mg/kg | SUPPORTED | NEEDS_PRIMARY | 같음 |

다음 할 일: 법제처 국가법령정보센터에서 토양환경보전법 시행규칙 별표3 원문을 받아 `verify/sources/`에 두고 `LAW-SOIL-A3`의 `local_path`를 채운 뒤 다시 돌린다.

## 확장 (선택)
지금 검색은 핵심어 일치 방식이다. 출처가 수백 건으로 늘면 `source_chunks.embedding`(pgvector 384차원)에 임베딩을 넣어 의미 검색을 더한다.
