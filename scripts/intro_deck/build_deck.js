// 장항 DSS 소개 발표 자료 (5~8분, 12장)
const pptxgen = require("pptxgenjs");
const path = require("path");
const fs = require("fs");
const { applyTheme } = require(process.env.PPTX_SKILL + "/scripts/apply_theme.js");

const SHOTS = process.env.SHOTS;          // 대시보드 캡처 폴더
const OUT = process.env.OUT;
const img = (n) => path.join(SHOTS, n);

const THEME = {
  name: "장항 재자연화",
  headFontFace: "맑은 고딕",
  bodyFontFace: "맑은 고딕",
  colors: {
    dk1: "11241A",   // 깊은 숲 검정 — 어두운 장
    lt1: "FFFFFF",
    dk2: "2C5F2D",   // 숲 초록
    lt2: "F1F4EE",   // 아주 옅은 초록 회색
    accent1: "2C5F2D",  // 숲 (주조색)
    accent2: "97BC62",  // 이끼
    accent3: "B85042",  // 흙빛 붉은색 (오염·경고)
    accent4: "50808E",  // 슬레이트 (데이터)
    accent5: "D9A441",  // 황토 (금속·자원)
    accent6: "6B7A6E",  // 옅은 회녹색 (보조 글자)
    hlink: "2C5F2D",
    folHlink: "6B7A6E",
  },
};

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";              // 13.3 x 7.5 inch
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.author = "이은호 · 김시준 · 김승은 · 권희정";
pres.title = "장항제련소 오염토 정화 의사결정 대시보드";
const C = pres.SchemeColor;
const W = 13.3, H = 7.5;

// ---------- 레이아웃 ----------
pres.defineSlideMaster({
  title: "TITLE_DARK", background: { color: C.text1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 1.0, y: 2.35, w: 11.3, h: 1.5,
        fontSize: 44, bold: true, color: C.background1, align: "left", valign: "bottom", margin: 0 }, text: " " } },
    { placeholder: { options: { name: "body", type: "body", x: 1.0, y: 4.0, w: 11.3, h: 1.9,
        fontSize: 16, color: "C9D6C4", align: "left", valign: "top", margin: 0 }, text: " " } },
  ],
});

pres.defineSlideMaster({
  title: "CONTENT", background: { color: C.background1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.62, y: 0.46, w: 12.1, h: 0.82,
        fontSize: 32, bold: true, color: C.text1, align: "left", valign: "middle", margin: 0 }, text: " " } },
    { placeholder: { options: { name: "body", type: "body", x: 0.62, y: 1.26, w: 12.1, h: 0.45,
        fontSize: 15, color: "5C6B5E", align: "left", valign: "top", margin: 0 }, text: " " } },
  ],
  slideNumber: { x: 12.5, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: "A8B3A6", align: "right" },
});

pres.defineSlideMaster({
  title: "CONTENT_DARK", background: { color: C.text1 },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: 0.62, y: 0.46, w: 12.1, h: 0.82,
        fontSize: 32, bold: true, color: C.background1, align: "left", valign: "middle", margin: 0 }, text: " " } },
    { placeholder: { options: { name: "body", type: "body", x: 0.62, y: 1.26, w: 12.1, h: 0.45,
        fontSize: 15, color: "A9BBA6", align: "left", valign: "top", margin: 0 }, text: " " } },
  ],
  slideNumber: { x: 12.5, y: 7.0, w: 0.5, h: 0.3, fontSize: 10, color: "5E7060", align: "right" },
});

// ---------- 되풀이하는 모양 ----------
const shadow = () => ({ type: "outer", color: "11241A", opacity: 0.1, blur: 10, offset: 2, angle: 90 });

/** 둥근 카드 */
function card(s, x, y, w, h, fill, opts = {}) {
  s.addShape(pres.ShapeType.roundRect, {
    x, y, w, h, rectRadius: 0.12, fill: { color: fill },
    line: opts.line || { color: fill, width: 0 }, shadow: opts.shadow === false ? undefined : shadow(),
    objectName: opts.name || "card",
  });
}

/** 동그라미 안의 번호·기호 */
function badge(s, x, y, d, fill, text, color, size) {
  s.addShape(pres.ShapeType.ellipse, { x, y, w: d, h: d, fill: { color: fill }, line: { width: 0 },
    objectName: "badge" });
  s.addText(text, { x, y, w: d, h: d, align: "center", valign: "middle", margin: 0,
    fontSize: size || 13, bold: true, color: color || "FFFFFF", isTextBox: true });
}

/** 큰 숫자 + 작은 설명 */
function stat(s, x, y, w, num, unit, label, col) {
  s.addText([{ text: num, options: { fontSize: 46, bold: true, color: col } },
             { text: unit || "", options: { fontSize: 18, bold: true, color: col } }],
    { x, y, w, h: 0.78, align: "left", valign: "bottom", margin: 0, isTextBox: true });
  s.addText(label, { x, y: y + 0.80, w, h: 0.56, fontSize: 12.5, color: "5C6B5E",
    align: "left", valign: "top", margin: 0, isTextBox: true });
}

const TEAM = "이은호 · 김시준 · 김승은 · 권희정";

// =========================================================
// 1. 표지
// =========================================================
pres.addSection({ title: "여는 장" });
let s = pres.addSlide({ masterName: "TITLE_DARK", sectionTitle: "여는 장" });
s.addShape(pres.ShapeType.ellipse, { x: 9.3, y: -1.6, w: 6.4, h: 6.4, fill: { color: "17331F" },
  line: { width: 0 }, objectName: "deco-forest" });
s.addShape(pres.ShapeType.ellipse, { x: 10.8, y: 3.4, w: 3.6, h: 3.6, fill: { color: "1C3D24" },
  line: { width: 0 }, objectName: "deco-moss" });
s.addText("CCS 자연기반해법 계획 및 설계 · 브라운필드 DSS", { x: 1.0, y: 1.72, w: 11.3, h: 0.4,
  fontSize: 13, bold: true, color: C.accent2, charSpacing: 2, margin: 0, isTextBox: true });
s.addText("장항제련소 오염토\n정화 의사결정 대시보드", { placeholder: "title", lineSpacing: 52 });
s.addText([{ text: "어떤 공법으로, 얼마에, 언제까지 정화할지 한 화면에서 결정한다", options: { breakLine: true } },
           { text: TEAM, options: { fontSize: 14, color: "8FA78C" } }],
  { placeholder: "body", paraSpaceAfter: 10 });
s.addNotes("안녕하세요. 저희 조는 장항제련소 잔류 오염토 정화 사업의 의사결정을 돕는 대시보드를 만들었습니다. 오늘 7분 동안 왜 만들었는지, 무엇을 할 수 있는지, 어떤 기술이 들어갔는지 말씀드리겠습니다.");

// =========================================================
// 2. 문제
// =========================================================
pres.addSection({ title: "문제" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "문제" });
s.addText("정화 사업의 결정은 왜 어려운가", { placeholder: "title" });
s.addText("장항제련소에는 아직 356 ha, 223만 m³의 오염토가 남아 있다. 결정해야 할 것은 많고, 근거는 흩어져 있다.", { placeholder: "body" });

const PROB = [
  { ic: "⚒", t: "공법이 많다", d: "토양세척 · 안정화 · 식물정화 · 반출.\n구역마다 맞는 공법이 다르고\n조합의 수는 64가지가 된다.", c: C.accent1 },
  { ic: "₩", t: "원가·공기·기준이 얽힌다", d: "싸게 하면 늦어지고, 빨리 하면\n비싸진다. 기한을 넘기면 지체상금,\n기준 미달이면 재처리다.", c: C.accent3 },
  { ic: "?", t: "근거가 흩어져 있다", d: "제거율·단가·법정 절차가 논문과\n고시, 장항 실적에 흩어져 있어\n숫자의 출처를 따지기 어렵다.", c: C.accent4 },
];
PROB.forEach((p, i) => {
  const x = 0.62 + i * 4.12;
  card(s, x, 2.08, 3.86, 3.22, C.background2);
  badge(s, x + 0.34, 2.44, 0.62, p.c, p.ic, "FFFFFF", 20);
  s.addText(p.t, { x: x + 0.34, y: 3.24, w: 3.2, h: 0.42, fontSize: 17, bold: true, color: C.text1,
    margin: 0, isTextBox: true });
  s.addText(p.d, { x: x + 0.34, y: 3.72, w: 3.2, h: 1.3, fontSize: 13.5, color: "5C6B5E",
    lineSpacing: 20, margin: 0, isTextBox: true });
});
s.addText("→ 그래서 “이 조건이면 이 공법, 이 원가, 이 공기”를 한 화면에서 계산해 보여 주는 도구가 필요했다.",
  { x: 0.62, y: 5.62, w: 12.1, h: 0.5, fontSize: 15, bold: true, color: C.accent1, italic: true,
    margin: 0, isTextBox: true });
s.addNotes("장항제련소에는 아직 356헥타르, 223만 세제곱미터의 오염토가 남아 있습니다. 그런데 결정이 쉽지 않습니다. 공법이 네 가지고 구역마다 맞는 게 달라서 조합이 64가지입니다. 원가와 공기와 기준 달성은 서로 맞물려 있고, 근거가 되는 숫자는 논문과 고시와 장항 실적에 흩어져 있습니다.");

// =========================================================
// 3. 무엇을 만들었나 — 화면 8개
// =========================================================
pres.addSection({ title: "대시보드" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "대시보드" });
s.addText("화면 여덟 개로 끝나는 의사결정", { placeholder: "title" });
s.addText("발주 조건을 넣으면 공법 선택부터 입찰가, 정화 이후 결과, 근거 확인까지 한 흐름으로 이어진다.", { placeholder: "body" });

const SCREENS = [
  ["①", "정화 대상·최적 공정", "구역별 물량·농도와 추천 공정"],
  ["②", "상세 시뮬레이션", "몬테카를로 + 3D 타임랩스"],
  ["③", "공법별 기준 달성", "공법마다 기준에 닿을 확률"],
  ["④", "조합 비교", "64개 조합의 원가·공기·확률"],
  ["⑤", "원가·공기·입찰가", "입찰가별 손실 확률"],
  ["⑥", "공정 중 주의사항", "공정 계획과 공사 중 유출수"],
  ["⑦", "정화 결과", "금속 재순환 + 주민 건강 영향"],
  ["⑧", "근거·가정", "모든 계수의 출처와 검증 기록"],
];
SCREENS.forEach((p, i) => {
  const col = i % 4, row = Math.floor(i / 4);
  const x = 0.62 + col * 3.11, y = 2.00 + row * 2.08;
  card(s, x, y, 2.90, 1.80, C.background2);
  badge(s, x + 0.26, y + 0.26, 0.46, row === 0 ? C.accent1 : C.accent4, p[0], "FFFFFF", 14);
  s.addText(p[1], { x: x + 0.82, y: y + 0.24, w: 1.92, h: 0.5, fontSize: 13.5, bold: true,
    color: C.text1, margin: 0, valign: "middle", isTextBox: true });
  s.addText(p[2], { x: x + 0.26, y: y + 0.86, w: 2.46, h: 0.82, fontSize: 11.5, color: "5C6B5E",
    lineSpacing: 16, margin: 0, isTextBox: true });
});
s.addText("사이드바에서 물량·농도·기한·법정 경로를 바꾸면 여덟 화면이 한꺼번에 다시 계산된다.",
  { x: 0.62, y: 6.28, w: 12.1, h: 0.44, fontSize: 14, color: C.accent1, bold: true, italic: true,
    margin: 0, isTextBox: true });
s.addNotes("저희가 만든 것은 화면 여덟 개짜리 대시보드입니다. 왼쪽 사이드바에서 발주 조건을 바꾸면 여덟 화면이 전부 다시 계산됩니다. 하나씩 보여 드리겠습니다.");

// =========================================================
// 4. ① 정화 대상·최적 공정
// =========================================================
pres.addSection({ title: "기능" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "기능" });
s.addText("① 우선순위만 고르면 최적 공정이 나온다", { placeholder: "title" });
s.addText("비용 중심 · 기간 중심 · 정책 중심 가운데 하나만 누르면, 구역별 추천 공법과 총원가·공기가 바로 바뀐다.", { placeholder: "body" });
card(s, 0.62, 1.92, 7.88, 4.62, C.background2, { name: "shot-frame" });
s.addImage({ path: img("00_opt.png"), x: 0.74, y: 2.04, w: 7.64, h: 4.38, sizing: { type: "cover", w: 7.64, h: 4.38 }, rounding: false });
const F1 = [
  ["비소 추정 지도", "장항 실측 110점에 위성 숲 비율을 더한 회귀로 구역별 농도를 추정한다."],
  ["구역별 추천 공정", "농도·깊이·물량을 보고 세척·안정화·식물정화·반출 가운데 고른다."],
  ["한눈에 보기", "끝나는 시점, 드는 돈, 기준 달성 확률, 흙 1 m³당 단가를 함께 띄운다."],
];
F1.forEach((f, i) => {
  const y = 2.02 + i * 1.56;
  badge(s, 8.82, y, 0.40, C.accent1, String(i + 1), "FFFFFF", 12);
  s.addText(f[0], { x: 9.36, y: y - 0.04, w: 3.4, h: 0.4, fontSize: 15, bold: true, color: C.text1,
    margin: 0, valign: "middle", isTextBox: true });
  s.addText(f[1], { x: 9.36, y: y + 0.42, w: 3.4, h: 1.0, fontSize: 12.5, color: "5C6B5E",
    lineSpacing: 18, margin: 0, isTextBox: true });
});
s.addNotes("첫 화면입니다. 비용 중심, 기간 중심, 정책 중심 중에 하나만 누르면 됩니다. 그러면 구역별로 어떤 공법을 쓸지, 총 얼마가 들고 몇 개월이 걸리는지가 바로 나옵니다. 지도의 농도는 장항 실측 110점에 위성 숲 비율을 더한 회귀로 추정한 값입니다.");

// =========================================================
// 5. ② 상세 시뮬레이션
// =========================================================
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "기능" });
s.addText("② 착공부터 식생 정착까지 미리 돌려 본다", { placeholder: "title" });
s.addText("날마다 공정을 따라가는 몬테카를로 시뮬레이션. 결과를 3D 타임랩스로 눈으로 확인한다.", { placeholder: "body" });
card(s, 4.80, 1.92, 7.88, 4.62, C.background2, { name: "shot-frame" });
s.addImage({ path: img("01_sim.png"), x: 4.92, y: 2.04, w: 7.64, h: 4.38, sizing: { type: "cover", w: 7.64, h: 4.38 }, rounding: false });
const F2 = [
  ["30년 일강수를 넣는다", "비 오는 날은 굴착이 멈춘다. 장항 30년 실제 강수 기록을 그대로 쓴다."],
  ["병목을 찾는다", "야적장·세척 플랜트·반출 차량 중 어디서 막히는지 보여 준다."],
  ["준공 시점이 분포로 나온다", "“36개월”이 아니라 “36개월 안에 끝날 확률 53%”로 답한다."],
];
F2.forEach((f, i) => {
  const y = 2.02 + i * 1.56;
  badge(s, 0.62, y, 0.40, C.accent4, String(i + 1), "FFFFFF", 12);
  s.addText(f[0], { x: 1.16, y: y - 0.04, w: 3.4, h: 0.4, fontSize: 15, bold: true, color: C.text1,
    margin: 0, valign: "middle", isTextBox: true });
  s.addText(f[1], { x: 1.16, y: y + 0.42, w: 3.4, h: 1.0, fontSize: 12.5, color: "5C6B5E",
    lineSpacing: 18, margin: 0, isTextBox: true });
});
s.addNotes("두 번째 화면은 상세 시뮬레이션입니다. 공정을 하루 단위로 따라갑니다. 비 오는 날은 굴착이 멈추는데, 장항의 30년치 실제 강수 기록을 그대로 넣었습니다. 그래서 준공 시점이 하나의 숫자가 아니라 분포로 나옵니다. 지금 조건에서는 36개월 안에 끝날 확률이 53퍼센트로 나옵니다. 아래쪽은 그 결과를 3D 타임랩스로 보여 주는 화면입니다.");

// =========================================================
// 6. ③④⑤ 비교와 입찰
// =========================================================
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "기능" });
s.addText("③④⑤ 64개 조합을 비교하고 입찰가를 정한다", { placeholder: "title" });
s.addText("공법별 기준 달성 확률 → 구역 × 공법 조합 비교 → 입찰가별 손실 확률까지 이어진다.", { placeholder: "body" });
[["03_combo.png", "④ 조합 비교", "가로축 원가, 세로축 기준·기한 달성 확률.\n왼쪽 위에 가까울수록 좋은 조합이다.", 0.62],
 ["04_cost.png", "⑤ 원가·공기·입찰가", "지체상금까지 넣어 입찰가별로\n손해 볼 확률을 계산한다.", 6.72]].forEach((p) => {
  card(s, p[3], 1.92, 5.96, 2.92, C.background2, { name: "shot-frame" });
  s.addImage({ path: img(p[0]), x: p[3] + 0.12, y: 2.04, w: 5.72, h: 2.68, sizing: { type: "cover", w: 5.72, h: 2.68 } });
  s.addText(p[1], { x: p[3], y: 5.02, w: 5.96, h: 0.42, fontSize: 17, bold: true, color: C.accent1,
    margin: 0, isTextBox: true });
  s.addText(p[2], { x: p[3], y: 5.48, w: 5.96, h: 0.9, fontSize: 13.5, color: "5C6B5E",
    lineSpacing: 20, margin: 0, isTextBox: true });
});
s.addText("③ 공법별 기준 달성 화면에서는 세척·안정화·식물정화·반출이 각각 기준에 닿을 확률을 문헌 효율 범위로 계산해 보여 준다.",
  { x: 0.62, y: 6.46, w: 12.1, h: 0.44, fontSize: 13.5, color: C.accent4, italic: true,
    margin: 0, isTextBox: true });
s.addNotes("세 번째부터 다섯 번째 화면은 비교와 입찰입니다. 공법마다 기준에 닿을 확률을 먼저 보고, 구역과 공법을 엮은 64개 조합을 원가와 달성 확률로 비교합니다. 마지막으로 지체상금까지 넣어서 입찰가별로 손해 볼 확률을 계산합니다.");

// =========================================================
// 7. ⑦ 정화 결과
// =========================================================
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "기능" });
s.addText("⑦ 정화를 마치면 무엇이 남는가", { placeholder: "title" });
s.addText("버리는 흙이 아니라 되찾는 자원으로, 그리고 주민 건강이 얼마나 나아지는지로 답한다.", { placeholder: "body" });
[["06_rec.png", "♻", "금속 재순환", "흙에서 되찾는 구리·납·아연의 양과 값, 다시 쓰는 흙의 양을 산출한다. 반출 폐기물이 줄어드는 만큼이 그대로 이득이 된다.", C.accent5, 0.62],
 ["06_health.png", "❤", "건강 영향", "정화 전·공사 중·복원 후의 주민 노출 수준을 비교한다. 3D 인체 모형에 어느 장기와 관련이 보고됐는지 함께 표시한다.", C.accent3, 6.72]].forEach((p) => {
  card(s, p[5], 1.92, 5.96, 4.58, C.background2, { name: "shot-frame" });
  s.addImage({ path: img(p[0]), x: p[5] + 0.12, y: 2.04, w: 5.72, h: 2.62, sizing: { type: "cover", w: 5.72, h: 2.62 } });
  badge(s, p[5] + 0.26, 4.84, 0.48, p[4], p[1], "FFFFFF", 16);
  s.addText(p[2], { x: p[5] + 0.88, y: 4.82, w: 4.8, h: 0.52, fontSize: 17, bold: true, color: C.text1,
    margin: 0, valign: "middle", isTextBox: true });
  s.addText(p[3], { x: p[5] + 0.26, y: 5.44, w: 5.48, h: 0.96, fontSize: 13, color: "5C6B5E",
    lineSpacing: 19, margin: 0, isTextBox: true });
});
s.addNotes("일곱 번째 화면은 정화 결과입니다. 두 가지를 보여 줍니다. 하나는 흙에서 되찾는 금속입니다. 구리, 납, 아연의 양과 값을 계산합니다. 다른 하나는 건강 영향입니다. 정화 전과 공사 중, 복원 후의 주민 노출 수준을 비교하고, 3D 인체 모형으로 어느 장기와 관련이 보고됐는지 보여 줍니다.");

// =========================================================
// 8. ⑧ 근거 — 숫자를 믿을 수 있게
// =========================================================
pres.addSection({ title: "신뢰" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "신뢰" });
s.addText("화면의 숫자는 어디서 왔는가", { placeholder: "title" });
s.addText("수치를 하나 넣을 때마다 출처를 등록하고, 그 수치를 만들지 않은 다른 대화에서 따로 검증했다.", { placeholder: "body" });
card(s, 0.62, 1.96, 12.06, 1.92, C.background2, { shadow: true });
[["171", "개", "등록된 수치\n(그중 24개는 ‘목업’으로 표시)", C.accent1, 0.98],
 ["162", "건", "출처 문헌·고시·실적", C.accent4, 4.00],
 ["325", "건", "검증 판정 기록", C.accent5, 7.02],
 ["148", "개", "자동 테스트 (전부 통과)", C.accent3, 10.04]].forEach((p) =>
  stat(s, p[4], 2.16, 2.9, p[0], p[1], p[2], p[3]));

card(s, 0.62, 4.16, 7.88, 2.36, C.background2, { name: "shot-frame" });
s.addImage({ path: img("07_src.png"), x: 0.74, y: 4.28, w: 7.64, h: 2.12, sizing: { type: "cover", w: 7.64, h: 2.12 } });
s.addText("규칙 세 가지", { x: 8.82, y: 4.22, w: 3.9, h: 0.42, fontSize: 17, bold: true,
  color: C.accent1, margin: 0, isTextBox: true });
s.addText([
  { text: "수치를 만든 대화가 아닌 곳에서 검증한다", options: { bullet: true, breakLine: true } },
  { text: "출처가 없으면 화면에 ‘목업’이라고 쓴다", options: { bullet: true, breakLine: true } },
  { text: "검증을 통과해야 CI가 통과한다", options: { bullet: true } },
], { x: 8.82, y: 4.74, w: 3.9, h: 1.7, fontSize: 13, color: "41513F", paraSpaceAfter: 9,
  lineSpacing: 18, margin: 0, isTextBox: true });
s.addNotes("이게 저희가 가장 공을 들인 부분입니다. 화면에 뜨는 수치 171개를 전부 레지스트리에 등록했고, 출처 162건을 달았습니다. 그리고 중요한 건, 수치를 만든 대화가 아닌 다른 대화에서 적대적 검증 에이전트를 돌려 325건의 판정을 기록했다는 점입니다. 출처를 못 찾은 건 화면에 목업이라고 표시합니다.");

// =========================================================
// 9. 들어간 기술
// =========================================================
pres.addSection({ title: "기술" });
s = pres.addSlide({ masterName: "CONTENT_DARK", sectionTitle: "기술" });
s.addText("무슨 기술이 들어갔나", { placeholder: "title" });
s.addText("공간분석 · 확률 모형 · 환경공학 · 웹 시각화 · 데이터 신뢰성 · 협업 엔지니어링", { placeholder: "body" });
const SKILL = [
  ["공간 분석", "2E4A34", C.accent2, "크리깅(PyKrige) · 가우시안 플룸 회귀 ·\nESA WorldCover 숲 비율 · 좌표계 변환"],
  ["확률·최적화", "2E4A34", C.accent2, "몬테카를로 공정 시뮬 · 64개 조합 비교 ·\nTOPSIS 다기준 의사결정 · 장비 대수 산정"],
  ["환경공학", "2E4A34", C.accent2, "세척·안정화·식물정화·반출 제거율 ·\n토양환경보전법 제73조 · 건강 위해도"],
  ["웹·3D 시각화", "2E4A34", C.accent2, "Streamlit · Plotly · pydeck 지도 ·\nthree.js 3D 타임랩스 · HuBMAP 인체 모형"],
  ["데이터 신뢰성", "2E4A34", C.accent2, "출처 레지스트리 · RAG 검색 ·\n적대적 검증 에이전트 · CI 검증 게이트"],
  ["협업 엔지니어링", "2E4A34", C.accent2, "Git 브랜치→PR→CI(GitHub Actions) ·\n키 유출 검사 · pytest 148개"],
];
SKILL.forEach((p, i) => {
  const col = i % 3, row = Math.floor(i / 3);
  const x = 0.62 + col * 4.12, y = 1.98 + row * 2.42;
  card(s, x, y, 3.86, 2.14, p[1], { shadow: false });
  s.addShape(pres.ShapeType.roundRect, { x: x + 0.30, y: y + 0.28, w: 0.16, h: 0.16, rectRadius: 0.08,
    fill: { color: p[2] }, line: { width: 0 }, objectName: "dot" });
  s.addText(p[0], { x: x + 0.60, y: y + 0.16, w: 3.0, h: 0.42, fontSize: 17, bold: true,
    color: "FFFFFF", margin: 0, valign: "middle", isTextBox: true });
  s.addText(p[3], { x: x + 0.30, y: y + 0.76, w: 3.28, h: 1.2, fontSize: 12.5, color: "B9CCB4",
    lineSpacing: 19, margin: 0, isTextBox: true });
});
s.addText("코드 9,100줄 · 모듈 36개 · 화면 8개 · 커밋 33개", { x: 0.62, y: 6.78, w: 12.1, h: 0.4,
  fontSize: 13, color: C.accent2, bold: true, margin: 0, isTextBox: true });
s.addNotes("들어간 기술은 여섯 갈래입니다. 공간 분석은 크리깅과 플룸 회귀로 농도 지도를 만들었고, 확률 모형은 몬테카를로와 TOPSIS를 썼습니다. 환경공학 쪽은 공법별 제거율과 토양환경보전법 법정 절차를 코드로 옮겼고, 시각화는 Streamlit에 three.js 3D를 붙였습니다. 데이터 신뢰성은 방금 말씀드린 검증 체계고, 마지막은 브랜치와 PR, CI를 쓴 협업 방식입니다.");

// =========================================================
// 10. 어떻게 만들었나
// =========================================================
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "기술" });
s.addText("다섯 번 갈아엎으며 만들었다", { placeholder: "title" });
s.addText("main에 바로 올리지 않는다. 브랜치 → PR → CI → 리뷰를 지켰고, 버전마다 피드백을 반영했다.", { placeholder: "body" });
const VER = [
  ["v1", "재자연화 로드맵", "구역·대안 비교, 유출 경로, 3D 현장"],
  ["v2", "견적·입찰 도구로", "비소 추정 지도, 공정 시뮬레이션"],
  ["v3", "목적함수 최적화", "자원 재순환, 건강 영향, 한 화면 고정"],
  ["v4", "법정 절차 반영", "제73조 경로, 세척 제거율 장항 실적 보정"],
  ["v5", "읽기 쉽게", "화면 8개로 재구성, 밝은 테마, 공학 재검토"],
];
VER.forEach((p, i) => {
  const x = 0.62 + i * 2.46;
  const on = i === 4;
  card(s, x, 2.20, 2.26, 2.82, on ? C.accent1 : C.background2, { shadow: true });
  s.addText(p[0], { x: x + 0.24, y: 2.42, w: 1.8, h: 0.5, fontSize: 24, bold: true,
    color: on ? "FFFFFF" : C.accent1, margin: 0, isTextBox: true });
  s.addText(p[1], { x: x + 0.24, y: 3.00, w: 1.8, h: 0.62, fontSize: 14, bold: true,
    color: on ? "FFFFFF" : C.text1, lineSpacing: 18, margin: 0, isTextBox: true });
  s.addText(p[2], { x: x + 0.24, y: 3.70, w: 1.8, h: 1.1, fontSize: 11.5,
    color: on ? "DCE8D6" : "5C6B5E", lineSpacing: 16, margin: 0, isTextBox: true });
});
card(s, 0.62, 5.40, 12.06, 1.16, C.background2, { shadow: false });
s.addText([
  { text: "되짚어 고친 것들  ", options: { bold: true, color: C.accent3 } },
  { text: "세척 원가 이중 계상(장항 정화단가에 이미 불합격토 처리비가 들어 있었다) · 세척 제거율을 장항 실적으로 보정 · 제73조 경로에서 안정화의 기준 달성 판정 · 계산 감사 R01~R10, 공학 재검토 E01~E06 반영",
    options: { color: "41513F" } },
], { x: 0.92, y: 5.58, w: 11.46, h: 0.84, fontSize: 12.5, lineSpacing: 19, margin: 0, isTextBox: true });
s.addNotes("만드는 과정도 짧게 말씀드리면, 다섯 번 갈아엎었습니다. main에는 바로 올리지 않고 브랜치를 따서 PR을 올리고 CI를 통과시킨 다음 머지했습니다. 중간에 계산 오류도 여러 개 잡았습니다. 예를 들어 세척 원가를 이중으로 계상하고 있었는데, 장항 정화단가에 이미 불합격토 처리비가 들어 있다는 걸 뒤늦게 확인하고 고쳤습니다.");

// =========================================================
// 11. 한계와 다음
// =========================================================
pres.addSection({ title: "맺는 장" });
s = pres.addSlide({ masterName: "CONTENT", sectionTitle: "맺는 장" });
s.addText("아직 못 한 것", { placeholder: "title" });
s.addText("솔직하게 적어 둔다. 숨기면 쓰는 사람이 잘못 믿는다.", { placeholder: "body" });
const LIM = [
  ["목업 수치 24개", "출처를 아직 못 찾은 계수는 화면에 ‘목업’이라고 표시해 두었다. 실적 자료를 받으면 바로 교체된다.", C.accent3],
  ["농도 지도는 추정", "장항 실측 110점으로 맞춘 회귀다. 시추 자료가 더 들어오면 구역 경계가 달라질 수 있다.", C.accent4],
  ["현장 검증 전", "공정 시뮬레이션의 장비 생산성은 문헌 범위다. 실제 현장 일보와 맞춰 보는 단계가 남았다.", C.accent5],
];
LIM.forEach((p, i) => {
  const y = 2.10 + i * 1.46;
  card(s, 0.62, y, 7.60, 1.24, C.background2, { shadow: false });
  badge(s, 0.92, y + 0.33, 0.58, p[2], "!", "FFFFFF", 18);
  s.addText(p[0], { x: 1.70, y: y + 0.18, w: 6.3, h: 0.38, fontSize: 16, bold: true, color: C.text1,
    margin: 0, isTextBox: true });
  s.addText(p[1], { x: 1.70, y: y + 0.58, w: 6.3, h: 0.56, fontSize: 12.5, color: "5C6B5E",
    lineSpacing: 17, margin: 0, isTextBox: true });
});
card(s, 8.52, 2.10, 4.16, 4.44, C.accent1, { shadow: true });
s.addText("다음 단계", { x: 8.82, y: 2.38, w: 3.6, h: 0.44, fontSize: 19, bold: true, color: "FFFFFF",
  margin: 0, isTextBox: true });
s.addText([
  { text: "장항 실제 공사 일보와 공정 시뮬 맞춰 보기", options: { bullet: true, breakLine: true } },
  { text: "목업 24개를 실적 단가로 교체", options: { bullet: true, breakLine: true } },
  { text: "구역 경계를 시추 자료로 다시 긋기", options: { bullet: true, breakLine: true } },
  { text: "발주처 담당자 대상 사용성 점검", options: { bullet: true, breakLine: true } },
  { text: "Streamlit Cloud 공개 배포", options: { bullet: true } },
], { x: 8.82, y: 2.98, w: 3.6, h: 3.3, fontSize: 13.5, color: "E3EEDD", paraSpaceAfter: 12,
  lineSpacing: 19, margin: 0, isTextBox: true });
s.addNotes("한계도 적어 두었습니다. 출처를 아직 못 찾은 계수 24개는 화면에 목업이라고 표시했습니다. 농도 지도는 실측 110점으로 맞춘 추정이고, 공정 시뮬레이션의 장비 생산성은 문헌 범위라서 실제 현장 일보와 맞춰 보는 단계가 남았습니다.");

// =========================================================
// 12. 마무리
// =========================================================
s = pres.addSlide({ masterName: "TITLE_DARK", sectionTitle: "맺는 장" });
s.addShape(pres.ShapeType.ellipse, { x: -2.0, y: 3.6, w: 7.0, h: 7.0, fill: { color: "17331F" },
  line: { width: 0 }, objectName: "deco-forest" });
s.addText("정리하면", { x: 1.0, y: 1.72, w: 11.3, h: 0.4, fontSize: 13, bold: true,
  color: C.accent2, charSpacing: 2, margin: 0, isTextBox: true });
s.addText("“얼마가 들까”가 아니라\n“이 조건이면 이 공법”까지 답한다", { placeholder: "title", lineSpacing: 52 });
s.addText([
  { text: "공법 선택 · 원가 · 공기 · 입찰가 · 정화 이후 결과를 한 화면에서, 숫자마다 출처를 달아서.", options: { breakLine: true } },
  { text: TEAM, options: { fontSize: 14, color: "8FA78C" } },
], { placeholder: "body", paraSpaceAfter: 10 });
s.addText("감사합니다", { x: 8.9, y: 5.62, w: 3.4, h: 0.6, fontSize: 22, bold: true,
  color: C.accent2, align: "right", margin: 0, isTextBox: true });
s.addNotes("정리하면, 저희 대시보드는 얼마가 들지만 답하는 게 아니라 이 조건이면 이 공법으로 이 원가에 이 기간이라고 답합니다. 그리고 그 숫자마다 출처가 달려 있습니다. 감사합니다.");

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  console.log("wrote", OUT);
})();
