#!/usr/bin/env python3
"""CANSLIM 1-page report builder (detailed sub-check version). PNG 기본, PDF는 선택.

Usage: python3 build_report.py data.json "OUTPUT.png" [--pdf]   (OUTPUT.pdf를 주면 PDF만)
See assets/example_tbbb.json / example_msft.json for the input schema.

Scoring: each sub-check verdict ok=2, mid=1, ng=0, na=excluded.
  letter average >= 1.5 -> ok(충족), >= 0.8 -> mid(부분), else ng(미충족).
  If a core sub-check (core: true) is ng, the letter is capped at mid.
"""
import json, sys, os, html, tempfile, glob, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import canslim_engine as eng
import oneil_rs
import inst_flow

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm

N_QUARTERS = 12  # quarters shown in quarterly charts

def setup_font():
    cands = glob.glob("/usr/share/fonts/**/NotoSansCJK-Regular.ttc", recursive=True) + \
            glob.glob("/usr/share/fonts/**/NanumGothic*.ttf", recursive=True) + \
            [p for p in ("C:/Windows/Fonts/malgun.ttf", "/System/Library/Fonts/AppleSDGothicNeo.ttc") if os.path.exists(p)]  # PC(Windows·Mac)
    fam = "sans-serif"
    if cands:
        fm.fontManager.addfont(cands[0])
        fam = "Noto Sans CJK JP" if "Noto" in cands[0] else fm.FontProperties(fname=cands[0]).get_name()
    plt.rcParams.update({"font.family": fam, "font.size": 7, "svg.fonttype": "path",
        "axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#c2c2c2",
        "xtick.color": "#555", "ytick.color": "#555", "axes.unicode_minus": False})

B, R, G, RD = "#257de0", "#ec4647", "#0a7a1e", "#c62828"
NI_C = "#00a888"  # net income (profit) bars: aqua, distinct from revenue blue

def rev_tag(c, p):
    if p is None or p <= 0: return None, None
    g = c / p - 1
    return f"{g*100:+.0f}%", (G if g >= 0 else RD)

def ni_tag(c, p):
    if p is None: return None, None
    if p > 0 and c > 0:
        g = c / p - 1; return f"{g*100:+.0f}%", (G if g >= 0 else RD)
    if p <= 0 and c > 0: return "흑전", G
    if p > 0 and c <= 0: return "적전", RD
    return ("적축", G) if c > p else ("적확", RD)

def draw(path, x, y, prev, ni, title, w, h=2.0):
    tagf = ni_tag if ni else rev_tag
    tags = [tagf(v, p) for v, p in zip(y, prev)]
    n = len(y); dense = n > 6
    mx = max(abs(v) for v in y)
    scale = 1000 if (mx >= 100000 or (not dense and mx >= 10000)) else 1
    ys = [v / scale for v in y]
    if scale > 1: title += " (천)"
    smx = max(abs(v) for v in ys)
    fmt = (lambda v: f"{v:,.1f}") if (scale > 1 and smx < 100) else (lambda v: f"{v:,.0f}")
    fig, ax = plt.subplots(figsize=(w, h))
    for i, v in enumerate(ys):
        neg = v < 0
        pos_c = NI_C if ni else B
        ax.bar(i, v, width=0.76, color=R if neg else pos_c, hatch="////" if neg else None,
               edgecolor="#791F1F" if neg else pos_c, linewidth=0)
    if ni: ax.axhline(0, color="#888", lw=0.7)
    lo = min(min(ys), 0); hi = max(max(ys), 0); span = (hi - lo) or 1
    band = 0.22 if (dense and ni) else 0      # top band for NI tags on dense charts
    ax.set_ylim(lo - span * ((0.32 if dense else 0.2) if lo < 0 else 0),
                hi + span * ((0.34 if dense else 0.42) + band * 1.6))
    span = ax.get_ylim()[1] - ax.get_ylim()[0]
    fs = 5.0 if dense else 5.8
    rot = 90 if dense else 0
    for i, v in enumerate(ys):
        off = span * 0.012
        ax.text(i, v + (off if v >= 0 else -off), fmt(v), ha="center", rotation=rot,
                va="bottom" if v >= 0 else "top", fontsize=fs, color="#1a1a1a")
        t, c = tags[i]
        if t is None: continue
        if dense and ni:
            # inside the bar when it is tall enough to hold the rotated label, else in the top band
            if abs(v) >= span * (0.10 if len(t) <= 2 else 0.17):
                ax.text(i, v / 2, t, ha="center", va="center", rotation=90, fontsize=fs,
                        color="white", fontweight="bold")
            else:
                ax.text(i, 0.985, t, transform=ax.get_xaxis_transform(), ha="center", va="top",
                        rotation=90, fontsize=fs, color=c, fontweight="bold")
            continue
        if abs(v) >= span * (0.22 if dense else 0.14):
            ax.text(i, v / 2, t, ha="center", va="center", rotation=rot, fontsize=fs if dense else 5.1,
                    color="white", fontweight="bold")
        else:
            yy = (v + span * (0.09 if not dense else 0.2)) if v >= 0 else span * 0.02
            ax.text(i, yy, t, ha="center", va="bottom", rotation=rot, fontsize=fs,
                    color=c, fontweight="bold")
    ax.set_title(title, loc="left", fontsize=8, color="#1a1a1a", pad=3)
    ax.grid(axis="y", color="#e7e7e7", lw=0.6); ax.set_axisbelow(True)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, p: f"{v:,.0f}"))
    ax.locator_params(axis="y", nbins=4)
    ax.set_xticks(range(n)); ax.set_xticklabels(x)
    ax.tick_params(axis="x", rotation=rot, labelsize=5.6 if dense else 6.2, length=0)
    ax.tick_params(axis="y", labelsize=5.8, length=0)
    fig.tight_layout(pad=0.2); fig.savefig(path); plt.close(fig)

def year_of(qlabel):
    return 2000 + int(qlabel.strip()[-2:])

def build_charts(d, outdir):
    allq = d["quarters"]
    qs = allq[-N_QUARTERS:]
    idx0 = len(allq) - len(qs)
    labels = [x["q"] for x in qs]
    rev = [x["revenue"] for x in qs]; ni = [x["net_income"] for x in qs]
    rprev = [allq[idx0 + i - 4]["revenue"] if idx0 + i - 4 >= 0 else None for i in range(len(qs))]
    nprev = [allq[idx0 + i - 4]["net_income"] if idx0 + i - 4 >= 0 else None for i in range(len(qs))]
    years = {}
    for i, x in enumerate(allq):
        years.setdefault(year_of(x["q"]), []).append(i)
    ylab, yr, yn, yrp, ynp = [], [], [], [], []
    for k, yv in enumerate(sorted(years)):
        ids = years[yv]
        if k == 0 and len(ids) < 4: continue
        partial = len(ids) < 4
        ylab.append(f"{str(yv)[2:]}\n(~{len(ids)}Q)" if partial else f"'{str(yv)[2:]}")
        yr.append(sum(allq[i]["revenue"] for i in ids)); yn.append(sum(allq[i]["net_income"] for i in ids))
        p = years.get(yv - 1)
        if p and len(p) >= len(ids) and (len(p) == 4 or partial):
            p = p[:len(ids)]
            yrp.append(sum(allq[i]["revenue"] for i in p)); ynp.append(sum(allq[i]["net_income"] for i in p))
        else:
            yrp.append(None); ynp.append(None)
    ylab, yr, yn, yrp, ynp = [a[-4:] for a in (ylab, yr, yn, yrp, ynp)]
    H = d.get("_chart_h") or (1.7 if d.get("drivers") else 2.0)  # 주가 동인 줄이 있으면 차트 높이를 줄여 1장 유지
    draw(os.path.join(outdir, "q_rev.svg"), labels, rev, rprev, False, "분기 매출", 2.5, H)
    draw(os.path.join(outdir, "q_ni.svg"), labels, ni, nprev, True, "분기 순이익", 2.5, H)
    draw(os.path.join(outdir, "y_rev.svg"), ylab, yr, yrp, False, "연간 매출", 1.25, H)
    draw(os.path.join(outdir, "y_ni.svg"), ylab, yn, ynp, True, "연간 순이익", 1.25, H)

def weekly_signals(rows):
    """주봉 B: oneil-chart와 같은 oneil_base 모듈의 베이스 돌파 중 '유효 베이스 + 거래량 1.4배 이상'인 주."""
    import oneil_base
    return [e["i"] for e in oneil_base.analyze(rows)["events"] if e["buy"]]

def draw_weekly(path, csv_path, w=3.7, h=1.12, show=52):
    import csv as _csv
    rows = []
    for x in _csv.DictReader(open(csv_path)):
        try:
            rows.append({k: (x[k] if k == "date" else float(x[k])) for k in ("date", "open", "high", "low", "close", "volume")})
        except (KeyError, ValueError):
            continue
    rows.sort(key=lambda r: r["date"])
    closes = [r["close"] for r in rows]
    ma = [sum(closes[i - 9:i + 1]) / 10 if i >= 9 else None for i in range(len(rows))]
    marks = set(weekly_signals(rows))
    s0 = max(0, len(rows) - show); R = rows[s0:]
    fig, ax = plt.subplots(figsize=(w, h))
    up, dn = "#d32f2f", "#1565c0"
    for j, r in enumerate(R):
        c = up if r["close"] >= r["open"] else dn
        ax.vlines(j, r["low"], r["high"], color=c, linewidth=0.6)
        lo, hi = sorted((r["open"], r["close"]))
        ax.add_patch(plt.Rectangle((j - 0.32, lo), 0.64, max(hi - lo, (r["high"] - r["low"]) * 0.02 + 1e-9), color=c, linewidth=0))
    xs = [j for j in range(len(R)) if ma[s0 + j] is not None]
    ax.plot(xs, [ma[s0 + j] for j in xs], color="#f39c12", linewidth=1.0, label="10주선")
    ymin = min(r["low"] for r in R); ymax = max(r["high"] for r in R); pad = (ymax - ymin) * 0.08
    for j, r in enumerate(R):
        if s0 + j in marks:
            ax.annotate("B", (j, r["low"] - pad * 0.3), ha="center", va="top", fontsize=6.5, fontweight="bold", color="#fff",
                        bbox=dict(boxstyle="round,pad=0.15", fc="#7b1fa2", ec="none"))
            cv = f"{r['close']:,.2f}" if r["close"] < 1000 else f"{r['close']:,.0f}"
            ax.annotate(cv, (j + 0.9, r["low"] - pad * 0.3), ha="left", va="top", fontsize=5.6, fontweight="bold", color="#7b1fa2")
    hi52 = max(r["high"] for r in R)
    ax.axhline(hi52, color="#999", linewidth=0.5, linestyle=(0, (3, 2)))
    ax.text(len(R) * 0.62, hi52, f"52주 고가 {hi52:,.2f}" if hi52 < 1000 else f"52주 고가 {hi52:,.0f}", fontsize=5, color="#666", ha="right", va="bottom")
    ax.set_ylim(ymin - pad * 1.6, ymax + pad * 1.2); ax.set_xlim(-1, len(R))
    ticks = [j for j, r in enumerate(R) if j == 0 or r["date"][5:7] != R[j - 1]["date"][5:7]]
    ticks = [t for k, t in enumerate(ticks) if k % 2 == 0]
    ax.set_xticks(ticks); ax.set_xticklabels([f"{R[t]['date'][2:4]}.{int(R[t]['date'][5:7])}" for t in ticks], fontsize=5)
    ax.yaxis.tick_right(); ax.tick_params(axis="y", labelsize=5, length=1.5, pad=1); ax.tick_params(axis="x", length=1.5, pad=1)
    for sp in ("top", "left"): ax.spines[sp].set_visible(False)
    for sp in ("bottom", "right"): ax.spines[sp].set_linewidth(0.4); ax.spines[sp].set_color("#999")
    ax.set_title("주봉 52주 · 10주 이동평균선(주황) · B=베이스 피벗 돌파(거래량 1.4배↑)", fontsize=5.8, loc="left", pad=1.5, color="#333")
    fig.subplots_adjust(left=0.01, right=0.9, top=0.86, bottom=0.17)
    fig.savefig(path, format="svg"); plt.close(fig)
    return [rows[i]["date"] for i in sorted(marks) if i >= s0]

score_letter = eng.score_letter

# ---------- html ----------
CSS = """
@page { size: A4; margin: 8mm 10mm; }
* { box-sizing: border-box; }
body { font-family: "Noto Sans CJK KR","NanumGothic","Malgun Gothic","Apple SD Gothic Neo",sans-serif; color:#1a1a1a; font-size:8.6pt; line-height:1.35; margin:0; }
h1 { font-size:15pt; font-weight:700; margin:0; }
.sub { color:#666; font-size:8pt; margin-top:1px; }
.drv { font-size:7.6pt; color:#222; margin-top:3px; line-height:1.35; }
.drv b { color:#b3261e; margin-right:3px; }
.drv span { margin-right:6px; }
.top { display:flex; justify-content:space-between; align-items:flex-end; border-bottom:2px solid #1a1a1a; padding-bottom:4px; }
.score { text-align:right; white-space:nowrap; flex-shrink:0; margin-left:12px; font-size:8.6pt; }
.score b { font-size:16pt; }
.rt { flex-shrink:0; display:flex; flex-direction:column; align-items:flex-end; margin-left:10px; }
.rt img { display:block; margin-bottom:2px; }
.rrow { display:flex; align-items:flex-end; }
.tscore { flex-shrink:0; margin:0 14px; padding:3px 14px; border-radius:6px; text-align:center; border:1.5px solid #999; }
.tscore .tl { font-size:7.5pt; color:#444; } .tscore .tv { font-size:22pt; font-weight:700; line-height:1.05; }
.tscore .tv span { font-size:9pt; font-weight:400; color:#666; margin-left:2px; }
.tscore.sok { border-color:#0a7a1e; background:#e9f6ec; } .tscore.sok .tv { color:#0a7a1e; }
.tscore.smid { border-color:#b07400; background:#fdf4e1; } .tscore.smid .tv { color:#b07400; }
.tscore.sng { border-color:#c62828; background:#fdecec; } .tscore.sng .tv { color:#c62828; }
.verdict { margin:5px 0 4px; padding:5px 9px; background:#f3f5f8; border-left:4px solid #257de0; font-size:8.6pt; }
.charts { display:flex; justify-content:space-between; align-items:flex-end; margin:2px 0 0; }
.charts img { display:block; }
.note { color:#777; font-size:6.8pt; line-height:1.3; }
table { width:100%; border-collapse:collapse; font-size:7.7pt; margin-top:4px; }
th { background:#1a1a1a; color:#fff; font-weight:500; padding:3px 4px; text-align:left; }
td { border-bottom:1px solid #fff; padding:1.6px 4px; vertical-align:middle; }
body.cmp td { padding:0.9px 4px; line-height:1.25; } body.cmp h1 { font-size:13pt; white-space:nowrap; } body.cmp .verdict { margin:3px 0 2px; padding:3px 8px; }
td.L { width:64px; text-align:center; border-right:2px solid #fff; border-bottom:2px solid #fff; }
td.L .k { font-size:14pt; font-weight:700; line-height:1.1; }
td.L .n { font-size:6.8pt; color:#444; }
td.L .a { font-weight:700; font-size:8pt; margin-top:1px; }
td.L .s { font-size:6.4pt; color:#666; }
tr.lastsub td { border-bottom:2px solid #fff; }
.Lok { background:#cfeed6; } .Lmid { background:#fbe7bd; } .Lng { background:#f8cfcf; }
.rok { background:#eef8f0; } .rmid { background:#fdf6e6; } .rng { background:#fdeeee; } .rna { background:#f4f4f4; }
td.c { width:136px; } td.cr { width:122px; color:#444; } td.j { width:32px; white-space:nowrap; text-align:center; font-weight:700; font-size:9pt; }
.ok { color:#0a7a1e; } .mid { color:#b07400; } .ng { color:#c62828; } .na { color:#999; }
.core { color:#b07400; font-size:7pt; }
.auto { white-space:nowrap; color:#888; font-size:5.8pt; border:0.5px solid #bbb; border-radius:2px; padding:0 2px; margin-left:3px; vertical-align:1px; }
.rule { color:#666; font-size:6.8pt; margin-top:2px; }
.box { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:4px; font-size:8pt; }
.box div { border:0.6px solid #ccc; border-radius:4px; padding:4px 8px; }
.box b { display:block; margin-bottom:1px; }
ul { margin:0; padding-left:14px; } li { margin:0; }
.src { margin-top:4px; color:#777; font-size:6.6pt; border-top:0.6px solid #ccc; padding-top:3px; }
"""
SYM = {"ok": "○", "mid": "△", "ng": "✕", "na": "–"}
WORD = {"ok": "충족", "mid": "부분", "ng": "미충족"}

def e(s): return html.escape(str(s))

def flow_line(d):
    """판정 순서 한 줄: 시장 → 섹터 → 베이스 → RS (스크립트 계산값만)."""
    parts = []
    if d.get("_market_state"): parts.append(f"시장 {d['_market_state'][0]}")
    if d.get("_sector"): parts.append(f"섹터 {d['_sector']['verdict']}")
    if d.get("_base"):
        c = d["_base"]["current"]; pv = c.get("pivot")
        parts.append(f"베이스 {c['status']}" + (f", 피벗 {pv:,.2f}" if pv and pv < 1000 else f", 피벗 {pv:,.0f}" if pv else ""))
    rs = d.get("_rs")
    if rs and rs.get("ok"):
        parts.append(f"RS 백분위 {rs['percentile']}" if rs.get("percentile") is not None else f"RS 백분위 확인 불가(지수 대비 {rs['rel']:+.0f}%p)")
    return f'<div class="note"><b>판정 순서:</b> {e(" → ".join(parts))}</div>' if parts else ""

def build_html(d, chart_paths):
    letters = []
    for L in d["canslim"]:
        v, avg = score_letter(L["subs"]); letters.append((L, v, avg))
    cnt = {k: sum(1 for _, v, _ in letters if v == k) for k in ("ok", "mid", "ng")}
    score = eng.total_score(letters)
    score_txt = "–" if score is None else str(score)
    scls = "" if score is None else ("sok" if score >= 70 else "smid" if score >= 50 else "sng")
    trs = []
    for L, v, avg in letters:
        subs = L["subs"]; n = len(subs)
        for i, s in enumerate(subs):
            sv = s["verdict"]
            cls = f"r{sv}" + (" lastsub" if i == n - 1 else "")
            lead = ""
            if i == 0:
                avgtxt = f"{avg:.2f}점" if avg is not None else "–"
                lead = (f'<td class="L L{v}" rowspan="{n}"><div class="k">{e(L["k"])}</div>'
                        f'<div class="n">{e(L["name"])}</div><div class="a {v}">{WORD[v]}</div>'
                        f'<div class="s">평균 {avgtxt}</div></td>')
            star = '<span class="core">★</span> ' if s.get("core") else ""
            autom = ""
            trs.append(f'<tr class="{cls}">{lead}<td class="c">{star}{e(s["check"])}{autom}</td>'
                       f'<td class="cr">{e(s["criterion"])}</td><td>{e(s["status"])}</td>'
                       f'<td class="j {sv}">{SYM[sv]}</td></tr>')
    def box(b, cls):
        items = "".join(f"<li>{e(i)}</li>" for i in b["items"])
        return f'<div><b class="{cls}">{e(b["title"])}</b><ul>{items}</ul></div>'
    _dv = d.get("drivers") or []
    drv = ('<div class="drv"><b>주가 동인</b>' + "".join(f'<span>{"①②③④"[i]} {e(x)}</span>' for i, x in enumerate(_dv[:4])) + '</div>') if _dv else ""
    wk = f'<img src="{d["_weekly"]}" style="width:3.7in">' if d.get("_weekly") else ""
    imgs = "".join(f'<img src="{p}" style="width:{w}in">' for p, w in chart_paths)
    note = (f"단위: {e(d.get('unit','백만'))}. 파랑=매출, 청록=순이익(흑자), 빨강 빗금=적자. 막대 위=값, 막대 안(또는 위 색글씨)=전년 동기 대비; "
            "흑전·적전·적축·적확. 부분연도는 전년 같은 분기 합계와 비교. " + e(d.get("note_extra", "")))
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><style>{CSS}</style></head><body class="{'cmp' if d.get('_weekly') else ''}">
<div class="top"><div style="flex:1;min-width:0"><h1>{e(d['title'])}</h1><div class="sub">{e(d['subtitle'])}</div>{drv}</div>
<div class="rt">{wk}<div class="rrow"><div class="tscore {scls}"><div class="tl">종합점수</div><div class="tv">{score_txt}<span>/100</span></div></div>
<div class="score"><span class="ok">충족 {cnt['ok']}</span> · <span class="mid">부분 {cnt['mid']}</span> · <span class="ng">미충족 {cnt['ng']}</span><br><b>{e(d['overall'])}</b></div></div></div></div>
<div class="verdict"><b>결론:</b> {e(d['conclusion'])}</div>{flow_line(d)}
<div class="charts">{imgs}</div>
<div class="note">{note}</div>
<table><tr><th style="text-align:center">항목</th><th>세부 체크 (★ 핵심)</th><th>오닐 기준</th><th>현황</th><th style="text-align:center">판정</th></tr>{''.join(trs)}</table>
<div class="rule">판정 방식: 모든 세부 체크는 원자료 숫자로 스크립트가 기준표대로 판정(– = 공개 데이터 없음). 세부 판정 ○=2·△=1·✕=0점(– 데이터 미확인은 제외) 평균 1.5 이상 충족, 0.8 이상 부분, 미만 미충족. ★ 핵심 체크가 ✕ 또는 –이면 최대 '부분'. 종합점수 = 항목 평균을 가중(C20·A15·N15·S10·L15·I10·M15)한 100점 만점.</div>
<div class="box">{box(d['watch_box'],'ok')}{box(d['risk_box'],'ng')}</div>
<div class="src">출처: {e(d['sources'])} 본 자료는 투자 권유가 아니며, 투자 판단의 책임은 본인에게 있습니다.</div>
</body></html>""", letters

def find_chrome():
    for p in ["/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/opt/pw-browsers/chromium",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]:
        if os.path.exists(p): return p
    return None

def to_pdf(html_path, out):
    """PDF 변환. 브라우저(playwright)가 없는 환경(폰 앱 샌드박스 등)이면 같은 이름의 .html을 남기고 False."""
    import pathlib
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exe = find_chrome()
            b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
            pg = b.new_page(); pg.goto(pathlib.Path(html_path).resolve().as_uri()); pg.wait_for_timeout(500)
            for sc in (1.0, 0.95, 0.9):  # 글꼴 폭이 넓은 환경(Windows 맑은 고딕)에서 2장이 되면 살짝 축소
                pg.pdf(path=out, format="A4", prefer_css_page_size=True, print_background=True, scale=sc)
                try:
                    from pypdf import PdfReader
                    if len(PdfReader(out).pages) <= 1: break
                except Exception: break
            b.close()
        return True
    except Exception as ex:
        import base64, re
        alt = os.path.splitext(out)[0] + ".html"
        src_dir = os.path.dirname(html_path)
        def inline(m):  # 차트 SVG를 HTML 안에 넣어 파일 하나로 만든다
            b64 = base64.b64encode(open(os.path.join(src_dir, m.group(1)), "rb").read()).decode()
            return f'src="data:image/svg+xml;base64,{b64}"'
        page = re.sub(r'src="([^"/]+\.svg)"', inline, open(html_path, encoding="utf-8").read())
        open(alt, "w", encoding="utf-8").write(page)
        print(f"PDF 변환 불가({type(ex).__name__}: {ex}) → 한 파일 HTML로 저장: {alt} (브라우저에서 열어 인쇄→PDF 가능)")
        return False

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("data"); ap.add_argument("out")
    ap.add_argument("--check", action="store_true", help="validate & print verdicts only, no output file")
    ap.add_argument("--pdf", action="store_true", help="PNG와 같은 이름의 PDF도 저장")
    ap.add_argument("--dpi", type=int, default=200, help="PNG 해상도(기본 200dpi, A4 1654x2339px)")
    a = ap.parse_args()
    d = json.load(open(a.data, encoding="utf-8"))
    base = os.path.dirname(os.path.abspath(a.data))
    if "canslim" not in d:
        letters, missing, market = eng.build_canslim(d, base)
        if missing:
            print("MISSING / REJECTED (metrics에 객관 지표 입력, 데이터 없으면 manual na+사유):"); [print("  -", m) for m in missing]
            sys.exit(2)
        d["canslim"] = letters
        if market:
            for k, an in market.items():
                print(f"[market] {k}: 분산일 {an['dist_active']}회 {[x[0][5:] for x in an['dist_list'] if not x[2]]}, "
                      f"고점 대비 {an['drawdown_pct']}%, 50일선 {an['ma50_gap_pct']}%, FTD {an['ftd']}, 반등 {an['rally_day']}일차 (최근 {an['last_date']})")
        if d.get("_market_state"):
            st, why = d["_market_state"]; print(f"[market state] {st} — {why}")
        if d.get("_sector"):
            print("[sector]", d["_sector"]["text"])
        if d.get("_rs"):
            print("[rs]", oneil_rs.summary(d["_rs"]) if d["_rs"].get("ok") else d["_rs"]["why"])
        if d.get("_inst"):
            print("[inst]", inst_flow.summary(d["_inst"]))
        if d.get("_base"):
            c = d["_base"]["current"]; print(f"[base] {c['status']}, 피벗 {c.get('pivot')} ({c.get('pivot_src', '-')})")
            if d["_base"]["note"]: print("[base]", d["_base"]["note"])
    scored = [(L, *eng.score_letter(L["subs"])) for L in d["canslim"]]
    ov, m_ng = eng.overall(scored)
    d.setdefault("overall", ov)
    for L, v, avg in scored:
        subs = " ".join(f"{x.get('id', '')}{'○△✕–'['ok mid ng na'.split().index(x['verdict'])]}" for x in L["subs"])
        print(f"{L['k']}: {WORD[v]} (avg {None if avg is None else round(avg, 2)})  {subs}")
    print(f"overall: {d['overall']}  score: {eng.total_score(scored)}/100" + ("  / M 미충족 → 신규 진입 보류 명시" if m_ng else ""))
    if a.check: return
    setup_font()
    work = tempfile.mkdtemp(prefix="canslim_")
    if d.get("weekly_csv"):
        wp = os.path.join(work, "weekly.svg")
        bs = draw_weekly(wp, os.path.join(base, d["weekly_csv"]))
        d["_weekly"] = "weekly.svg"; d["_chart_h"] = 1.3
        print("weekly B:", bs or "없음(최근 52주 내 유효 베이스 돌파 없음)")
    build_charts(d, work)
    charts = [("y_rev.svg", 1.25), ("y_ni.svg", 1.25), ("q_rev.svg", 2.5), ("q_ni.svg", 2.5)]  # 연간 매출·순이익 → 분기 매출·순이익
    page, _ = build_html(d, charts)
    hp = os.path.join(work, "page.html")
    open(hp, "w", encoding="utf-8").write(page)
    out = os.path.abspath(a.out)
    want_png = not out.lower().endswith(".pdf")
    if want_png and not out.lower().endswith(".png"): out += ".png"
    pdf = (os.path.splitext(out)[0] + ".pdf") if (not want_png or a.pdf) else os.path.join(work, "page.pdf")
    if not to_pdf(hp, pdf):  # 브라우저 없음 → 한 파일 HTML을 출력 위치로 옮긴다
        alt = os.path.splitext(pdf)[0] + ".html"; dst = os.path.splitext(out)[0] + ".html"
        if os.path.exists(alt) and alt != dst:
            import shutil; shutil.move(alt, dst); print("html:", dst)
        return
    try:
        from pypdf import PdfReader
        n = len(PdfReader(pdf).pages)
        print(f"pages={n}" + ("  (WARNING: >1 page — shorten status text)" if n > 1 else ""))
    except Exception:
        pass
    if want_png:
        if pdf_to_png(pdf, out, hp, a.dpi): print("png:", out)
        if a.pdf: print("pdf:", pdf)
    else:
        print("pdf:", pdf)
        prev = os.path.join(work, "preview.png")
        if pdf_to_png(pdf, prev, hp, 110): print("preview:", prev)

def pdf_to_png(pdf, png, html_path, dpi=200):
    """1쪽 PDF를 PNG로. pdftoppm → pypdfium2 → playwright 스크린샷 순으로 시도."""
    import shutil, pathlib
    try:
        stem = os.path.splitext(png)[0]
        subprocess.run(["pdftoppm", "-r", str(dpi), "-png", "-singlefile", "-f", "1", "-l", "1", pdf, stem],
                       check=True, capture_output=True)
        if os.path.abspath(stem + ".png") != os.path.abspath(png): shutil.move(stem + ".png", png)
        return True
    except Exception:
        pass
    try:  # Windows 등 pdftoppm이 없으면
        import pypdfium2 as pdfium
        pdfium.PdfDocument(pdf)[0].render(scale=dpi / 72).to_pil().save(png)
        return True
    except Exception:
        pass
    try:  # 마지막 수단: A4 폭(794px) 페이지를 그대로 캡처
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            exe = find_chrome()
            b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
            pg = b.new_page(viewport={"width": 794, "height": 1123}, device_scale_factor=dpi / 96)
            pg.goto(pathlib.Path(html_path).resolve().as_uri()); pg.wait_for_timeout(500)
            pg.add_style_tag(content="body{padding:8mm 10mm;}")
            pg.screenshot(path=png, full_page=True); b.close()
        return True
    except Exception as ex:
        print(f"PNG 변환 불가({type(ex).__name__}) → PDF만 생성: {pdf}")
        return False

if __name__ == "__main__":
    main()
