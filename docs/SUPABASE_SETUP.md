# Supabase 설정

Supabase는 팀 공유 데이터의 원본 저장소다. 키가 없으면 대시보드는 저장소 CSV를, 검증은 로컬 SQLite를 쓴다. 그래서 설정 전에도 모든 기능이 돈다.

## 1. 프로젝트 만들기 (관리자 1명)
1. [supabase.com](https://supabase.com)에 GitHub 계정으로 로그인하고 **New project**를 만든다. 리전은 Seoul(ap-northeast-2), 요금제는 Free.
2. 데이터베이스 비밀번호는 비밀번호 관리자에 저장한다. 팀 채팅에 올리지 않는다.

## 2. 스키마 적용
**SQL Editor**에 [`supabase/migrations/20261016000000_init.sql`](../supabase/migrations/20261016000000_init.sql) 전체를 붙여 넣고 Run.

만들어지는 것:

| 구분 | 표 | 누가 읽나 |
| --- | --- | --- |
| 출처·증거 | `sources`, `source_chunks`, `search_evidence()` | 팀원(로그인) |
| 대상지 | `zones`, `samples`, `standards` | zones·standards는 대시보드(anon), samples는 팀원 |
| 대안 | `alternatives`, `alternative_scores` | 대시보드(anon) |
| 검증 | `claims`, `verifications`, `claim_status` | 대시보드(anon) |

- 모든 표에 RLS가 켜져 있다. anon 키로는 화면용 표만 읽을 수 있고 쓸 수 없다.
- `verifications`는 추가만 된다. 인용문이 증거 원문에 없으면 데이터베이스가 거부한다.

## 3. 키 나눠 쓰기
**Project Settings → API**에서 세 값을 확인한다.

| 값 | 어디에 넣나 | 누가 |
| --- | --- | --- |
| Project URL → `SUPABASE_URL` | 로컬 `secrets.toml`, Streamlit Cloud Secrets | 전원 |
| anon key → `SUPABASE_ANON_KEY` | 로컬 `secrets.toml`, Streamlit Cloud Secrets | 전원 |
| service_role key → `SUPABASE_SERVICE_KEY` | 관리자 로컬 `secrets.toml`만 | 관리자 |

- service_role 키는 RLS를 무시한다. Streamlit Cloud, GitHub, 채팅 어디에도 넣지 않는다.
- `.streamlit/secrets.toml`은 `.gitignore`에 있다. CI의 gitleaks가 키 커밋을 잡는다.

## 4. 데이터 올리기 (관리자)
```bash
python scripts/sync_supabase.py --dry
python scripts/sync_supabase.py
python -m verify.ingest --all
python -m verify.check
```
마지막 두 줄을 돌리면 증거가 Supabase에 적재되고, 이후 검증 판정도 Supabase `verifications`에 쌓인다. 로컬에서 쌓은 판정은 조각 번호가 달라 옮기지 않으니, Supabase 기준으로 적대적 검증을 한 번 다시 돌린다.

## 5. 팀원 계정
**Authentication → Users → Invite**로 팀원 이메일을 초대한다. 로그인한 팀원은 원자료(`samples`)와 원문 조각을 읽을 수 있다.

## 확인되지 않은 것
이 마이그레이션은 Postgres 파서로 문법만 확인했다. 실제 Supabase에서 처음 실행할 때 오류가 나면 SQL Editor의 메시지를 그대로 이슈로 남긴다.
