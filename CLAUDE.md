# 조별 CLAUDE.md — 장항 재자연화 DSS

## 과제
장항제련소 잔류 오염 구역의 모니터링–치유–재자연화 결정을 돕는 Streamlit 대시보드.
결정자는 국가습지복원사업 이후 장기 관리계획 담당자, 결정 단위는 관리 구역.
작업 방식은 docs/WORKFLOW.md, 검증 절차는 docs/VERIFICATION.md를 따른다.

## 규칙 (수업 0점 사유 포함)
- LLM은 추출·코딩·설명만 한다. 농도 추정, 체적·비용 계산, 기준 초과 판정을 LLM이 만들지 않는다.
- 데이터 파일에 수치를 넣으면 verify/claims.csv에 등록하고, 수치를 만든 대화가 아닌 곳에서 adversarial-verifier로 검증한다.
- 화면의 모든 수치에는 출처·검증 판정 또는 '목업' 표시를 붙인다.
- API 키를 커밋하지 않는다. 키는 .streamlit/secrets.toml(gitignore)이나 Streamlit Cloud Secrets에만 둔다. SUPABASE_SERVICE_KEY는 관리자 로컬에만 둔다.
- 폐지 도메인(nsdi.go.kr, sgis.kostat.go.kr)을 쓰거나 인용하지 않는다.
- 패키지는 requirements.txt에 있는 것만 쓴다. 새 패키지는 이름과 용도를 PyPI에서 확인한 뒤 추가한다.
- 좌표계: 화면은 WGS84, 분석 데이터는 EPSG:5186.
- main에 직접 푸시하지 않는다. 브랜치 → PR → CI → 리뷰 (CONTRIBUTING.md).

## 구조
- app.py — 화면 (① 오염 현황 ② 유출수 ③ 치유 시뮬레이션 ④ 토지이용·에너지 ⑤ 검증)
- lib/field.py 크리깅 · lib/hydro.py 유출 경로 · lib/remediation.py 치유 시간 모형 · lib/buildings.py 시설 매스·에너지 · lib/maps.py 지도 레이어
- lib/raster.py 매끈한 히트맵·3D 등고선 · lib/ui.py 화면 꾸미기 · lib/scene3d.py + lib/three/*.js three.js 3D 장면(치유 과정 디오라마, 시설 건축 모델). three.js는 jsDelivr CDN에서 불러오므로 인터넷 연결이 필요하다
- lib/mcda.py — 평가축 정의와 TOPSIS · lib/connectors.py — 공공데이터와 키 · lib/db.py — Supabase/CSV 읽기
- data/ — 목업·기준 데이터 (출처: data/README.md)
- verify/ — 출처·수치 레지스트리, RAG 적재·검색, 결정적 검증, 판정 기록, CI 게이트
- supabase/migrations/ — 데이터베이스 스키마 · scripts/sync_supabase.py — CSV 업로드
- .claude/agents/ — 서브에이전트 7종 (파견 규칙은 docs/WORKFLOW.md 5절)

## 자주 쓰는 명령
- 실행: streamlit run app.py
- 테스트: python -m pytest -q
- 검증: python -m verify.check · python -m verify.check --pending · python -m verify.gate

## 역할
학생 1 대안 B·C (바이오리파이너리) · 학생 2 위해도·모니터링, 검증 최종 승인 · 학생 3 코드·배포, 대안 E · 학생 4 구역·재자연화 구상, 출처 관리 · 학생 5 대안 C·D (막 분리)
