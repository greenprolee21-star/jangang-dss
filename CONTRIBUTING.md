# 협업 방법 (GitHub)

## 처음 한 번
1. 저장소 관리자가 팀원 4명을 **Settings → Collaborators**에서 초대한다. 초대 메일을 수락한다.
2. 관리자가 **Settings → Branches → Add rule**에서 `main` 보호 규칙을 켠다.
   - Require a pull request before merging (리뷰 1명)
   - Require status checks to pass: `test-and-verify`
3. 팀원 GitHub 아이디가 정해지면 `.github/CODEOWNERS`의 주석을 풀어 영역별 리뷰 담당을 지정한다.
4. 각자 저장소를 내려받는다.

```bash
git clone https://github.com/<관리자아이디>/jangang-dss.git
```

## 매 작업
코드를 모르는 팀원은 Claude Code에 "이슈 #12 작업 브랜치 만들어서 시작해줘"처럼 한국어로 요청해도 된다.

```bash
git switch main
git pull
git switch -c mcda/biochar-cost
```

작업이 끝나면 커밋하고 올린 뒤 GitHub에서 Pull Request를 연다.

```bash
git add -A
git commit -m "mcda: 바이오차 사업비 문헌값 반영"
git push -u origin mcda/biochar-cost
```

## 브랜치 이름
`<모듈>/<짧은설명>` — 모듈은 `monitor`, `mcda`, `rewild`, `data`, `verify`, `ui`, `docs`.

## 라벨
`data` · `analysis` · `verification` · `ui` · `docs` · `week-NN`

## 주차 태그
매주 금요일 수업 종료 전 관리자가 단다. 제출 시점 커밋이 된다.

```bash
git tag week-07
git push origin week-07
```

## 하지 않는 것
- `main`에 직접 푸시
- API 키, `.streamlit/secrets.toml`, 원문 PDF 커밋 (CI가 키 유출을 검사한다)
- 남의 영역 파일을 리뷰 없이 수정
