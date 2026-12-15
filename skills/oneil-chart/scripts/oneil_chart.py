#!/usr/bin/env python3
"""오닐차트: 주봉 CSV → 오닐 매수(B)·매도(S) 타점 차트 PNG + 신호 요약.

사용: python3 oneil_chart.py weekly.csv --name "A10 Networks" --ticker ATEN --cur '$' --out ATEN_ONeil.png
CSV 열: date,open,high,low,close,volume (주봉, 최근 약 2년, 순서 무관)

규칙(윌리엄 오닐) — 상세는 SKILL.md 표
  베이스·피벗: oneil_base.py(canslim-analysis와 공용)가 판정. 피벗 = 핸들 고점 > 더블바텀 가운데 고점 > 좌측 고점.
  B  : 유효 베이스의 피벗을 주봉 종가로 돌파 + 거래량 직전 10주 평균 1.4배 이상. 매수가 = 피벗. 종가 +5% 초과면 '추격 구간'.
       거래량 미달·베이스 무효 돌파는 ×(매수 아님). 손절 뒤 같은 베이스 재돌파는 새 B.
  손절: 매수가 -8% 이하로 주중 저가가 내려간 첫 주.   ▼: 돌파 후 종가가 피벗 아래로 재진입(경고).
  S1 : 고가가 매수가 +20%에 처음 닿은 주. 돌파 후 3주 안에 +20%면 8주 보유(그동안 손절만 봄).
  S2 : 주봉 종가 10주선 이탈 + (거래량 10주 평균 이상 또는 2주 연속 이탈). 사이클 종료.
  SC : B 8주 후 상승 주마다 그 주까지의 정보로 ①18주↑ ②최대 주간 상승 ③최대 주간 거래량 ④3주 +25%↑ 점검.
       [①+②~④ 중 2개] 또는 [②③④ 모두]면 그 주 종가 매도.
  다음 계획: 진행 중 사이클이 없으면 현재 베이스의 피벗으로 손절 -8%·익절 +20~25% 선을 그림.
"""
import argparse, csv, json, math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oneil_base as ob
import oneil_rs
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm

def setup_font():
    for f in fm.findSystemFonts():
        if "NotoSansCJK" in f or "NotoSansKR" in f or "Nanum" in f:
            fm.fontManager.addfont(f)
    for name in ("Noto Sans CJK KR", "NanumGothic", "Noto Sans KR", "Malgun Gothic", "Apple SD Gothic Neo"):  # 뒤 둘은 PC(Windows·Mac)
        if any(name == x.name for x in fm.fontManager.ttflist):
            plt.rcParams["font.family"] = name; break
    plt.rcParams["axes.unicode_minus"] = False
    if "text.parse_math" in plt.rcParams: plt.rcParams["text.parse_math"] = False  # $ 기호를 수식으로 해석하지 않음

def load(path):
    rows = []
    for x in csv.DictReader(open(path, encoding="utf-8-sig")):
        try:
            rows.append({"date": x["date"][:10], **{k: float(str(x[k]).replace(",", "")) for k in ("open", "high", "low", "close", "volume")}})
        except (KeyError, ValueError):
            continue
    rows.sort(key=lambda r: r["date"])
    # 같은 주(월요일 기준)에 행이 두 개 이상이면(예: 진행 중인 주의 실시간 행) 한 주봉으로 합침
    import datetime as _dt
    merged = {}
    for r in rows:
        d = _dt.date.fromisoformat(r["date"]); wk = (d - _dt.timedelta(days=d.weekday())).isoformat()
        if wk not in merged:
            merged[wk] = dict(r, date=wk)
        else:
            m = merged[wk]; m["high"] = max(m["high"], r["high"]); m["low"] = min(m["low"], r["low"])
            m["close"] = r["close"]; m["volume"] += r["volume"]
    return list(merged.values())

def analyze(R, stop_pct=8, tgt=(20, 25), idx_close=None):
    """B = oneil_base의 베이스 돌파 중 '유효 베이스 + 돌파 거래량 1.4배 이상'인 주. 매수가 = 피벗."""
    c = [r["close"] for r in R]
    ma10 = [sum(c[i-9:i+1]) / 10 if i >= 9 else None for i in range(len(R))]
    ma40 = [sum(c[i-39:i+1]) / 40 if i >= 39 else None for i in range(len(R))]
    vavg = lambda k: sum(x["volume"] for x in R[max(0, k-10):k]) / max(1, min(10, k))
    base = ob.analyze(R, idx_close)
    cycles, busy_until, skipped = [], -1, []
    for ev in base["events"]:
        i = ev["i"]
        if not ev["buy"]:
            skipped.append(ev); continue
        if i <= busy_until: continue
        pv = ev["pivot"]
        cyc = {"b": i, "pivot": pv, "buy": pv, "wclose": c[i], "chase": ev["chase"], "volx": ev["volx"], "event": ev}
        buy = pv; stop = buy * (1 - stop_pct / 100); t1 = buy * (1 + tgt[0] / 100)
        hold8 = any(R[k]["high"] >= t1 for k in range(i, min(i + 4, len(R))))
        cyc["hold8"] = hold8
        end = None; mg, mv = -9.0, 0.0
        for k in range(i + 1, len(R)):
            if "stop" not in cyc and "s1" not in cyc and R[k]["low"] <= stop:
                cyc["stop"] = k; end = k; break
            if "below_pivot" not in cyc and c[k] < pv:
                cyc["below_pivot"] = k          # 돌파 후 피벗 아래 종가 재진입(경고, 사이클은 유지)
            if "s1" not in cyc and R[k]["high"] >= t1 and (not hold8 or k >= i + 8):
                cyc["s1"] = k
            g = c[k] / c[k-1] - 1; newg = g > mg and g > 0; newv = R[k]["volume"] > mv
            mg = max(mg, g); mv = max(mv, R[k]["volume"])
            r3 = c[k] / c[k-3] - 1 >= 0.25 if k >= 3 else False
            sig = {"18주 이상": k - i >= 18, "최대 주간 상승": newg, "최대 주간 거래량": newv, "3주 +25%↑": r3}
            late = sum(v for kk, v in sig.items() if kk != "18주 이상")
            if g > 0 and k - i >= 8 and ((sig["18주 이상"] and late >= 2) or late >= 3):
                cyc["sc"] = k; cyc["climax_sig"] = sig; end = k; break
            if hold8 and k < i + 8:
                continue                        # 8주 보유 중에는 손절만 본다
            if ma10[k] is not None and c[k] < ma10[k]:
                heavy = R[k]["volume"] >= vavg(k)
                twice = ma10[k-1] is not None and c[k-1] < ma10[k-1]
                if heavy or twice:              # 대량 이탈, 또는 2주 연속 종가 이탈
                    cyc["s2"] = k; cyc["s2_why"] = "대량 이탈" if heavy else "2주 연속 이탈"; end = k; break
        seg = range(i, (end if end is not None else len(R) - 1) + 1)
        top = max(seg, key=lambda k: R[k]["high"]); cyc["top"] = top
        cyc["ext40"] = (R[top]["high"] / ma40[top] - 1) * 100 if ma40[top] else None
        cyc["climax"] = "sc" in cyc
        cyc["active"] = end is None
        cycles.append(cyc)
        busy_until = end if end is not None else len(R)
    return ma10, ma40, cycles, base, skipped

def fmt(v, cur):
    if cur == "$": return (r"\$" if "text.parse_math" not in plt.rcParams else "$") + f"{v:,.2f}"
    return f"{v:,.0f}{cur}"

def draw(R, ma10, cycles, name, ticker, cur, out, show=66, look=52, base=None, skipped=(), idx_close=None, rs=None, wp=None, ac=None):
    RP = 14 if cur == "$" else 18                 # 오른쪽 계획선 라벨 여백(주 단위)
    n0 = max(0, len(R) - show)
    for cy in cycles:  # 표시 구간 안에서 끝나는(또는 진행 중인) 사이클은 B부터 보이게 앞당김
        e = cy.get("sc", cy.get("s2", cy.get("stop", len(R) - 1)))
        if e >= n0 and cy["b"] < n0 + 2: n0 = max(0, cy["b"] - 8)
    V = R[n0:]; n = len(V)
    # 레이아웃: 왼쪽 차트 + 오른쪽 조건 패널(미너비니 차트와 같은 양식)
    fig = plt.figure(figsize=(17, 9.6))
    hr = [4, 0.7, 1] if idx_close else [4, 1]
    gs = fig.add_gridspec(len(hr), 2, width_ratios=[2.45, 1], height_ratios=hr, hspace=0.04, wspace=0.08,
                          left=0.015, right=0.99, top=0.9, bottom=0.09)
    ax = fig.add_subplot(gs[0, 0]); axr = fig.add_subplot(gs[1, 0], sharex=ax) if idx_close else None
    av = fig.add_subplot(gs[-1, 0], sharex=ax); tx = fig.add_subplot(gs[:, 1]); tx.axis("off")
    up, dn = "#d32f2f", "#1565c0"
    for j, r in enumerate(V):
        col = up if r["close"] >= r["open"] else dn
        ax.vlines(j, r["low"], r["high"], color=col, linewidth=0.9)
        lo, hi = sorted((r["open"], r["close"]))
        ax.add_patch(plt.Rectangle((j - 0.33, lo), 0.66, max(hi - lo, (r["high"] - r["low"]) * 0.03 + 1e-9), color=col, linewidth=0))
        av.bar(j, r["volume"], color=col, width=0.66, alpha=0.75)
    if wp and wp.get("days"):  # 진행 중인 주: 일봉을 합친 옅은 캔들(B 판정에는 쓰지 않음)
        ds = wp["days"]; o_, c_ = ds[0].get("open", ds[0]["close"]), ds[-1]["close"]
        h_, l_ = max(x["high"] for x in ds), min(x.get("low", x["close"]) for x in ds)
        col = up if c_ >= o_ else dn
        ax.vlines(n, l_, h_, color=col, linewidth=0.9, alpha=0.5)
        lo, hi = sorted((o_, c_))
        ax.add_patch(plt.Rectangle((n - 0.33, lo), 0.66, max(hi - lo, (h_ - l_) * 0.03 + 1e-9), fill=False, ec=col, linewidth=1.1, linestyle="--"))
        av.bar(n, sum(x["vol"] for x in ds), color=col, width=0.66, alpha=0.3)
        ax.text(n, h_, f" 진행 주\n {ds[-1]['date'][5:]}까지", fontsize=6.8, color="#555", va="bottom", ha="center")
        if wp.get("pivot"):
            ax.hlines(wp["pivot"], n - 6, n + 1.5, color="#6a1b9a", linewidth=1.1, linestyles="--")
            ax.text(n + 1.8, wp["pivot"], f"베이스 피벗 {fmt(wp['pivot'], cur)}", fontsize=7.3, color="#6a1b9a", va="center")
    xs = [j for j in range(n) if ma10[n0 + j] is not None]
    ax.plot(xs, [ma10[n0 + j] for j in xs], color="#f39c12", linewidth=1.8)
    if idx_close:  # RS선(종목/지수): 가격 패널 하단 20% 띠에 정규화해서 그림, 52주 최고치는 점
        rl = [(j, V[j]["close"] / idx_close[V[j]["date"]]) for j in range(n) if V[j]["date"] in idx_close]
        if len(rl) > 5:
            b0 = rl[0][1]
            rl = [(j, v / b0 * 100) for j, v in rl]   # 표시 시작 주 = 100으로 지수화(종목/지수 비율)
            vals = [v for _, v in rl]
            axr.plot([j for j, _ in rl], vals, color="#455a64", linewidth=1.1)
            axr.axhline(100, color="#999", linewidth=0.6, linestyle=":")
            # 52주 최고치(최근 52주 구간)
            r52 = rl[-52:]; jmax = max(r52, key=lambda x: x[1])
            axr.plot([jmax[0]], [jmax[1]], marker="o", ms=3.5, color="#1a7f37")
            axr.text(jmax[0], jmax[1], f"52주 최고 {jmax[1]:.1f}", fontsize=6.8, color="#1a7f37", va="bottom", ha="center")
            cur_v = rl[-1][1]
            axr.plot([rl[-1][0]], [cur_v], marker="o", ms=3.5, color="#455a64")
            axr.text(rl[-1][0] + 0.8, cur_v, f"현재 {cur_v:.1f} (52주 최고 대비 {(cur_v / jmax[1] - 1) * 100:+.1f}%)", fontsize=7.2, color="#455a64", va="center")
            lo_v, hi_v = min(vals), max(vals); pad_v = (hi_v - lo_v) * 0.18 or 1
            axr.set_ylim(lo_v - pad_v, hi_v + pad_v * 1.4)
            if rs and rs.get("ok"):
                pct = rs.get("percentile")
                axr.text(0.005, 0.97, f"RS선 = 종목/지수, {V[rl[0][0]]['date'][2:7].replace('-', '.')} = 100 · 가중 RS {rs['score']:+.1f}% vs 지수 {rs['index_score']:+.1f}% → {rs['rel']:+.1f}%p · "
                         + (f"RS 백분위 {pct}" if pct is not None else "RS 백분위 확인 불가"),
                         transform=axr.transAxes, fontsize=7.2, color="#263238", va="top", fontweight="bold")
        axr.yaxis.tick_right(); axr.tick_params(axis="y", labelsize=7, length=2)
        axr.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4))
        axr.grid(axis="y", alpha=0.15)
        for sp in ("top", "left"): axr.spines[sp].set_visible(False)
    lo_all = min(r["low"] for r in V); hi_all = max(r["high"] for r in V)
    last = R[-1]; act = cycles[-1] if cycles and cycles[-1]["active"] else None
    plan_hi = None
    if act:
        plan_hi = act["buy"] * 1.25
    else:
        pv = (base or {}).get("current", {}).get("pivot")
        if pv and last["close"] < pv * 1.05: plan_hi = pv * 1.25
    ymax = max(hi_all, plan_hi or 0); rng = ymax - lo_all
    vis = sum(1 for cy in cycles if cy["b"] >= n0)
    nl = 2 if vis <= 1 else 3                      # 라벨 줄 수(사이클이 많으면 3줄)
    lo_f = [0.035, 0.115, 0.195][:nl]; hi_f = [0.06, 0.14, 0.22][:nl]
    T = 1 / (1 - (lo_f[-1] + 0.05) - (hi_f[-1] + 0.05))
    LOG = ymax / max(lo_all, 1e-9) > 3.5             # 가격 범위가 3.5배 넘으면 로그 눈금
    fw = (lambda v: math.log10(v)) if LOG else (lambda v: v)
    bw = (lambda v: 10 ** v) if LOG else (lambda v: v)
    tl, th = fw(lo_all), fw(ymax); tr = th - tl
    t0, t1 = tl - tr * (lo_f[-1] + 0.05) * T, th + tr * (hi_f[-1] + 0.05) * T
    if LOG: ax.set_yscale("log")
    y0, y1 = bw(t0), bw(t1); ax.set_ylim(y0, y1); H = y1 - y0
    lanes = {False: [bw(t0 + (t1 - t0) * f) for f in lo_f], True: [bw(t1 - (t1 - t0) * f) for f in hi_f]}
    box = lambda fc: dict(boxstyle="round,pad=0.3", fc=fc, ec="none")
    FS = 8.0 if vis <= 1 else 7.2
    XU = (n + RP + 1) / (ax.get_position().width * fig.get_figwidth())  # x 단위 / 인치
    placed = {(side, L): [] for side in (False, True) for L in range(nl)}
    def half_w(text, fs):
        w = max(sum(1.0 if ord(ch) > 0x2E80 else 0.6 for ch in line) for line in text.split("\n"))
        return (w * fs / 72 + 0.12) / 2 * XU
    def place(xp, hw, side):
        best = None
        for L in range(nl):
            for step in range(0, n):
                for sgn in ((0,) if step == 0 else (1, -1)):
                    x = min(max(xp + sgn * step, hw - 1), n + 10 - hw)
                    if all(x + hw < a0 or x - hw > a1 for a0, a1 in placed[(side, L)]):
                        cost = abs(x - xp) + L * 6
                        if best is None or cost < best[0]: best = (cost, x, L)
                        break
                else:
                    continue
                break
        if best is None: best = (0, xp, 0)
        _, x, L = best; placed[(side, L)].append((x - hw, x + hw))
        return x, lanes[side][L]
    def J(i): return i - n0
    def ann(text, i, yv, fc, want_hi, k=0, dx=0, plain=False):
        xj = J(i); fs = FS - (0.4 if plain else 0)
        x, y = place(xj + dx, half_w(text, fs), want_hi)
        if plain:
            ax.annotate(text, xy=(xj, yv), xytext=(x, y), fontsize=fs, color="#444", ha="center", va="center",
                        arrowprops=dict(arrowstyle="-", color="#999", lw=0.8))
        else:
            ax.annotate(text, xy=(xj, yv), xytext=(x, y), fontsize=fs, fontweight="bold", color="#fff",
                        ha="center", va="center", bbox=box(fc), arrowprops=dict(arrowstyle="-|>", color=fc, lw=1.3))
    lines = []
    for k, cy in enumerate(cycles):
        b = cy["b"]; buy = cy["buy"]
        if b < n0: continue
        jb = J(b)
        ax.hlines(cy["pivot"], max(jb - 9, 0), jb, color="#7b1fa2", linewidth=1, linestyle="--")
        ax.text(max(jb - 9, 0), cy["pivot"], f"피벗 {fmt(cy['pivot'], cur)}", fontsize=7.5, color="#7b1fa2", va="bottom")
        gapc = (cy["wclose"] / buy - 1) * 100; bs = cy["event"]["base"]
        btxt = f"B 매수 {fmt(buy, cur)}(피벗)\n{bs['type']} {bs['stage']}단계·깊이 {bs['depth_pct']:.0f}%·{bs['weeks']}주\n종가 {gapc:+.1f}% · 거래량 {cy['volx']:.1f}배"
        if cy["chase"]: btxt += "\n※ 추격 구간"
        ann(btxt, b, V[jb]["low"], "#7b1fa2", False, k, dx=-2)
        lines.append(f"B  {R[b]['date']} 주 {bs['type']}({bs['stage']}단계, 깊이 {bs['depth_pct']}%, {bs['weeks']}주) 피벗 {fmt(buy, cur)}({cy['event']['pivot_src']}) 돌파 매수(주봉 종가 {fmt(cy['wclose'], cur)}, 피벗 대비 {gapc:+.1f}%, 거래량 10주 평균 {cy['volx']:.1f}배)"
                     + (" — 추격 구간: 종가 기준 신규 매수 금지, 피벗~+5% 되돌림 때만" if cy["chase"] else ""))
        if "below_pivot" in cy:
            bp = cy["below_pivot"]; ax.plot([J(bp)], [R[bp]["close"]], marker="v", ms=6, color="#555", zorder=6)
            lines.append(f"경고 {R[bp]['date']} 주 종가 {fmt(R[bp]['close'], cur)}로 피벗 아래 재진입(돌파 실패 징후)")
        end = cy.get("s1", cy.get("stop", cy.get("s2", min(b + 8, len(R) - 1))))
        ax.hlines(buy * 0.92, jb, min(J(end), n - 1), color="#c62828", linewidth=1.1, linestyle=":")
        if "stop" not in cy:
            ax.text(min(J(end), n - 1) + 0.5, buy * 0.92, f"손절 {fmt(buy*0.92, cur)}", fontsize=6.6, color="#c62828", va="center")
        if "stop" in cy:
            s = cy["stop"]; ann(f"손절 -8%\n{fmt(buy*0.92, cur)}", s, buy * 0.92, "#c62828", False, k + 1, dx=2)
            lines.append(f"손절 {R[s]['date']} 주 {fmt(buy*0.92, cur)} (-8%)")
        if "s1" in cy:
            s = cy["s1"]
            ax.axhspan(buy * 1.20, buy * 1.25, xmin=(jb + 1.5) / (n + RP + 1), xmax=(J(s) + 4.5) / (n + RP + 1), color="#2e7d32", alpha=0.15)
            note = "8주 보유 후" if cy["hold8"] else f"{s - b}주차"
            ann(f"S1 익절 +20~25% ({note})\n{fmt(buy*1.2, cur)}~{fmt(buy*1.25, cur)}", s, buy * 1.22, "#2e7d32", True, k, dx=-3)
            lines.append(f"S1 {R[s]['date']} 주 익절 구간 {fmt(buy*1.2, cur)}~{fmt(buy*1.25, cur)} (+20~25%, {note})" + (" — 3주 내 +20%로 8주 보유 예외 적용" if cy["hold8"] else ""))
        t = cy["top"]; tg = (R[t]["high"] / buy - 1) * 100
        if "stop" in cy:
            continue
        if cy["climax"]:
            sc = cy["sc"]; rr = (R[sc]["close"] / buy - 1) * 100
            sig_txt = ", ".join(f"{kk}{'○' if vv else '✕'}" for kk, vv in cy["climax_sig"].items())
            ann(f"SC 클라이맥스 매도\n종가 {fmt(R[sc]['close'], cur)} ({rr:+.0f}%)", sc, R[sc]["high"], "#e65100", True, k + 1, dx=0)
            lines.append(f"SC {R[sc]['date']} 주 클라이맥스 매도, 종가 {fmt(R[sc]['close'], cur)} ({rr:+.0f}%) [{sig_txt}]")
        else:
            ann(f"고점 {fmt(R[t]['high'], cur)} (+{tg:.0f}%)\n클라이맥스 신호 없음", t, R[t]["high"], None, True, plain=True)
        if not cy["climax"]:
            lines.append(f"고점 {R[t]['date']} 주 {fmt(R[t]['high'], cur)} (+{tg:.0f}%) — 클라이맥스 신호 없음"
                         + (f" (40주선 대비 +{cy['ext40']:.0f}%)" if cy["ext40"] is not None else ""))
        if "s2" in cy:
            s = cy["s2"]; r = (R[s]["close"] / buy - 1) * 100
            vx = R[s]["volume"] / (sum(x["volume"] for x in R[s-10:s]) / 10)
            ann(f"S2 10주선 {cy['s2_why']}\n종가 {fmt(R[s]['close'], cur)} ({r:+.0f}%)", s, R[s]["close"], "#1565c0", False, k + 1, dx=3)
            lines.append(f"S2 {R[s]['date']} 주 종가 {fmt(R[s]['close'], cur)} ({r:+.0f}%), 10주선 {fmt(ma10[s], cur)} {cy['s2_why']}, 거래량 {vx:.1f}배")
        if cy["active"]:
            lines.append(f"진행 중: 현재 {fmt(last['close'], cur)} ({(last['close']/buy-1)*100:+.0f}%), 10주선 {fmt(ma10[-1], cur)} — 주봉 종가 이탈 시 S2")
    for ev in skipped:  # 매수 아닌 돌파(거래량 미달·베이스 무효)
        i = ev["i"]
        if i < n0: continue
        why = "거래량 미달" if ev["valid_base"] else "베이스 무효"
        ax.plot([J(i)], [R[i]["high"]], marker="x", ms=6, color="#888", zorder=6)
        ax.text(J(i), R[i]["high"], f" {why}\n {ev['volx']:.1f}배", fontsize=6.2, color="#777", va="bottom")
        lines.append(f"돌파 {ev['date']} 주 피벗 {fmt(ev['pivot'], cur)}, 거래량 {ev['volx']:.1f}배 — {why}라 매수 아님({ev['base']['type']}, 깊이 {ev['base']['depth_pct']}%, {ev['base']['weeks']}주)")
    lines.append(f"주봉 데이터 한계: 장중에만 피벗을 넘고 종가로 실패한 주 {base['intraweek_fails']}회는 B에서 빠짐(실제 매수였다면 손절 가능) → 복기 수익률은 낙관적")
    # 오른쪽 계획선
    nx = n - 1
    def plan(level, label, col, ls, bold=False, va="center"):
        ax.hlines(level, nx - 1, nx + 6, color=col, linewidth=1.1, linestyle=ls)
        if label: ax.text(nx + 6.3, level, label, fontsize=7.6, color=col, va=va, fontweight="bold" if bold else "normal")
    if act:
        buy = act["buy"]
        plan(buy * 1.25, f"익절 +20~25%\n{fmt(buy*1.2, cur)}~{fmt(buy*1.25, cur)}", "#2e7d32", "--", va="bottom"); plan(buy * 1.20, "", "#2e7d32", "--")
        plan(buy * 0.92, f"손절 -8% {fmt(buy*0.92, cur)}", "#c62828", ":", va="top")
        hy = buy * 0.92 * (0.88 if LOG else 1) - (0 if LOG else H * 0.06)
        lines.append(f"현재 상태: {base['current']['status']} (보유 사이클 진행 중)")
        ax.text(nx + 6.3, hy, f"보유 중 관리선\n현재 {fmt(last['close'], cur)} (매수가 대비 {(last['close']/buy-1)*100:+.0f}%)", fontsize=7.4, color="#333", va="top")
    else:
        cb = base["current"]; pv = cb.get("pivot")
        st = cb["status"]
        if pv and last["close"] < pv * 1.05 and not st.startswith("무효"):
            bs = cb["base"]
            ax.hlines(pv, max(0, nx - 20), nx, color="#7b1fa2", linewidth=1, linestyle="--")
            plan(pv * 1.25, f"익절 +20~25%\n{fmt(pv*1.2, cur)}~{fmt(pv*1.25, cur)}", "#2e7d32", "--", va="bottom"); plan(pv * 1.20, "", "#2e7d32", "--")
            plan(pv, f"다음 B 피벗 {fmt(pv, cur)}", "#7b1fa2", "--", True, va="bottom"); plan(pv * 0.92, f"손절 -8% {fmt(pv*0.92, cur)}", "#c62828", ":", va="top")
            # 상태·베이스 요약은 오른쪽 조건 패널에 표시
            lines.append(f"현재 상태: {st} — {bs['type']} {bs['stage']}단계, 깊이 {bs['depth_pct']}%, {bs['weeks']}주, 피벗 {fmt(pv, cur)}({cb['pivot_src']}), 현재 {fmt(last['close'], cur)} ({(last['close']/pv-1)*100:+.1f}%)")
            lines.append(f"다음 계획: 피벗 {fmt(pv, cur)}, 매수범위 상단 {fmt(pv*1.05, cur)}, 손절 {fmt(pv*0.93, cur)}~{fmt(pv*0.92, cur)}, 익절 {fmt(pv*1.2, cur)}~{fmt(pv*1.25, cur)}")
        else:
            lines.append(f"현재 상태: {st}" + (f" (피벗 {fmt(pv, cur)} 대비 {(last['close']/pv-1)*100:+.1f}%)" if pv else "") + " — 신규 매수 자리 아님, 다음 베이스를 기다림")
            ax.text(nx + 2, last["close"], f"현재 {fmt(last['close'], cur)}\n{st}", fontsize=7.4, color="#333", va="center")
        if cb.get("must"):
            m_ok = sum(1 for _, v in cb["must"] if v); p = sum(1 for _, v in cb["minus"] if v)
            lines.append(f"컵위드핸들 체크리스트(초안): 필수 {m_ok}/10, 감점 {p}/8 — 미충족: " + ", ".join(k for k, v in cb["must"] if v is False))
    ax.plot([nx], [last["close"]], marker="o", ms=4, color="#333", zorder=5)
    ax.set_xlim(-1, n + RP)
    ax.yaxis.tick_right(); ax.grid(axis="y", color="#eee", linewidth=0.6)
    for a in (ax, av):
        for sp in ("top", "left"): a.spines[sp].set_visible(False)
    av.yaxis.tick_right(); av.tick_params(axis="y", labelsize=7)
    av.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, p: f"{v/1e6:g}M" if v >= 1e6 else f"{v/1e3:g}K"))
    ticks = [j for j, r in enumerate(V) if j > 0 and r["date"][5:7] != V[j-1]["date"][5:7]]
    av.set_xticks(ticks); av.set_xticklabels([f"{V[t]['date'][2:4]}.{int(V[t]['date'][5:7])}" for t in ticks], fontsize=8)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, p: f"{v:,.0f}" if v >= 1000 else f"{v:g}"))
    if LOG:
        ax.yaxis.set_major_locator(matplotlib.ticker.LogLocator(base=10, subs=(1, 2, 3, 5, 7)))
        ax.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, p: f"{v:,.0f}" if v >= 1000 else f"{v:g}"))
    ax.set_yticks([t for t in ax.get_yticks() if lo_all * 0.7 <= t <= y1]); ax.set_ylim(y0, y1)
    ax.tick_params(axis="y", labelsize=8)
    ax.set_title(f"{name} ({ticker}) 주봉 · 오닐 매수(B)·매도(S) 타점", fontsize=13, fontweight="bold", loc="left")
    ax.set_title("주황선 = 10주 이동평균선", fontsize=8, color="#e67e00", loc="right")
    fig.text(0.01, 0.004, "규칙: B=유효 베이스(깊이≤50%, 평평 5주·컵 7주↑)의 피벗을 주봉 종가로 돌파 + 거래량 10주 평균 1.4배↑, 매수가=피벗, 종가 +5% 초과면 추격 구간 · ×=매수 아닌 돌파 · 손절 -8%·S1 +20~25%(3주 내 +20%면 8주 보유)\n"
             f"S2=10주선 대량 이탈 또는 2주 연속 이탈(8주 보유 중 제외) · ▼=피벗 아래 재진입 경고 · SC=클라이맥스(B 8주 후, 돌파 이후 최대 주간 상승·최대 거래량·3주 +25% 조건) · 데이터 마지막 주 {R[-1]['date']}", fontsize=6.8, color="#555", linespacing=1.4)
    if axr is not None: plt.setp(axr.get_xticklabels(), visible=False)
    plt.setp(ax.get_xticklabels(), visible=False)
    panel(fig, tx, R, cycles, base, cur, rs, wp)
    if ac:
        acol = {"매수 가능": "#1a7f37", "대기": "#1565c0", "대기(돌파 중)": "#1a7f37", "보유 관리": "#0d47a1"}.get(ac[0], "#c62828")
        import textwrap
        fig.text(0.015, 0.972, f"행동(신규 매수 관점): {ac[0]}", fontsize=12.5, fontweight="bold", color=acol)
        for q, ln in enumerate(textwrap.wrap(ac[1], 92)[:2]):
            fig.text(0.015, 0.952 - q * 0.017, ln, fontsize=8.4, color=acol)
    fig.savefig(out, dpi=150); plt.close(fig)
    return lines

SYM_C = {True: "#1a7f37", "mid": "#b7791f", False: "#c62828", None: "#777"}
SYM = {True: "○", "mid": "△", False: "×", None: "–"}  # ✕는 나눔고딕에 없어 ×를 쓴다


def load_daily(path):
    rows = []
    for x in csv.DictReader(open(path, encoding="utf-8-sig")):
        try:
            rows.append({"date": x["date"][:10], **{k: float(str(x[k]).replace(",", "")) for k in ("open", "high", "low", "close", "volume")}})
        except (KeyError, ValueError):
            continue
    rows.sort(key=lambda r: r["date"])
    return rows


def week_progress(R, base, cycles, D):
    """주봉 R(완결 주까지)의 베이스를 기준으로, 일봉 D에서 그 다음 주(진행 중인 주)의 돌파 진행 상황을 판정.
    주봉 B는 금요일 종가로 확정되므로, 진행 중에는 '종가 돌파 여부·일봉 거래량·주간 거래량 페이스'만 보여준다."""
    import datetime as _dt
    if not D: return None
    wk0 = _dt.date.fromisoformat(R[-1]["date"]); nxt = (wk0 + _dt.timedelta(days=7)).isoformat()
    W = [d for d in D if d["date"] >= nxt]
    if not W: return None
    cb = base["current"]; pv = cb.get("pivot")
    if not pv: return {"days": W, "pivot": None, "result": f"피벗 없음({cb['status']})"}
    i0 = next(k for k, d in enumerate(D) if d["date"] >= nxt)
    def v50(k):
        seg = D[max(0, k - 50):k]; return sum(x["volume"] for x in seg) / len(seg) if seg else 0
    days = []
    for k in range(i0, len(D)):
        d = D[k]; a = v50(k)
        days.append({"date": d["date"], "open": d["open"], "low": d["low"], "close": d["close"], "high": d["high"], "vol": d["volume"], "volx": d["volume"] / a if a else 0})
    wvol = sum(x["vol"] for x in days); wavg = sum(x["volume"] for x in R[-10:]) / min(10, len(R))
    need = wavg * 1.4; last = days[-1]; hi = max(x["high"] for x in days)
    bs = cb.get("base") or {}
    wk_after = (bs.get("weeks") or 0) + 1
    flat = bs.get("type") == "평평한 베이스" or (bs.get("depth_pct") or 99) <= 15
    min_w = 5 if flat else 7
    first = next((x for x in days if x["close"] > pv), None)
    out = {"days": days, "pivot": pv, "wvol": wvol, "need_wvol": need, "n": len(days), "high": hi, "close": last["close"],
           "dist": (last["close"] / pv - 1) * 100, "first": first, "weeks_if": wk_after, "min_weeks": min_w,
           "weeks_ok": wk_after >= min_w, "base_status": cb["status"]}
    if last["close"] > pv * 1.05: out["result"] = "추격 구간(피벗 +5% 초과)"
    elif last["close"] > pv: out["result"] = "종가 돌파 중(금요일 종가로 확정)"
    elif hi > pv: out["result"] = "장중 돌파 실패(종가 피벗 아래)"
    else: out["result"] = f"피벗 미도달({out['dist']:+.1f}%)"
    return out


def action(R, cycles, base, wp, cur):
    """맨 위 행동 한 줄: (라벨, 설명). 신규 매수 관점."""
    vd = verdict(R, cycles, base); cb = base["current"]
    act = cycles[-1] if cycles and cycles[-1]["active"] else None
    px = wp["close"] if wp else R[-1]["close"]
    pre = ""
    if act:
        d = (px / act["buy"] - 1) * 100
        pre = f"직전 B {fmt(act['buy'], cur)} 대비 {d:+.1f}%" + (" → 신규 추격 금지. " if d > 5 else ". ")
    if wp and wp.get("pivot"):
        pv = wp["pivot"]; need = f"{wp['need_wvol']:,.0f}"
        cond = f"이번 주 종가 > 피벗 {fmt(pv, cur)} + 주간 거래량 ≥{need}(현재 {wp['wvol']:,.0f}, {wp['n']}일)"
        wk = "" if wp["weeks_ok"] else f" · 베이스 {wp['weeks_if']}주(기준 {wp['min_weeks']}주) 미달이라 돌파해도 B 아님"
        if wp["result"].startswith("추격"):
            if act and abs(pv - act["buy"]) < 1e-9: return "추격 금지", pre.rstrip(". ") + " → 다음 베이스 대기"
            return "추격 금지", pre + f"베이스 피벗 {fmt(pv, cur)} 대비 {wp['dist']:+.1f}%"
        if wp["result"].startswith("종가 돌파"):
            return ("대기(돌파 중)" if wp["weeks_ok"] else "B 아님"), pre + "종가 돌파 중 → " + cond + wk
        if wp["result"].startswith("장중"):
            return "대기", pre + f"장중 {fmt(wp['high'], cur)} 돌파 후 종가 {fmt(wp['close'], cur)} 실패 → " + cond + wk
        return "대기", pre + cond + wk
    if vd[0] == "통과(돌파)": return "매수 가능", f"피벗 {fmt(cb['pivot'], cur)} ~ 상단 {fmt(cb['pivot'] * 1.05, cur)}, 손절 -7~8%"
    if vd[0] == "제외": return ("추격 금지" if "추격" in vd[1] else "관망"), pre + vd[1]
    if act:
        d = (px / act["buy"] - 1) * 100
        return ("추격 금지" if d > 5 else "보유 관리"), pre + "보유자는 매도 신호부터 점검"
    pv = cb.get("pivot")
    return "대기", (f"주봉 종가 > 피벗 {fmt(pv, cur)} + 주간 거래량 10주 평균 1.4배" if pv else vd[1])


def verdict(R, cycles, base):
    """차트 판정(시장·섹터·펀더멘털 제외): 통과(돌파) / 관심(조건부) / 보유 관리 / 제외"""
    cb = base["current"]; st = cb["status"]
    if cycles and cycles[-1]["active"]: return "보유 관리", f"B 이후 사이클 진행 중 → 매도 신호부터 점검"
    if st.startswith("무효"): return "제외", "베이스 무효(깊이 50% 초과 등)"
    if st.startswith("돌파(추격"): return "제외", f"추격 금지(피벗 {cb['dist_pct']:+.1f}%) → 다음 베이스 대기"
    if st.startswith("돌파 후 피벗 아래"): return "제외", "돌파 실패 징후(피벗 아래 재진입)"
    if st.startswith("신고가 진행"): return "제외", "베이스 없음(신고가 진행) → 다음 베이스 대기"
    if st == "돌파(매수 범위)":
        ev = [e for e in base["events"] if e["date"] == cb.get("breakout")]
        if ev and ev[-1]["buy"]: return "통과(돌파)", "유효 베이스 돌파 + 거래량 1.4배 + 매수 범위 내"
        return "관심(조건부)", "돌파했지만 거래량 미달 또는 베이스 기간 미달"
    bs = cb.get("base") or {}; flaws = []
    if bs and not bs.get("depth_ok") and not bs["type"].startswith("형성"): flaws.append(f"깊이 {bs['depth_pct']:.0f}% 기준 밖")
    if bs and bs.get("stage", 1) >= 3: flaws.append(f"{bs['stage']}단계")
    nm = sum(1 for k, v in (cb.get("minus") or []) if v and (bs.get("type") == "컵위드핸들" or "핸들" not in k))
    if nm >= 3: flaws.append(f"감점 {nm}개")
    tail = (" · " + ", ".join(flaws)) if flaws else ""
    if "기간 미달" in st: return "관심(조건부)", f"{st} → 베이스 완성 대기" + tail
    if st == "피벗 대기": return "관심(조건부)", f"피벗 {cb['dist_pct']:+.1f}% → 종가 돌파+거래량 1.4배 대기" + tail
    return "관심(조건부)", f"{st} → 피벗 -5% 이내까지 대기" + tail


def panel(fig, tx, R, cycles, base, cur, rs, wp=None):
    cb = base["current"]; bs = cb.get("base") or {}; pv = cb.get("pivot")
    vd = verdict(R, cycles, base)
    col = {"통과(돌파)": "#1a7f37", "관심(조건부)": "#b7791f", "제외": "#c62828", "보유 관리": "#0d47a1"}[vd[0]]
    pos = tx.get_position()
    fig.text(pos.x0, 0.94, f"차트 판정: {vd[0]}", fontsize=14, fontweight="bold", color=col)
    fig.text(pos.x0, 0.915, vd[1][:72], fontsize=8.2, color="#444")
    cwh = bs.get("type") == "컵위드핸들"
    must, minus = cb.get("must") or [], cb.get("minus") or []
    if not cwh: minus = [m for m in minus if "핸들" not in m[0]]
    rows = 9 + (len(must) if cwh else 1) + len(minus) + 4 + 6 + 5 + (5 + min(5, len(wp["days"])) if wp else 0)
    dy = min(0.0245, 0.985 / rows); y = 0.995
    fs = 8.3 if dy >= 0.0235 else 7.8
    def line(v, txt, val="", size=None):
        nonlocal y
        size = size or fs
        tx.text(0.0, y, SYM[v] if v in SYM else v, fontsize=size + 0.5, color=SYM_C.get(v, "#333"), transform=tx.transAxes, va="top", fontweight="bold")
        tx.text(0.06, y, txt, fontsize=size, transform=tx.transAxes, va="top")
        if val: tx.text(1.0, y, val, fontsize=size - 0.4, transform=tx.transAxes, va="top", ha="right", color="#555")
        y -= dy
    def head(t):
        nonlocal y
        y -= dy * 0.25
        tx.text(0.0, y, t, fontsize=9.5, fontweight="bold", transform=tx.transAxes, va="top", color="#0d47a1")
        tx.plot([0, 1], [y - dy * 0.85, y - dy * 0.85], color="#0d47a1", linewidth=0.6, transform=tx.transAxes)
        y -= dy * 1.15
    # ★ 이번 주 진행(일봉)
    if wp:
        head(f"★ 이번 주 진행 — {wp['days'][0]['date'][5:]}~{wp['days'][-1]['date'][5:]} 일봉 ({R[-1]['date'][5:]}주까지 베이스 기준)")
        if wp.get("pivot"):
            pv = wp["pivot"]
            line(wp["close"] > pv, f"종가 > 피벗 {fmt(pv, cur)}", f"{fmt(wp['close'], cur)} ({wp['dist']:+.1f}%) · 장중 고가 {fmt(wp['high'], cur)}")
            for x in wp["days"][-5:]:
                line("·", f"{x['date'][5:]} 종가 {fmt(x['close'], cur)} · 고가 {fmt(x['high'], cur)}", f"거래량 {x['vol']:,.0f} (50일 {x['volx']:.1f}배)", size=fs - 0.4)
            line(wp["wvol"] >= wp["need_wvol"], "주간 거래량 ≥ 10주 평균×1.4", f"{wp['wvol']:,.0f} / {wp['need_wvol']:,.0f} ({wp['n']}일 경과)")
            line(wp["weeks_ok"], "이번 주 포함 베이스 기간", f"{wp['weeks_if']}주 (기준 {wp['min_weeks']}주↑)")
            line(None if not wp["result"].startswith(("종가", "추격")) else True if wp["result"].startswith("종가") else False, "진행 판정", wp["result"])
        else:
            line(None, wp["result"])
    # ① 베이스
    head(f"① 베이스 — 상태: {cb['status']}")
    if bs:
        flat = bs["type"] == "평평한 베이스"
        line(not bs["type"].startswith(("무효", "형성")), "유형", bs["type"])
        line(True if bs["stage"] <= 2 else False, "베이스 단계", f"{bs['stage']}단계 (1~2 우선, 3↑ 감점)")
        line(bs["depth_ok"] if bs["depth_pct"] <= 50 else False, "깊이", f"{bs['depth_pct']:.0f}% (기준 {'≤15%' if flat else '12~33%'}, >50% 무효)")
        line(bs["min_weeks_ok"], "기간", f"{bs['weeks']}주 (기준 {'5' if flat else '7'}주↑)")
        line(None if bs["prior_up_pct"] is None else bs["prior_up_pct"] >= 30, "베이스 전 상승", "확인 불가" if bs["prior_up_pct"] is None else f"{bs['prior_up_pct']:+.0f}% (기준 +30%↑)")
        line(bs["dryup"], "우측 거래량 마름", f"최근 3주 {bs['vol_last3_ratio']}배 (기준 <0.7배)")
        line(bs["u_shape"], "U자 바닥", "저점 +5% 안 2주↑")
        line("·", "피벗", f"{fmt(pv, cur)} ({cb.get('pivot_src', '-')}) · 현재 {cb['dist_pct']:+.1f}%")
    else:
        line(None, "베이스 없음", cb["status"])
    # ② 컵위드핸들 체크리스트
    if bs and cwh:
        head(f"② 컵위드핸들 필수 10 — ○ {sum(1 for _, v in must if v)}/10")
        for k, v in must: line(v, k)
    elif bs:
        head("② 컵위드핸들 필수 10")
        line(None, f"해당 없음(유형: {bs['type']})")
    if bs:
        n_m = sum(1 for _, v in minus if v)
        head(f"③ 감점 — {n_m}개 (3개↑ 최대 관심)")
        for k, v in minus: line(False if v else ("·" if v is not None else None), k, "" if v is not None else "확인 불가", size=fs - 0.3)
    # ④ RS
    head("④ 상대강도(RS)")
    if rs and rs.get("ok"):
        p = rs.get("percentile")
        line(None if p is None else (True if p >= 80 else "mid" if p >= 70 else False), "RS 백분위", "확인 불가" if p is None else f"{p} (기준 80↑)")
        line(rs["rel"] >= 0, "가중 RS 지수 대비", f"{rs['rel']:+.1f}%p")
        line(rs["rs_new_high_4w"], "RS선 신고가(최근 4주)", f"52주 최고 대비 {rs['rs_line_pct_of_high']:+.1f}%")
    else:
        line(None, "RS 확인 불가", (rs or {}).get("why", "지수 주봉(--index) 없음"))
    # ⑤ 가격 계획
    act = cycles[-1] if cycles and cycles[-1]["active"] else None
    ref = act["buy"] if act else pv
    head("⑤ 가격 계획" + (" (보유 중: 매수가 기준)" if act else "" if ref and R[-1]["close"] <= ref * 1.05 else " (매수 범위 밖 → 참고값)"))
    if ref:
        for a, b in ((("매수가" if act else "피벗") + " / 현재 거리", f"{fmt(ref, cur)} / {(R[-1]['close']/ref-1)*100:+.1f}%"),
                     ("매수 범위 상단(+5%)", fmt(ref * 1.05, cur)),
                     ("돌파 거래량", "10주 평균 1.4배↑(일봉 50일 +40%)"),
                     ("손절 -7% / -8%", f"{fmt(ref*0.93, cur)} / {fmt(ref*0.92, cur)}"),
                     ("1차 익절 +20~25%", f"{fmt(ref*1.2, cur)}~{fmt(ref*1.25, cur)}"),
                     ("8주 보유 규칙", "돌파 후 3주 내 +20%면 8주 보유")):
            line("·", a, b)
    else:
        line(None, "피벗 없음", cb["status"])
    fails = base.get("intraweek_fails", 0)
    line("·", "장중만 피벗 돌파·종가 실패", f"{fails}회(B에서 제외 → 복기 낙관적)", size=fs - 0.3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv"); ap.add_argument("--name", required=True); ap.add_argument("--ticker", required=True)
    ap.add_argument("--cur", default="$", help="'$' 또는 '원'"); ap.add_argument("--out", required=True)
    ap.add_argument("--show", type=int, default=66, help="표시할 주 수")
    ap.add_argument("--index", help="같은 기간 지수 주봉 CSV(RS선 판정용, 선택)")
    ap.add_argument("--universe", help="build_rs_universe.py로 만든 RS 유니버스 CSV(RS 백분위, 선택)")
    ap.add_argument("--daily", help="일봉 CSV(선택): 주봉 마지막 완결 주 다음의 진행 중인 주를 일봉으로 판정")
    a = ap.parse_args()
    setup_font()
    R = load(a.csv)
    if len(R) < 40: sys.exit("주봉이 40주 미만입니다. 약 2년(104주)을 넣으세요.")
    ic = {r["date"]: r["close"] for r in load(a.index)} if a.index else None
    ma10, ma40, cyc, base, skipped = analyze(R, idx_close=ic)
    rs = None
    if a.index:
        uni = oneil_rs.load_universe(a.universe) if a.universe else None
        rs = oneil_rs.compute(R, load(a.index), uni)
    wp = week_progress(R, base, cyc, load_daily(a.daily)) if a.daily else None
    ac = action(R, cyc, base, wp, a.cur)
    lines = draw(R, ma10, cyc, a.name, a.ticker, a.cur, a.out, show=a.show, base=base, skipped=skipped, idx_close=ic, rs=rs, wp=wp, ac=ac)
    lines.append("차트 판정: " + " — ".join(verdict(R, cyc, base)))
    lines.append("행동(신규 매수 관점): " + " — ".join(ac))
    if wp:
        if wp.get("pivot"):
            lines.append(f"이번 주 진행({wp['days'][0]['date']}~{wp['days'][-1]['date']}, {wp['n']}일): 종가 {wp['close']:,.0f} vs 피벗 {wp['pivot']:,.0f} ({wp['dist']:+.1f}%), 장중 고가 {wp['high']:,.0f}, "
                         f"주간 거래량 {wp['wvol']:,.0f} / 필요 {wp['need_wvol']:,.0f}, 이번 주 포함 베이스 {wp['weeks_if']}주(기준 {wp['min_weeks']}주) → {wp['result']}")
            for x in wp["days"]:
                lines.append(f"  {x['date']} 종가 {x['close']:,.0f} 고가 {x['high']:,.0f} 거래량 {x['vol']:,.0f} (50일 평균 {x['volx']:.1f}배)")
        else:
            lines.append("이번 주 진행: " + wp["result"])
    if rs:
        lines.append(oneil_rs.summary(rs))
    else:
        lines.append("RS: --index(지수 주봉)가 없어 RS선·가중 RS 확인 불가")
    print("\n".join(lines) if lines else "표시 구간에 B 신호 없음")
    print("png:", os.path.abspath(a.out))

if __name__ == "__main__":
    main()
