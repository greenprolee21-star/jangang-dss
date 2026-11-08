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

(당시) 다음 할 일: 법제처 국가법령정보센터에서 토양환경보전법 시행규칙 별표3 원문을 받아 `verify/sources/`에 두고 `LAW-SOIL-A3`의 `local_path`를 채운 뒤 다시 돌린다.

## 1차 출처 재검증 (2026-10-16)

법제처 국가법령정보센터에서 토양환경보전법 시행규칙 별표3 PDF(<개정 2025. 8. 7.>, 시행 2026. 6. 22. 기후에너지환경부령 제42호 본문에 첨부)를 받아 `LAW-SOIL-A3`로 적재했다 (5개 조각, 원문 파일은 gitignore). 판정은 원문을 적재한 대화와 분리된 컨텍스트의 adversarial-verifier가 기록했다.

| 수치 | 결정적 | 적대적 | 근거 |
| --- | --- | --- | --- |
| 1지역 As 25 mg/kg | SUPPORTED | CONFIRMED | LAW-SOIL-A3 1쪽 chunk 85. 물질 목록 3번 비소 ↔ "1지역" 값 목록 3번째 |
| 1지역 Cd 4 mg/kg | SUPPORTED | CONFIRMED | 같은 조각. 1번 카드뮴 ↔ 1번째 |
| 1지역 Pb 200 mg/kg | SUPPORTED | CONFIRMED | 같은 조각. 5번 납 ↔ 5번째 (4번째 값은 수은) |
| 1지역 Cu 150 mg/kg | SUPPORTED | CONFIRMED | 같은 조각. 2번 구리 ↔ 2번째 |

- 단위: 표 머리 "(단위: mg/kg"; pg-TEQ/g는 23번 다이옥신에만 적용
- 정렬: pdftotext가 표를 열 단위로 펼쳐서, 물질 23개와 1·2·3지역 값 각 23개의 위치 대응으로 확인했다 (표 배치를 직접 읽은 것은 아님)
- 충돌: 자료 B 24쪽 값과 일치. 반박 0건
- 게이트: `python -m verify.gate` → 실패 0건, 경고 0건, PASS. `pytest -q` 6건 통과

## 모형 계수 검증 (2026-11-09)

조사 에이전트가 공개 원문을 `verify/sources/param_*.txt`로 저장하고(커밋 안 함), 원문을 적재한 대화와 분리된 adversarial-verifier가 판정했다.

| 계수 | 값 | 판정 | 범위·주의 |
| --- | --- | --- | --- |
| 고사리 비소 제거량 | 123.66 mg/m²·년 | CONFIRMED | 일본 현장시험 2019, 접종구 최고값. 식물정화 속도(PHYTO_K)는 낙관적 |
| 시험지 토양 비소 | 60 mg/kg | CONFIRMED | 같은 시험지 |
| 표토 용적밀도 | 1.45 g/cm³ | NEEDS_PRIMARY | 미국 농경지 2차 자료 |
| 안정화 비소 저감률 | 72 % | CONFIRMED | 장항 송림숲 토양, 철산화물(바이오차 아님), 생물접근성 기준. 발암 위해도 감소는 약 52 % |
| 토양세척 비소 제거율 | 26.4 % | CONFIRMED | 장항 산림토, 인산염 세척. 세척 후에도 1지역 기준 미달 |
| 모듈 효율 | 22.7 % | CONFIRMED | 결정질 실리콘 모듈 출하 가중 평균 2024 Q4 |
| 성능비 | 80 % | CONFIRMED | "대개 80 % 이상"의 하한 |
| 전력 배출계수 | 0.4173 tCO₂eq/MWh | CONFIRMED | 2023 단년, 소비단. 단위 표기를 tCO₂eq로 고침 |
| 문화시설 에너지 원단위 | 137 kWh/m²·년 | CONFIRMED | 도서관 중부 중앙값. 서천의 지역 구분 미확인 |
| 고사리 바이오매스 | 0.82 kg/m²·년 | CONFIRMED | 제거량과 같은 최고 조건 |
| 바이오매스 발열량 | 17.46 MJ/kg | CONFIRMED | 쑥속 펠릿 하한, 고사리 아님. 같은 논문 안에서 수치가 조금 다름 |

판정 결과에 따른 모형 영향: 식물정화는 연 약 0.7 %로 20년 안에 기준을 맞추지 못하고, 장항 흙의 토양세척은 비소를 약 26 %만 줄인다.

**가상 시료 보정 목표 — 검증이 실수를 잡은 사례.** 처음에는 "표토 평균 37.8 mg/kg"으로 보정했다. 적대적 검증에서 이 값이 표토 96점과 심토 30점을 합친 126점 평균이라 **REFUTED** 되었다. 같은 논문 Table 2의 표토(0~15 cm) 평균 42.7 mg/kg으로 고치고 시료를 다시 만들었다. 최댓값 169.8 mg/kg은 CONFIRMED.

## 확장 (선택)
지금 검색은 핵심어 일치 방식이다. 출처가 수백 건으로 늘면 `source_chunks.embedding`(pgvector 384차원)에 임베딩을 넣어 의미 검색을 더한다.
