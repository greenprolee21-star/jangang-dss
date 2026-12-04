"""화면 꾸미기: 글꼴·카드·머리 배너·범례·Plotly 테마."""
import plotly.graph_objects as go
import plotly.io as pio

CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');
:root{--bg:#0b0e14; --panel:#141822; --panel2:#1a1f2b; --line:rgba(255,255,255,.07); --line2:rgba(255,255,255,.12);
  --ink:#f1f5f9; --sub:#9aa5b8; --mute:#64708a;
  --mint:#34e5a0; --purple:#a78bfa; --pink:#f472b6; --lime:#d9f99d; --blue:#60a5fa; --amber:#fbbf24; --red:#fb7185;}
html, body, [class*="css"], .stMarkdown, .stText, button, input, select, textarea {
  font-family:'Pretendard',-apple-system,'Segoe UI',sans-serif !important; letter-spacing:-0.01em;}
.stApp, [data-testid="stAppViewContainer"] {background:var(--bg) !important;}
[data-testid="stHeader"] {background:transparent !important;}
.block-container {padding-top:2.5rem; padding-bottom:0; max-width:1420px;}
section[data-testid="stSidebar"] {background:var(--panel); border-right:1px solid var(--line);}
section[data-testid="stSidebar"] * {color:var(--sub);}
section[data-testid="stSidebar"] h1, section[data-testid="stSidebar"] h2, section[data-testid="stSidebar"] h3 {color:var(--ink);}
h1,h2,h3,h4,p,span,label,div {color:var(--ink);}
/* 카드 */
.card,.kpi,.mc,.zc,.verdict,.panel,.fac,.hero,.empty,.kvbox {background:var(--panel); border:1px solid var(--line);
  border-radius:16px; box-shadow:none;}
.hero {padding:22px 26px; margin-bottom:14px;
  background:radial-gradient(900px 300px at 85% -40%, rgba(52,229,160,.10), transparent 60%),
             radial-gradient(700px 260px at 5% 120%, rgba(167,139,250,.10), transparent 60%), var(--panel);}
.hero h1 {font-size:1.7rem; font-weight:800; margin:0 0 6px; color:var(--ink);}
.hero p {font-size:.97rem; color:var(--sub); margin:0; max-width:900px;}
.chips {margin-top:12px;}
.chip {display:inline-block; font-size:.74rem; padding:4px 9px; border-radius:8px; margin:0 5px 5px 0;
  background:var(--panel2); border:1px solid var(--line); color:var(--sub); font-weight:600;}
.chip.real {border-color:rgba(52,229,160,.4); color:var(--mint);}
.chip.mock {border-color:rgba(251,191,36,.4); color:var(--amber);}
.cards {display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; margin:4px 0 8px;}
@media (max-width:900px){.cards{grid-template-columns:repeat(2,minmax(0,1fr));}}
.card {padding:11px 15px;}
.card .k {font-size:.78rem; color:var(--mute); margin-bottom:6px; font-weight:600;}
.card .v {font-size:1.4rem; font-weight:800; color:var(--ink); line-height:1.1;}
.card .s {font-size:.74rem; color:var(--mute); margin-top:6px;}
.card .v .u {font-size:.9rem; font-weight:600; color:var(--sub); margin-left:3px;}
.q {font-size:1.3rem; font-weight:800; color:var(--ink); margin:8px 0 4px;}
.lead {color:var(--sub); margin-bottom:12px; font-size:.93rem;}
.panel {padding:14px 16px;}
.legend-bar {height:9px; border-radius:999px; margin:6px 0 4px;}
.legend-ticks {display:flex; justify-content:space-between; font-size:.72rem; color:var(--mute);}
.tip {padding:11px 14px; margin:6px 0; background:rgba(52,229,160,.07); border:1px solid rgba(52,229,160,.2);
  border-radius:12px; color:var(--sub); font-size:.88rem;}
.fac {padding:14px 16px; margin-bottom:10px;} .fac h4 {margin:0 0 6px; font-size:1rem;} .fac .meta {font-size:.8rem; color:var(--mute);}
div[data-testid="stDataFrame"] {border-radius:12px; overflow:hidden; border:1px solid var(--line);}
/* 제목·수치 */
.t-eyebrow {font-size:13px; font-weight:700; color:var(--mute); letter-spacing:.02em;}
.t-eyebrow.blue {color:var(--mint);}
.t-meta {font-size:12px; color:var(--mute); margin-top:2px;}
.t-title {font-size:27px; line-height:1.35; font-weight:800; color:var(--ink); margin:6px 0 8px;}
.t-title b {color:var(--mint); font-weight:800;}
.t-sub {font-size:15px; color:var(--sub); margin-bottom:12px; cursor:help;}
.t-sub.ok {color:var(--mint);} .t-sub.warn {color:var(--red);}
.t-sub b {color:var(--ink);}
.t-hint {font-size:12.5px; color:var(--mute); margin-top:8px; cursor:help;} .t-hint b {color:var(--mint);}
.sec-h {font-size:13px; font-weight:700; color:var(--mute); margin:4px 0 8px; letter-spacing:.02em;}
.sec-h span {color:var(--mute);}
/* 리스트 행 */
.rows {display:flex; flex-direction:column; gap:8px;}
.row {display:flex; align-items:center; gap:12px; padding:11px 14px; border-radius:14px; cursor:help;
  background:var(--panel); border:1px solid var(--line); transition:border-color .15s, background .15s;}
.row:hover {border-color:var(--line2); background:var(--panel2);}
.row.on {border-color:rgba(52,229,160,.5); background:rgba(52,229,160,.06);}
.row .ic {width:38px; height:38px; min-width:38px; border-radius:11px; background:var(--panel2);
  display:flex; align-items:center; justify-content:center; font-size:19px; border:1px solid var(--line);}
.row .tx {flex:1; min-width:0;}
.row .tt {font-size:15px; font-weight:700; color:var(--ink);}
.row .ds {font-size:12.5px; color:var(--mute); margin-top:2px;}
.row .vl {font-size:17px; font-weight:800; color:var(--ink); white-space:nowrap;}
.row .vl.ok {color:var(--mint);} .row .vl.warn {color:var(--red);}
.kvbox {padding:4px 16px;}
.row.kv {border:none; background:transparent; border-bottom:1px solid var(--line); border-radius:0; padding:11px 0;}
.row.kv:last-child {border-bottom:none;} .row.kv:hover {background:transparent;}
.row.kv .tt {font-size:14px; font-weight:500; color:var(--sub);}
/* 상태 배지 */
.pill {display:inline-block; padding:5px 11px; border-radius:9px; font-weight:700; font-size:12.5px; cursor:help;}
.pill.ok {background:rgba(52,229,160,.12); color:var(--mint); border:1px solid rgba(52,229,160,.3);}
.pill.warn {background:rgba(251,113,133,.12); color:var(--red); border:1px solid rgba(251,113,133,.3);}
.verdict {padding:16px 20px; margin:0 0 12px;}
.verdict .vk {font-size:12.5px; color:var(--mint); font-weight:700;}
.verdict .vt {font-size:1.35rem; line-height:1.35; color:var(--ink); font-weight:700; margin:4px 0 8px;}
.verdict .vt b {color:var(--mint);}
/* 구역·모드 카드 */
.zgrid {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin:0 0 8px;}
.zc {padding:11px; text-align:center;}
.zc .zn {font-weight:700; color:var(--mute); font-size:12px;}
.zc .zi {width:40px; height:40px; line-height:40px; margin:5px auto 3px; border-radius:11px; font-size:19px;}
.zc .zm {font-size:1rem; font-weight:800; color:var(--ink);} .zc .zv {color:var(--mute); font-size:11.5px;}
.eqline {display:flex; flex-wrap:wrap; gap:6px;}
.eqline span {padding:5px 11px; border-radius:9px; background:var(--panel2); border:1px solid var(--line);
  color:var(--sub); font-size:12.5px; font-weight:600;}
.kgrid {display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px;}
.kpi {padding:13px 16px; cursor:help;}
.kpi .kl {color:var(--mute); font-size:12.5px; font-weight:600;}
.kpi .kv {font-size:1.6rem; font-weight:800; color:var(--ink); line-height:1.25;}
.kpi .kv small {font-size:.85rem; color:var(--sub); margin-left:3px; font-weight:600;}
.kpi.good .kv {color:var(--mint);} .kpi.bad .kv {color:var(--red);}
.mgrid {display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px;}
.mc {padding:13px 16px;} .mc.on {border-color:rgba(52,229,160,.5); background:rgba(52,229,160,.05);}
.mc .mt {font-weight:800; font-size:15px; color:var(--ink); margin-bottom:4px;} .mc .mi {font-size:1.4rem; margin:2px 0;}
.mc .mrow {display:flex; justify-content:space-between; font-size:12.5px; padding:3px 0; border-top:1px solid var(--line);}
.mc .mrow span {color:var(--mute);} .mc .mrow b {color:var(--ink);}
.empty {padding:26px; text-align:center; color:var(--mute); font-size:15px;} .empty b {color:var(--mint);}
.i {display:inline-block; width:17px; height:17px; line-height:16px; text-align:center; border-radius:50%; font-size:10px;
  background:var(--panel2); color:var(--mute); border:1px solid var(--line); margin-left:5px; cursor:help; font-style:normal; font-weight:700;}
/* 위젯 */
.stButton > button[kind="primary"], button[data-testid="stBaseButton-primary"] {
  background:linear-gradient(135deg,#34e5a0,#22c55e) !important; color:#06281c !important; border:none !important;
  border-radius:12px !important; font-weight:800 !important; height:44px; box-shadow:0 0 22px rgba(52,229,160,.25) !important;}
.stButton > button[kind="primary"]:hover, button[data-testid="stBaseButton-primary"]:hover {filter:brightness(1.08);}
.stTabs [data-baseweb="tab-list"] {gap:18px; background:transparent; border-bottom:1px solid var(--line); padding:0;}
.stTabs [data-baseweb="tab"] {border-radius:0; padding:9px 0; font-weight:700; color:var(--mute); background:transparent;}
.stTabs [aria-selected="true"] {color:var(--mint) !important; box-shadow:inset 0 -2px 0 var(--mint);}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {display:none;}
div[data-baseweb="input"], div[data-baseweb="select"] > div, .stNumberInput input, .stTextInput input {
  background:var(--panel2) !important; border:1px solid var(--line) !important; border-radius:10px; color:var(--ink) !important;}
.stSlider [data-baseweb="slider"] div[role="slider"] {background:var(--mint) !important;}
@media (max-width:900px){.zgrid,.kgrid,.mgrid{grid-template-columns:1fr;}}
.strip{display:flex;align-items:center;gap:16px;flex-wrap:wrap;padding:9px 16px;margin-bottom:10px;
  background:var(--panel);border:1px solid var(--line);border-radius:14px}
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
.note{font-size:12.5px;padding:6px 12px;border-radius:10px;margin:4px 0;cursor:help;font-weight:600}
.note.warn{background:rgba(251,191,36,.08);color:#f59e0b;border:1px solid rgba(251,191,36,.3)}
.note.info{background:rgba(96,165,250,.08);color:#60a5fa;border:1px solid rgba(96,165,250,.3)}
</style>
"""

ACCENT = "#3182f6"
SERIES = ["#34e5a0", "#a78bfa", "#f472b6", "#fbbf24", "#60a5fa"]


def setup_plotly():
    t = go.layout.Template(pio.templates["plotly_dark"])
    t.layout.update(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(family="Pretendard, sans-serif", color="#9aa5b8", size=13),
                    colorway=SERIES, margin=dict(l=10, r=10, t=30, b=10),
                    xaxis=dict(gridcolor="rgba(255,255,255,.06)", zeroline=False),
                    yaxis=dict(gridcolor="rgba(255,255,255,.06)", zeroline=False),
                    legend=dict(bgcolor="rgba(0,0,0,0)", orientation="h", y=-0.2),
                    hoverlabel=dict(bgcolor="#1a1f2b", bordercolor="rgba(255,255,255,.14)", font=dict(color="#f1f5f9")))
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
