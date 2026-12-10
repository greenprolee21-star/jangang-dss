# 소개 발표 자료 다시 만들기

`docs/slides/장항DSS_소개발표_v5.pptx` (12장, 5~8분 발표용)를 만드는 스크립트.

1. 대시보드를 띄운다: `streamlit run app.py --server.port 8502`
2. 화면을 캡처한다: `python scripts/intro_video/01_capture.py <캡처폴더>`
3. 발표 자료를 만든다:

```
npm install pptxgenjs
set PPTX_SKILL=<pptx 스킬 폴더>
set SHOTS=<캡처폴더>
set OUT=%CD%\deck.pptx
set NODE_PATH=%CD%
ode_modules
node scripts/intro_deck/build_deck.js
```

슬라이드마다 발표용 대본을 `addNotes`로 넣어 두었다 (PowerPoint 슬라이드 노트).
수치는 v5 화면에 뜨는 값과 `verify/` 레지스트리에서 가져왔다.
