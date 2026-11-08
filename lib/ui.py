"""화면 꾸미기: 글꼴·카드·머리 배너·범례·Plotly 테마."""
import plotly.graph_objects as go
import plotly.io as pio

CSS = """
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css');
html, body, [class*="css"], .stMarkdown, .stText, button, input, select, textarea {
  font-family: 'Pretendard', -apple-system, 'Segoe UI', sans-serif !important; letter-spacing: -0.01em; }
.block-container {padding-top: 1.4rem; max-width: 1380px;}
section[data-testid="stSidebar"] {background: linear-gradient(180deg,#0b1426 0%,#070d1a 100%); border-right: 1px solid #1e293b;}
.hero {border-radius: 22px; padding: 28px 32px; margin-bottom: 18px; position: relative; overflow: hidden;
  background: radial-gradient(1200px 400px at 85% -20%, rgba(45,212,191,.35), transparent 60%),
              radial-gradient(800px 300px at 10% 120%, rgba(168,85,247,.30), transparent 60%),
              linear-gradient(135deg,#0f1a2e 0%,#0b1324 100%);
  border: 1px solid rgba(148,163,184,.18); box-shadow: 0 20px 60px rgba(0,0,0,.35);}
.hero h1 {font-size: 2.05rem; font-weight: 800; margin: 0 0 6px; color: #f8fafc; line-height:1.25;}
.hero p {font-size: 1.02rem; color: #cbd5e1; margin: 0; max-width: 900px;}
.chips {margin-top: 14px;}
.chip {display:inline-block; font-size:.78rem; padding: 4px 10px; border-radius: 999px; margin: 0 6px 6px 0;
  background: rgba(15,23,42,.6); border: 1px solid rgba(148,163,184,.25); color:#e2e8f0;}
.chip.real {border-color: rgba(45,212,191,.6); color:#5eead4;}
.chip.mock {border-color: rgba(251,191,36,.6); color:#fcd34d;}
.cards {display:grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 14px; margin: 6px 0 18px;}
@media (max-width: 900px) {.cards {grid-template-columns: repeat(2, minmax(0,1fr));}}
.card {border-radius: 16px; padding: 16px 18px; background: linear-gradient(180deg,rgba(30,41,59,.75),rgba(15,23,42,.75));
  border: 1px solid rgba(148,163,184,.16); backdrop-filter: blur(6px);}
.card .k {font-size: .82rem; color:#94a3b8; margin-bottom: 6px;}
.card .v {font-size: 1.75rem; font-weight: 800; color:#f8fafc; line-height: 1.1;}
.card .s {font-size: .78rem; color:#64748b; margin-top: 6px;}
.card .v .u {font-size: .95rem; font-weight: 600; color:#cbd5e1; margin-left: 4px;}
.q {font-size: 1.35rem; font-weight: 800; color:#f8fafc; margin: 8px 0 4px;}
.lead {color:#94a3b8; margin-bottom: 12px; font-size: .97rem;}
.panel {border-radius: 16px; padding: 14px 16px; background: rgba(15,23,42,.7); border: 1px solid rgba(148,163,184,.16);}
.legend-bar {height: 10px; border-radius: 999px; margin: 6px 0 4px;}
.legend-ticks {display:flex; justify-content:space-between; font-size:.75rem; color:#94a3b8;}
.tip {border-left: 3px solid #2dd4bf; padding: 8px 12px; margin: 6px 0; background: rgba(45,212,191,.07);
  border-radius: 0 10px 10px 0; color:#e2e8f0;}
.fac {border-radius: 16px; padding: 14px 16px; margin-bottom: 10px; background: rgba(15,23,42,.72);
  border: 1px solid rgba(148,163,184,.16);}
.fac h4 {margin: 0 0 6px; font-size: 1.02rem; color:#f8fafc;}
.fac .meta {font-size:.82rem; color:#94a3b8;}
div[data-testid="stDataFrame"] {border-radius: 12px; overflow: hidden;}
</style>
"""

ACCENT = "#2dd4bf"
SERIES = ["#2dd4bf", "#a78bfa", "#fbbf24", "#f472b6", "#60a5fa"]


def setup_plotly():
    t = go.layout.Template(pio.templates["plotly_dark"])
    t.layout.update(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(family="Pretendard, sans-serif", color="#cbd5e1", size=13),
                    colorway=SERIES, margin=dict(l=10, r=10, t=30, b=10),
                    xaxis=dict(gridcolor="rgba(148,163,184,.12)", zeroline=False),
                    yaxis=dict(gridcolor="rgba(148,163,184,.12)", zeroline=False),
                    legend=dict(bgcolor="rgba(0,0,0,0)", orientation="h", y=-0.2),
                    hoverlabel=dict(bgcolor="#0f172a", bordercolor="#334155"))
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


def legend(gradient_css: str, ticks: list[str], title: str = "") -> str:
    t = "".join(f"<span>{x}</span>" for x in ticks)
    head = f'<div style="font-size:.8rem;color:#cbd5e1">{title}</div>' if title else ""
    return f'{head}<div class="legend-bar" style="background:{gradient_css}"></div><div class="legend-ticks">{t}</div>'
