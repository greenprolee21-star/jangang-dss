"""화면 꾸미기: 글꼴·카드·머리 배너·범례·Plotly 테마."""
import plotly.graph_objects as go
import plotly.io as pio

CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');
/* 색: 21st.dev 'Modern Minimal' 테마의 light 값 (background·card·foreground·primary·accent·border·muted·sidebar·
   destructive·radius). --mint는 예전 이름 그대로 두고 primary(파랑)를 뜻한다. 테마에 없는 '좋음' 색은 --good(초록) */
:root{--bg:#ffffff; --panel:#ffffff; --panel2:#f3f4f6; --sidebar:#f9fafb; --muted:#f9fafb;
  --line:#e5e7eb; --line2:#e5e7eb; --radius:0.375rem;
  --ink:#333333; --sub:#4b5563; --mute:#6b7280;
  --accent:#3b82f6; --accent-soft:#e0f2fe; --accent-ink:#1e3a8a; --good:#16a34a;
  --mint:var(--accent); --purple:#8b5cf6; --pink:#ec4899; --lime:#84cc16; --blue:#3b82f6; --amber:#f59e0b; --red:#ef4444;}
/* 글꼴: 테마는 Inter. Pretendard는 영문·숫자가 Inter 기반이고 한글까지 있어 그대로 쓴다 */
html, body, [class*="css"], .stMarkdown, .stText, button, input, select, textarea {
  font-family:'Pretendard','Inter',-apple-system,'Segoe UI',sans-serif !important; letter-spacing:-0.01em;}
.stApp, [data-testid="stAppViewContainer"] {background:var(--bg) !important;}
[data-testid="stHeader"] {background:transparent !important;}
.block-container {padding-top:2.5rem; padding-bottom:0; max-width:1420px;}
section[data-testid="stSidebar"] {background:var(--sidebar); border-right:1px solid var(--line);}
section[data-testid="stSidebar"] * {color:var(--sub);}
section[data-testid="stSidebar"] h1, section[data-testid="stSidebar"] h2, section[data-testid="stSidebar"] h3 {color:var(--ink);}
/* 사이드바: 묶음 제목 + 일정한 간격 + 짧은 라벨 (화면마다 그 화면이 쓰는 묶음만 보인다) */
section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding:1.1rem 1.15rem 2rem;}
section[data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap:.7rem;}
.sb-title {font-size:1rem; font-weight:800; color:var(--ink) !important; letter-spacing:-.02em; margin:0 0 2px;}
.sb-h {font-size:.72rem; font-weight:700; color:var(--accent-ink) !important; letter-spacing:.02em;
  border-top:1px solid var(--line); padding-top:14px; margin:12px 0 4px; display:flex; justify-content:space-between;
  align-items:baseline;}
.sb-h span {font-size:.68rem; font-weight:500; color:var(--mute) !important; letter-spacing:0;}
section[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {font-size:.84rem !important; font-weight:600;
  color:var(--ink) !important; line-height:1.35;}
section[data-testid="stSidebar"] [role="radiogroup"] {gap:.15rem .9rem;}
section[data-testid="stSidebar"] [role="radiogroup"] label p {font-size:.84rem !important; font-weight:400 !important;
  color:var(--sub) !important;}
section[data-testid="stSidebar"] [data-testid="stSliderTickBarMin"],
section[data-testid="stSidebar"] [data-testid="stSliderTickBarMax"] {font-size:.68rem; color:var(--mute) !important;}
section[data-testid="stSidebar"] [data-testid="stThumbValue"] {font-size:.74rem; font-weight:700;}
section[data-testid="stSidebar"] .stToggle label p {font-size:.84rem !important; font-weight:500 !important;
  color:var(--ink) !important;}
section[data-testid="stSidebar"] .capi {font-size:.74rem; line-height:1.5; margin:0; padding:7px 9px;
  background:var(--accent-soft); border-radius:6px; color:var(--accent-ink) !important;}
section[data-testid="stSidebar"] .capi * {color:var(--accent-ink) !important;}
section[data-testid="stSidebar"] [data-testid="stNumberInput"] input {font-size:.86rem; height:2.1rem;}
/* 표 (app.table): 머리 회색 띠, 행 사이 옅은 선, 숫자 오른쪽 정렬 */
.dtab {overflow-x:auto; border:1px solid var(--line); border-radius:8px; margin:2px 0 10px; background:var(--panel);}
.dtab table {width:100%; border-collapse:collapse; font-size:.82rem; line-height:1.45;}
.dtab th {background:var(--panel2); color:var(--sub) !important; font-weight:600; font-size:.75rem; text-align:left;
  padding:8px 12px; border-bottom:1px solid var(--line); white-space:nowrap;}
.dtab td {padding:8px 12px; border-bottom:1px solid #f1f3f5; color:var(--ink); vertical-align:top;}
.dtab tbody tr:last-child td {border-bottom:none;}
.dtab tbody tr:hover td {background:#f8fafc;}
/* 표 대신 쓰는 부품 (app.zchip·met·bar_table·cand_cards): 구역 색 칩 + 공법·장비 이모지, 수치 칸, 막대 칸 */
.zchip {display:inline-flex; align-items:center; gap:4px; padding:2px 9px 2px 7px; margin:0 4px 4px 0; border-radius:999px;
  font-size:12.5px; font-weight:700; color:var(--ink); border:1px solid var(--line); background:var(--panel2); white-space:nowrap;}
.tag2 {display:inline-block; font-size:11.5px; font-weight:700; padding:2px 8px; border-radius:999px; white-space:nowrap;
  background:var(--panel2); color:var(--sub) !important; margin:0 3px 3px 0;}
.tag2.ok {background:#dcfce7; color:#166534 !important;} .tag2.no {background:#fee2e2; color:#991b1b !important;}
.tag2.now {background:var(--accent-soft); color:var(--accent-ink) !important;}
.cands {display:flex; flex-direction:column; gap:8px; margin:2px 0 12px;}
.cand {display:grid; grid-template-columns:36px minmax(230px,1.15fr) minmax(0,3fr); gap:14px; align-items:center;
  padding:11px 14px; border:1px solid var(--line); border-radius:10px; background:var(--panel);}
.cand.on {border-color:rgba(59,130,246,.55); background:rgba(59,130,246,.05);}
.cand .rk {width:32px; height:32px; border-radius:50%; display:flex; align-items:center; justify-content:center;
  font-weight:800; font-size:14px; background:var(--panel2); color:var(--sub) !important;}
.cand.on .rk {background:var(--accent); color:#fff !important;}
.cand .eq {font-size:12px; color:var(--mute); margin-top:1px; line-height:1.6;}
.mets {display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:8px;}
.met {padding:3px 0 3px 10px; border-left:2px solid var(--line); min-width:0;}
.met b {display:block; font-size:16px; font-weight:800; color:var(--ink); line-height:1.25; font-variant-numeric:tabular-nums;
  white-space:nowrap;}
.met b small {font-size:11.5px; font-weight:600; color:var(--sub); margin-left:2px;}
.met span {display:block; font-size:11.5px; color:var(--mute); margin-top:1px;}
.met.ok {border-left-color:#86efac;} .met.ok b {color:var(--good);}
.met.warn {border-left-color:#fca5a5;} .met.warn b {color:var(--red);}
@media (max-width:1000px){.cand{grid-template-columns:32px minmax(0,1fr);} .cand .mets{grid-column:1 / -1;
  grid-template-columns:repeat(3,minmax(0,1fr));}}
.zmx {display:grid; gap:12px; margin:2px 0 10px;}
.zcol {border:1px solid var(--line); border-radius:10px; background:var(--panel); overflow:hidden;}
.zcol .zh {padding:10px 14px 9px; border-bottom:1px solid var(--line);}
.zcol .zn {font-weight:800; font-size:15px;} .zcol .zd {font-size:12px; color:var(--mute); margin-top:1px;}
.mline {display:flex; gap:10px; align-items:flex-start; padding:10px 14px; border-bottom:1px solid #f1f3f5;}
.mline:last-child {border-bottom:none;}
.mline .mi {font-size:17px; width:30px; min-width:30px; height:30px; border-radius:8px; background:var(--panel2);
  display:flex; align-items:center; justify-content:center;}
.mline .mb {flex:1; min-width:0;}
.mline .mt {font-size:12px; color:var(--mute); font-weight:600;}
.mline .mv {font-size:15px; font-weight:800; color:var(--ink); margin:1px 0 3px;}
.mline .mv small {font-size:12px; font-weight:600; color:var(--sub); margin-left:3px;}
.split {display:flex; height:7px; border-radius:4px; overflow:hidden; margin:5px 0 3px; background:var(--panel2);}
.split i {display:block; height:100%;}
@media (max-width:900px){.zmx{grid-template-columns:minmax(0,1fr) !important;}}
.dtab.bt th {white-space:normal; vertical-align:bottom; line-height:1.3;}
.dtab.bt td {vertical-align:middle;}
.dtab .zt {font-size:.74rem; color:var(--mute); font-weight:500; margin-left:4px;}
.dtab td.bc {min-width:78px; padding-top:5px; padding-bottom:5px; vertical-align:middle;}
.cb {position:relative; height:24px; display:flex; align-items:center; justify-content:flex-end; padding-right:6px;
  font-variant-numeric:tabular-nums;}
.cb i {position:absolute; left:0; top:4px; bottom:4px; border-radius:4px; background:#dbeafe;}
.cb span {position:relative; font-weight:600;}
.cb.best span {color:var(--good); font-weight:800;} .cb.best i {background:#bbf7d0;}
/* 맨 위 대시보드 제목 */
.apptitle {padding:2px 0 12px; margin-bottom:10px; border-bottom:1px solid var(--line);}
.apptitle .at1 {font-size:1.35rem; font-weight:800; color:var(--ink) !important; letter-spacing:-.02em;}
.apptitle .at2 {font-size:.86rem; color:var(--sub) !important; margin-top:3px;}
/* ① 적용 공정 박스 */
.pgrid {display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin:4px 0 6px;}
@media (max-width:1000px){.pgrid{grid-template-columns:repeat(2,minmax(0,1fr));}}
.pbox {border:1px solid var(--line); border-radius:12px; padding:16px 16px 12px; background:var(--panel);
  display:flex; flex-direction:column; gap:10px; transition:transform .2s ease, box-shadow .2s ease, border-color .2s ease;}
.pbox:hover {transform:translateY(-3px); box-shadow:0 10px 24px rgba(17,24,39,.08); border-color:rgba(59,130,246,.45);}
.pbox .ph {display:flex; gap:12px; align-items:center;}
.pbox .em {font-size:26px; width:50px; height:50px; min-width:50px; border-radius:14px; display:flex; align-items:center;
  justify-content:center; background:var(--panel2);}
.pbox .nm {font-weight:800; font-size:1rem; color:var(--ink); margin-bottom:3px;}
.pbox .tag {display:inline-block; font-size:.7rem; font-weight:700; padding:2px 8px; border-radius:999px;
  background:var(--accent-soft); color:var(--accent-ink) !important;}
.pbox .tag.warn {background:#fef3c7; color:#92400e !important;}
.pbox .ds {font-size:.82rem; color:var(--sub); line-height:1.55; min-height:2.6em;}
.pbox ul {margin:0; padding:0; list-style:none; font-size:.78rem;}
.pbox li {display:block; border-top:1px dashed var(--line); padding:6px 0 5px;
  color:var(--mute);}
.pbox li span {display:block; font-size:.7rem; color:var(--mute);}
.pbox li b {display:block; color:var(--ink); font-weight:700; font-size:.86rem; margin-top:1px;}
.row .tt .zt {font-size:.74rem; font-weight:500; color:var(--mute); margin-left:4px;}
h1,h2,h3,h4,p,span,label,div {color:var(--ink);}
/* 카드 */
.card,.kpi,.mc,.zc,.verdict,.panel,.fac,.hero,.empty,.kvbox {background:var(--panel); border:1px solid var(--line);
  border-radius:6px; box-shadow:none;}
.hero {padding:22px 26px; margin-bottom:14px;
  background:radial-gradient(900px 300px at 85% -40%, rgba(59,130,246,.10), transparent 60%),
             radial-gradient(700px 260px at 5% 120%, rgba(167,139,250,.10), transparent 60%), var(--panel);}
.hero h1 {font-size:1.7rem; font-weight:800; margin:0 0 6px; color:var(--ink);}
.hero p {font-size:.97rem; color:var(--sub); margin:0; max-width:900px;}
.chips {margin-top:12px;}
.chip {display:inline-block; font-size:.74rem; padding:4px 9px; border-radius:8px; margin:0 5px 5px 0;
  background:var(--panel2); border:1px solid var(--line); color:var(--sub); font-weight:600;}
.chip.real {border-color:rgba(18,184,134,.4); color:var(--good);}
.chip.mock {border-color:rgba(251,191,36,.4); color:var(--amber);}
.cards {display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; margin:4px 0 8px;}
@media (max-width:900px){.cards{grid-template-columns:repeat(2,minmax(0,1fr));}}
.card {padding:11px 15px;}
.card .k {font-size:.78rem; color:var(--mute); margin-bottom:6px; font-weight:600;}
.card .v {font-size:1.4rem; font-weight:800; color:var(--ink); line-height:1.1;}
.card .s {font-size:.74rem; color:var(--mute); margin-top:6px;}
.card .s:empty {display:none;}
.card .v .u {font-size:.9rem; font-weight:600; color:var(--sub); margin-left:3px;}
.q {font-size:1.3rem; font-weight:800; color:var(--ink); margin:8px 0 4px;}
.lead {color:var(--sub); margin-bottom:12px; font-size:.93rem;}
.panel {padding:14px 16px;}
.legend-bar {height:9px; border-radius:999px; margin:6px 0 4px;}
.legend-ticks {display:flex; justify-content:space-between; font-size:.72rem; color:var(--mute);}
.tip {padding:11px 14px; margin:6px 0; background:rgba(59,130,246,.07); border:1px solid rgba(59,130,246,.2);
  border-radius:8px; color:var(--sub); font-size:.88rem;}
.fac {padding:14px 16px; margin-bottom:10px;} .fac h4 {margin:0 0 6px; font-size:1rem;} .fac .meta {font-size:.8rem; color:var(--mute);}
div[data-testid="stDataFrame"] {border-radius:8px; overflow:hidden; border:1px solid var(--line);}
/* 제목·수치 */
.t-eyebrow {font-size:13px; font-weight:700; color:var(--mute); letter-spacing:.02em;}
.t-eyebrow.blue {color:var(--mint);}
.t-meta {font-size:12px; color:var(--mute); margin-top:2px;}
.t-title {font-size:27px; line-height:1.35; font-weight:800; color:var(--ink); margin:6px 0 8px;}
.t-title b {color:var(--mint); font-weight:800;}
.t-sub {font-size:15px; color:var(--sub); margin-bottom:12px; cursor:help;}
.t-sub.ok {color:var(--good);} .t-sub.warn {color:var(--red);}
.t-sub b {color:var(--ink);}
.t-hint {font-size:12.5px; color:var(--mute); margin-top:8px; cursor:help;} .t-hint b {color:var(--mint);}
.sec-h {font-size:13px; font-weight:700; color:var(--mute); margin:4px 0 8px; letter-spacing:.02em;}
.sec-h span {color:var(--mute);}
/* 리스트 행 */
.rows {display:flex; flex-direction:column; gap:8px;}
.row {display:flex; align-items:center; gap:12px; padding:11px 14px; border-radius:6px; cursor:help;
  background:var(--panel); border:1px solid var(--line); transition:border-color .15s, background .15s;}
.row:hover {border-color:var(--line2); background:var(--panel2);}
.row.on {border-color:rgba(59,130,246,.5); background:rgba(59,130,246,.06);}
.row .ic {width:38px; height:38px; min-width:38px; border-radius:6px; background:var(--panel2);
  display:flex; align-items:center; justify-content:center; font-size:19px; border:1px solid var(--line);}
.row .tx {flex:1; min-width:0;}
.row .tt {font-size:15px; font-weight:700; color:var(--ink);}
.row .ds {font-size:12.5px; color:var(--mute); margin-top:2px;}
.row .vl {font-size:17px; font-weight:800; color:var(--ink); white-space:nowrap;}
.row .vl.ok {color:var(--good);} .row .vl.warn {color:var(--red);}
.kvbox {padding:4px 16px;}
.row.kv {border:none; background:transparent; border-bottom:1px solid var(--line); border-radius:0; padding:11px 0;}
.row.kv:last-child {border-bottom:none;} .row.kv:hover {background:transparent;}
.row.kv .tt {font-size:14px; font-weight:500; color:var(--sub);}
/* 상태 배지 */
.pill {display:inline-block; padding:5px 11px; border-radius:6px; font-weight:700; font-size:12.5px; cursor:help;}
.pill.ok {background:rgba(18,184,134,.1); color:var(--good); border:1px solid rgba(18,184,134,.3);}
.pill.warn {background:rgba(251,113,133,.12); color:var(--red); border:1px solid rgba(251,113,133,.3);}
.verdict {padding:16px 20px; margin:0 0 12px;}
.verdict .vk {font-size:12.5px; color:var(--mint); font-weight:700;}
.verdict .vt {font-size:1.35rem; line-height:1.35; color:var(--ink); font-weight:700; margin:4px 0 8px;}
.verdict .vt b {color:var(--mint);}
/* 구역·모드 카드 */
.zgrid {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin:0 0 8px;}
.zc {padding:11px; text-align:center;}
.zc .zn {font-weight:700; color:var(--mute); font-size:12px;}
.zc .zi {width:40px; height:40px; line-height:40px; margin:5px auto 3px; border-radius:6px; font-size:19px;}
.zc .zm {font-size:1rem; font-weight:800; color:var(--ink);} .zc .zv {color:var(--mute); font-size:11.5px;}
.eqline {display:flex; flex-wrap:wrap; gap:6px;}
.eqline span {padding:5px 11px; border-radius:6px; background:var(--panel2); border:1px solid var(--line);
  color:var(--sub); font-size:12.5px; font-weight:600;}
.kgrid {display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px;}
.kpi {padding:13px 16px; cursor:help;}
.kpi .kl {color:var(--mute); font-size:12.5px; font-weight:600;}
.kpi .kv {font-size:1.6rem; font-weight:800; color:var(--ink); line-height:1.25;}
.kpi .kv small {font-size:.85rem; color:var(--sub); margin-left:3px; font-weight:600;}
.kpi.good .kv {color:var(--good);} .kpi.bad .kv {color:var(--red);}
.mgrid {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px;}
.mc {padding:13px 16px;} .mc.on {border-color:rgba(59,130,246,.5); background:rgba(59,130,246,.05);}
.mc .mt {font-weight:800; font-size:15px; color:var(--ink); margin-bottom:4px;} .mc .mi {font-size:1.4rem; margin:2px 0;}
.mc .mrow {display:flex; justify-content:space-between; font-size:12.5px; padding:3px 0; border-top:1px solid var(--line);}
.mc .mrow span {color:var(--mute);} .mc .mrow b {color:var(--ink);}
.empty {padding:26px; text-align:center; color:var(--mute); font-size:15px;} .empty b {color:var(--mint);}
.i {display:inline-block; width:17px; height:17px; line-height:16px; text-align:center; border-radius:50%; font-size:10px;
  background:var(--panel2); color:var(--mute); border:1px solid var(--line); margin-left:5px; cursor:help; font-style:normal; font-weight:700;}
/* 위젯 */
.stButton > button[kind="primary"], button[data-testid="stBaseButton-primary"] {
  background:var(--accent) !important; color:#FFFFFF !important; border:none !important;
  border-radius:var(--radius) !important; font-weight:700 !important; height:44px; box-shadow:0 0 1px rgba(0,0,0,0) !important;}
button[data-testid="stBaseButton-secondary"] {border:1px solid var(--line) !important; border-radius:var(--radius) !important;
  background:var(--panel) !important; color:var(--ink) !important;}
/* ☰ 화면 메뉴 (app.py): 왼쪽 지금 화면 이름, 오른쪽 세 줄 버튼, 누르면 목록 */
.navcur {font-size:15px; font-weight:700; color:var(--ink); display:flex; align-items:center; gap:8px;}
.navcur .nn {display:inline-flex; width:24px; height:24px; align-items:center; justify-content:center; border-radius:var(--radius);
  background:var(--accent-soft); color:var(--accent-ink); font-size:13px;}
.navhead {font-size:12px; font-weight:700; color:var(--mute); margin:0 0 4px 2px;}
div[data-testid="stColumn"]:has(.st-key-nav_toggle) {position:relative; overflow:visible; z-index:9999;}
.st-key-nav_toggle button {height:40px; border:1px solid var(--line) !important; background:var(--panel) !important;
  border-radius:var(--radius) !important;}
.st-key-nav_toggle button:hover {border-color:var(--accent) !important; color:var(--accent) !important; transform:none !important;
  box-shadow:none !important;}
/* 목록: ☰ 버튼 아래 오른쪽에 떠 있다 (흐름에서 빠져 화면 배치를 밀지 않는다) */
.st-key-navpanel {position:absolute !important; right:0; top:46px; width:280px !important; min-width:280px !important;
  max-width:280px !important; z-index:9999; background:var(--panel);
  border:1px solid var(--line); border-radius:10px; box-shadow:0 12px 32px rgba(17,24,39,.14); padding:10px 8px; gap:4px !important;
  opacity:0; visibility:hidden; transform:translateY(-6px); pointer-events:none;
  transition:opacity .22s ease, transform .22s ease, visibility 0s linear .22s;}
/* ☰ 위에 마우스를 올리거나(또는 눌러 초점이 가면) 목록이 부드럽게 펼쳐진다. 버튼과 목록 사이 틈은 ::before로 이어 둔다 */
.st-key-navpanel::before {content:""; position:absolute; left:0; right:0; top:-12px; height:12px;}
div[data-testid="stColumn"]:has(.st-key-nav_toggle):hover .st-key-navpanel,
div[data-testid="stColumn"]:has(.st-key-nav_toggle):focus-within .st-key-navpanel {opacity:1; visibility:visible;
  transform:none; pointer-events:auto; transition:opacity .22s ease, transform .22s ease, visibility 0s;}
.st-key-navpanel > div, .st-key-navpanel div[data-testid="stElementContainer"], .st-key-navpanel .stButton,
.st-key-navpanel div[data-testid="stMarkdown"] {width:100% !important; max-width:100% !important;}
.st-key-navpanel button {justify-content:flex-start !important; height:36px !important; padding:0 12px !important;
  font-weight:600 !important; white-space:nowrap !important; width:100% !important;}
.st-key-navpanel button[data-testid="stBaseButton-secondary"] {border-color:transparent !important;}
.st-key-navpanel button[data-testid="stBaseButton-secondary"]:hover {background:var(--accent-soft) !important;
  color:var(--accent-ink) !important; transform:none !important; box-shadow:none !important;}
.st-key-navpanel button[data-testid="stBaseButton-primary"]:hover {transform:none !important;}
.stButton > button[kind="primary"] *, button[data-testid="stBaseButton-primary"] * {color:#FFFFFF !important;}
.stTabs [data-baseweb="tab-list"] {gap:18px; background:transparent; border-bottom:1px solid var(--line); padding:0;}
.stTabs [data-baseweb="tab"] {border-radius:0; padding:9px 0; font-weight:700; color:var(--mute); background:transparent;}
.stTabs [aria-selected="true"] {color:var(--mint) !important; box-shadow:inset 0 -2px 0 var(--mint);}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {display:none;}
div[data-baseweb="input"], div[data-baseweb="select"] > div, .stNumberInput input, .stTextInput input {
  background:var(--panel2) !important; border:1px solid var(--line) !important; border-radius:6px; color:var(--ink) !important;}
.stSlider [data-baseweb="slider"] div[role="slider"] {background:var(--mint) !important;}
@media (max-width:900px){.zgrid,.kgrid,.mgrid{grid-template-columns:1fr;}}
.strip{display:flex;align-items:center;gap:16px;flex-wrap:wrap;padding:9px 16px;margin-bottom:10px;
  background:var(--panel);border:1px solid var(--line);border-radius:10px}
.strip .s1{font-weight:800;font-size:14px;color:var(--ink)}
.strip .s2{font-size:12.5px;color:var(--mute)} .strip .s2 b{color:var(--ink);font-size:14px;font-weight:800}
.strip .s3{font-size:11.5px;color:var(--mute);margin-left:auto}
/* 두 줄까지만 보인다. Streamlit이 display를 덮어써서 줄 수가 안 잘리면 글자가 반만 보이므로
   !important로 묶고 max-height로 줄 경계에서 끊는다 */
.cap{font-size:11.5px;color:var(--mute);line-height:17px;margin:2px 0 4px;cursor:help;
  display:-webkit-box !important;-webkit-line-clamp:2;-webkit-box-orient:vertical;
  overflow:hidden !important;max-height:34px}
/* 설명은 화면에 쓰지 않고 마우스를 올리면 뜬다 (app.py cap·note) */
.capi{font-size:11.5px;color:var(--mute);line-height:17px;margin:0 0 2px;cursor:help}
.capi .ii{opacity:.75}
.note{font-size:12.5px;padding:6px 12px;border-radius:6px;margin:4px 0;cursor:help;font-weight:600}
.note.warn{background:#FFFBEB;color:#B45309;border:1px solid rgba(245,159,0,.3)}
.note.info{background:var(--accent-soft);color:var(--accent);border:1px solid rgba(59,130,246,.25)}

/* ───────── 호버 효과 ─────────
   효과 이름·동작은 Hover.css (Ian Lunn, MIT License, https://ianlunn.github.io/Hover/)를 따랐고, 이 화면의 요소에 맞게
   CSS를 새로 썼다(라이브러리는 불러오지 않음). 밝은 화면이라 그림자 진하기는 원본보다 옅게 했다. */
.card,.mc,.row,.kvbox,.strip,.note,.pill,.eqline span,.stPlotlyChart,div[data-testid="stDataFrame"],
button[data-testid="stBaseButton-primary"],button[data-testid="stBaseButton-secondary"],
button[data-testid="stBaseButton-secondaryFormSubmit"],button[data-testid="stBaseButton-primaryFormSubmit"]{
  transform:perspective(1px) translateZ(0); backface-visibility:hidden;}
/* 2D · Grow + 그림자 · Glow: 주 버튼(계산하기·최적화 실행 등) */
button[data-testid="stBaseButton-primary"],button[data-testid="stBaseButton-primaryFormSubmit"]{
  transition:transform .3s, box-shadow .3s !important;}
button[data-testid="stBaseButton-primary"]:hover,button[data-testid="stBaseButton-primaryFormSubmit"]:hover{
  transform:scale(1.06); box-shadow:0 0 12px rgba(59,130,246,.55) !important;}
/* 2D · Backward + 아이콘 · Icon Grow: 목록 행(구역·공법·금속) */
.rows .row{transition:transform .3s, border-color .3s, background .3s;}
.rows .row:hover{transform:translateX(-8px); border-color:rgba(59,130,246,.35); background:var(--panel);}
.row .ic{transform:translateZ(0); transition:transform .3s ease-out;}
.row:hover .ic{transform:scale(1.3) translateZ(0);}
/* 배경 · Sweep To Left: 값 행(한눈에 보기 등) — 오른쪽에서 왼쪽으로 옅은 파랑이 쓸려 들어온다 */
.row.kv{position:relative; z-index:0; overflow:hidden; padding-left:8px !important; padding-right:8px !important;
  transition:color .3s;}
.row.kv:before{content:""; position:absolute; z-index:-1; top:0; left:0; right:0; bottom:0; background:var(--accent-soft);
  transform:scaleX(0); transform-origin:100% 50%; transition:transform .3s ease-out;}
.row.kv:hover:before{transform:scaleX(1);}
/* 배경 · Fade: 탭 */
.stTabs [data-baseweb="tab-list"]{gap:4px !important;}
.stTabs [data-baseweb="tab"]{padding:8px 10px !important; border-radius:6px 6px 0 0 !important;
  transition:color .3s, background-color .3s;}
.stTabs [data-baseweb="tab"]:hover{background-color:var(--accent) !important; color:#FFFFFF !important;}
.stTabs [data-baseweb="tab"]:hover *{color:#FFFFFF !important;}
/* 아이콘 · Icon Rotate: ⓘ와 도움말(?) 아이콘 */
.i,.capi .ii{display:inline-block; transition:transform .3s ease-out;}
.i:hover,.capi:hover .ii{transform:rotate(20deg);}
[data-testid="stTooltipHoverTarget"] svg,[data-testid="stTooltipIcon"] svg{transition:transform .3s ease-out;}
[data-testid="stTooltipHoverTarget"]:hover svg,[data-testid="stTooltipIcon"]:hover svg{transform:rotate(20deg);}
/* 테두리 · Border Fade: 숫자 카드 */
.card{transition:box-shadow .3s; box-shadow:inset 0 0 0 2px rgba(17,24,39,0), 0 0 1px rgba(0,0,0,0);}
.card:hover{box-shadow:inset 0 0 0 2px var(--accent), 0 0 1px rgba(0,0,0,0);}
/* 테두리 · Outline Out: ⓪ 다른 방법과 비교 카드 */
.mc{position:relative;}
.mc:before{content:''; position:absolute; top:0; right:0; bottom:0; left:0; border:2px solid transparent;
  border-radius:14px; pointer-events:none; transition:top .3s, right .3s, bottom .3s, left .3s, border-color .3s;}
.mc:hover:before{top:-6px; right:-6px; bottom:-6px; left:-6px; border-color:var(--accent);}
/* 테두리 · Reveal: 표 — 안쪽에서 테두리가 드러난다 */
div[data-testid="stDataFrame"]{position:relative;}
div[data-testid="stDataFrame"]:before{content:""; position:absolute; top:0; right:0; bottom:0; left:0; z-index:3;
  border:0 solid var(--accent); border-radius:8px; pointer-events:none; transition:border-width .1s ease-out;}
div[data-testid="stDataFrame"]:hover:before{border-width:3px;}
/* 테두리 · Hollow: 접기(expander) 머리 — 배경이 빠지고 테두리만 남는다 */
div[data-testid="stExpander"] details{border:none !important;}
div[data-testid="stExpander"] summary{background:var(--panel); border-radius:8px;
  box-shadow:inset 0 0 0 2px var(--line2), 0 0 1px rgba(0,0,0,0); transition:background .3s;}
div[data-testid="stExpander"] summary:hover{background:transparent;}
/* 그림자 · Grow Shadow: 작은 배지·보조 버튼 */
.pill,.eqline span,button[data-testid="stBaseButton-secondary"],button[data-testid="stBaseButton-secondaryFormSubmit"]{
  transition:box-shadow .3s, transform .3s !important;}
.pill:hover,.eqline span:hover,button[data-testid="stBaseButton-secondary"]:hover,
button[data-testid="stBaseButton-secondaryFormSubmit"]:hover{
  box-shadow:0 10px 10px -10px rgba(17,24,39,.5); transform:scale(1.1);}
/* 그림자 · Glow: 그래프 */
.stPlotlyChart{border-radius:6px; transition:box-shadow .3s;}
.stPlotlyChart:hover{box-shadow:0 0 8px rgba(17,24,39,.22);}
/* 그림자 · Box Shadow Outset: 큰 상자(한눈에 보기·머리 띠·안내 줄) */
.kvbox,.strip,.note{transition:box-shadow .3s;}
.kvbox:hover,.strip:hover,.note:hover{box-shadow:2px 2px 2px rgba(17,24,39,.25);}
/* 세그먼트 토글 (st.radio key="seg_…", ① 구역 흙 양·면적, 추천 공정 구역별 공법·장비): 동그라미를 숨기고 고른 칸을 채운다 */
[class*="st-key-seg_"] [data-testid="stWidgetLabel"] {display:none;}
[class*="st-key-seg_"] [role="radiogroup"] {display:inline-flex; flex-wrap:nowrap; gap:2px !important; background:var(--panel);
  border:1px solid var(--line); border-radius:8px; padding:2px; min-height:0 !important; align-items:center; float:right;}
[class*="st-key-seg_"] [role="radiogroup"] label {margin:0 !important; padding:1px 8px; min-height:0; border-radius:6px; cursor:pointer;
  transition:background .2s;}
[class*="st-key-seg_"] [role="radiogroup"] label > div:first-child {display:none;}
[class*="st-key-seg_"] [role="radiogroup"] label > div:last-child {padding-left:0 !important;}   /* 숨긴 동그라미 자리의 왼쪽 여백 */
[class*="st-key-seg_"] [role="radiogroup"] label p {font-size:11.5px !important; line-height:1.5 !important; font-weight:700; color:var(--sub) !important;
  white-space:nowrap;}
[class*="st-key-seg_"] [role="radiogroup"] label:hover {background:var(--panel2);}
[class*="st-key-seg_"] [role="radiogroup"] label:has(input:checked) {background:var(--accent);}
[class*="st-key-seg_"] [role="radiogroup"] label:has(input:checked) p {color:#fff !important;}
/* 움직임을 줄이도록 설정한 사용자에게는 효과를 끈다 */
@media (prefers-reduced-motion: reduce){*{transition:none !important;}}
</style>
"""

ACCENT = "#3182f6"
SERIES = ["#3b82f6", "#2563eb", "#1d4ed8", "#1e40af", "#1e3a8a"]     # 테마 chart-1~5


def setup_plotly():
    t = go.layout.Template(pio.templates["plotly_white"])
    t.layout.update(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(family="Pretendard, sans-serif", color="#4b5563", size=13),
                    colorway=SERIES, margin=dict(l=10, r=10, t=30, b=10),
                    xaxis=dict(gridcolor="#f3f4f6", zeroline=False, linecolor="#e5e7eb"),
                    yaxis=dict(gridcolor="#f3f4f6", zeroline=False, linecolor="#e5e7eb"),
                    legend=dict(bgcolor="rgba(0,0,0,0)", orientation="h", y=-0.2),
                    hoverlabel=dict(bgcolor="#FFFFFF", bordercolor="#e5e7eb", font=dict(color="#333333")))
    pio.templates["jangang"] = t
    pio.templates.default = "jangang"


def hero(title: str, text: str, chips: list[tuple[str, str]]) -> str:
    c = "".join(f'<span class="chip {k}">{t}</span>' for t, k in chips)
    return f'<div class="hero"><h1>{title}</h1><p>{text}</p><div class="chips">{c}</div></div>'


def cards(items: list[tuple[str, str, str, str]], cols: int = 4) -> str:
    """(제목, 값, 단위, 보조설명)"""
    body = "".join(f'<div class="card"><div class="k">{k}</div><div class="v">{v}<span class="u">{u}</span></div>'
                   f'<div class="s">{s}</div></div>' for k, v, u, s in items)
    style = "" if cols == 4 else f' style="grid-template-columns: repeat({cols}, minmax(0,1fr))"'
    return f'<div class="cards"{style}>{body}</div>'


def question(q: str, lead: str) -> str:
    return f'<div class="q">{q}</div><div class="lead">{lead}</div>'


def heading(q: str, tip: str) -> str:
    """v2 화면 제목. 설명은 화면에 쓰지 않고 ⓘ에 마우스를 올리면 뜬다 (v1은 question을 그대로 쓴다)."""
    import html as _h
    return (f'<div class="q" style="margin-bottom:10px">{q}'
            f'<i class="i" title="{_h.escape(tip, quote=True)}">i</i></div>')


def legend(gradient_css: str, ticks: list[str], title: str = "") -> str:
    t = "".join(f"<span>{x}</span>" for x in ticks)
    head = f'<div style="font-size:.8rem;color:#9aa5b8">{title}</div>' if title else ""
    return f'{head}<div class="legend-bar" style="background:{gradient_css}"></div><div class="legend-ticks">{t}</div>'
