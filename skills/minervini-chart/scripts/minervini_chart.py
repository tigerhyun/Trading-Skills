#!/usr/bin/env python3
"""미너비니 차트: 일봉 CSV → 트렌드 템플릿·단계·VCP 체크리스트 + 수축(T)·피벗·매매 타점 PNG.

사용: python3 minervini_chart.py daily.csv --name "종목명" --ticker T --cur '$' --out T_Minervini_YYYY-MM-DD.png
       [--index index_daily.csv] [--universe rs_universe.csv] [--show 250] [--weekly]
판정 규칙은 minervini_engine.py의 CFG(기준값)와 SKILL.md 표에 있다. 이 파일은 그리기만 한다.
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import minervini_engine as me
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm

UP, DN = "#d62728", "#1f5fbf"
MA_C = {0: "#1f9d55", 1: "#8e44ad", 2: "#7f4f24"}
SYM = {"ok": "○", "mid": "△", "ng": "×", "na": "–"}  # ✕는 나눔고딕에 없어 ×를 쓴다
SYM_C = {"ok": "#1a7f37", "mid": "#b7791f", "ng": "#c62828", "na": "#777"}


def setup_font():
    for f in fm.findSystemFonts():
        if "NotoSansCJK" in f or "NotoSansKR" in f or "Nanum" in f:
            fm.fontManager.addfont(f)
    for name in ("Noto Sans CJK KR", "NanumGothic", "Noto Sans KR", "Malgun Gothic", "Apple SD Gothic Neo"):
        if any(name == x.name for x in fm.fontManager.ttflist):
            plt.rcParams["font.family"] = name; break
    plt.rcParams["axes.unicode_minus"] = False
    if "text.parse_math" in plt.rcParams: plt.rcParams["text.parse_math"] = False


def fmt(v, cur):
    return f"${v:,.2f}" if cur == "$" else f"{v:,.0f}{cur}"


def contr_stats(R, C, t_end, vol_days=50):
    """수축별 표시용 수치(판정에는 쓰지 않음): 하락 일수, 다음 수축 시작(또는 오늘)까지 일수, 거래량 배수.
    거래량 배수 = 수축 구간(고점~저점, 마지막 수축은 고점~오늘) 평균 거래량 / 그 수축 직전 50일 평균
    — 마지막 수축 값은 엔진의 '마지막 수축 거래량 마름'과 같은 정의다."""
    out = []
    for q, c in enumerate(C):
        end = c["lo_i"] if q < len(C) - 1 else t_end
        seg = R[c["hi_i"]: end + 1]
        ref = R[max(0, c["hi_i"] - vol_days): c["hi_i"]]
        va = sum(r["volume"] for r in ref) / len(ref) if ref else None
        vs = sum(r["volume"] for r in seg) / len(seg) if seg else None
        nxt = C[q + 1]["hi_i"] if q < len(C) - 1 else t_end
        out.append({"down": c["lo_i"] - c["hi_i"], "span": nxt - c["hi_i"], "volx": (vs / va) if va and vs else None,
                    "vol": vs, "v_end": end})
    return out


def draw(R, res, name, ticker, cur, out, show=250, I=None):
    n0 = max(0, len(R) - show)
    for cy in res.get("cycles", []):  # 표시 구간에 끝나는 사이클은 베이스 시작부터 보이게
        e = max(cy.get(k, 0) for k in ("stop", "sc", "s2", "b")) if not cy["active"] else len(R) - 1
        if e >= n0 and cy["left_i"] < n0: n0 = max(0, cy["left_i"] - 5)
    li = res["vcp"].get("left_i")
    if li is not None and res["vcp"].get("contr") and li < n0 + 5: n0 = max(0, li - 10)  # 현재 VCP 베이스 전체가 보이게
    V = R[n0:]; n = len(V); X = lambda i: i - n0
    RP = 28  # 오른쪽 계획선 여백(일)
    fig = plt.figure(figsize=(17, 9.6))
    hr = [4, 0.8, 1.1] if I else [4, 1.1]
    gs = fig.add_gridspec(len(hr), 2, width_ratios=[2.55, 1], height_ratios=hr, hspace=0.05, wspace=0.03,
                          left=0.045, right=0.99, top=0.9, bottom=0.05)
    ax = fig.add_subplot(gs[0, 0]); axr = fig.add_subplot(gs[1, 0], sharex=ax) if I else None
    av = fig.add_subplot(gs[-1, 0], sharex=ax); tx = fig.add_subplot(gs[:, 1]); tx.axis("off")

    # 캔들
    w = 0.6
    for j, r in enumerate(V):
        c = UP if r["close"] >= r["open"] else DN
        ax.vlines(j, r["low"], r["high"], color=c, linewidth=0.6)
        lo, hi = sorted((r["open"], r["close"]))
        ax.add_patch(plt.Rectangle((j - w / 2, lo), w, max(hi - lo, (r["high"] - r["low"]) * 0.03 + 1e-9), color=c, linewidth=0))
        av.bar(j, r["volume"], width=0.7, color=c, alpha=0.55, linewidth=0)
    per = list(res["M"].keys())
    for k, p in enumerate(per):
        ys = [(j, res["M"][p][n0 + j]) for j in range(n) if res["M"][p][n0 + j] is not None]
        if ys: ax.plot([a for a, _ in ys], [b for _, b in ys], color=MA_C[k], linewidth=1.1, label=f"{p}{'주' if res['weekly'] else '일'}선")
    va = me.sma([r["volume"] for r in R], 10 if res["weekly"] else 50)
    av.plot(range(n), [va[n0 + j] for j in range(n)], color="#444", linewidth=0.8)
    av.set_ylabel("거래량", fontsize=8); av.tick_params(labelsize=7)
    av.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v/1e6:.1f}M" if v >= 1e6 else f"{v/1e3:.0f}K"))

    ymin = min(r["low"] for r in V); ymax = max(r["high"] for r in V)
    plan = res.get("plan")
    td = res.get("today")
    show_plan = bool(plan) and (res["vcp"].get("status") in ("피벗 대기", "돌파(매수 범위)")
                                or (td is not None and -5 <= plan["dist"] <= 5))  # 피벗 -5%~+5%일 때만 계획선
    if not show_plan: plan = None
    if plan: ymax = max(ymax, plan["t1"])
    if plan: ymin = min(ymin, plan["stop"])
    pad = (ymax - ymin) * 0.06
    lo_pad = 1.0
    if res["vcp"].get("left_i", -1) >= n0:
        ymax = max(ymax, res["vcp"]["left_hi"] * 1.06)
        if any(c["lo"] <= ymin + pad * 3.5 for c in res["vcp"].get("contr", [])): lo_pad = 3.6  # 수축 라벨(3줄) 공간
    ax.set_ylim(ymin - pad * lo_pad, ymax + pad * 1.6)

    SHADE = ("#fff3e0", "#e3f2fd")
    def vcp_marks(C, color, alpha=1.0, tag="", detail=False, t_end=None):
        placed = []
        st = contr_stats(R, C, len(R) - 1 if t_end is None else t_end)
        for q, (c, k) in enumerate(zip(C, st), 1):
            if c["hi_i"] < n0: continue
            a, b = X(c["hi_i"]), X(c["lo_i"])
            ax.plot([a, b], [c["hi"], c["lo"]], color=color, linewidth=1.3, alpha=alpha)
            lab = f"{tag}T{q} -{c['depth']:.0f}%"
            if detail:  # 수축 구간 음영(가격·거래량) + 폭·기간·거래량 배수
                e = X(min(k["v_end"], len(R) - 1)) if q == len(C) else X(C[q]["hi_i"])
                for axx in (ax, av):
                    axx.axvspan(a - 0.5, e - 0.5 if q < len(C) else e + 0.5, color=SHADE[q % 2], alpha=0.55, zorder=0, linewidth=0)
                lab = f"T{q} -{c['depth']:.1f}%\n{k['down']}일 하락 · {k['span']}일"
                if k["volx"] is not None:
                    lab += f"\n거래량 {k['volx']:.2f}×"
                    av.hlines(k["vol"], a, X(min(k["v_end"], len(R) - 1)), color=color, linewidth=1.6)
                    av.text(a, k["vol"], f" {k['volx']:.2f}×", fontsize=7, color=color, va="bottom", fontweight="bold")
            xm, yl = (a + b) / 2, c["lo"] - pad * 0.35
            for px, py in placed:  # 라벨이 x로 가까우면 아래로 쌓는다(짧은 베이스의 겹침 방지)
                if abs(xm - px) < max(8, n / 16) and yl > py - pad * 1.4: yl = py - pad * 1.4
            placed.append((xm, yl))
            ax.text(xm, yl, lab, fontsize=7.3 if detail else 7.5, color=color, ha="center", va="top", alpha=alpha,
                    bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8), linespacing=1.15)
        return st

    # 과거 사이클
    for cy in res.get("cycles", []):
        if cy["b"] < n0: continue
        if not (td and cy["left_i"] == res["vcp"].get("left_i")): vcp_marks(cy["contr"], "#888", 0.8)
        b = X(cy["b"]); ax.annotate(f"B {fmt(cy['buy'], cur)}" + (" ※추격" if cy["chase"] else ""), (b, R[cy["b"]]["low"]),
                                    xytext=(b, R[cy["b"]]["low"] - pad * 1.2), ha="center", fontsize=8, color="#6a1b9a", fontweight="bold",
                                    arrowprops=dict(arrowstyle="-|>", color="#6a1b9a", lw=1))
        e = max(cy.get(k, -1) for k in ("stop", "sc", "s2")); e = len(R) - 1 if e < 0 else e
        ax.hlines(cy["buy"], b, X(e), color="#6a1b9a", linewidth=0.8, linestyles=":")
        ax.hlines(cy["stop0"], b, X(e), color="#c62828", linewidth=0.7, linestyles=":")
        for k, lab, col in (("be", "본전↑", "#555"), ("s1", "S1(3R)", "#1a7f37"), ("sc", "SC", "#e65100"), ("s2", "S2", "#c62828"), ("stop", "손절", "#c62828")):
            if k in cy and cy[k] >= n0:
                i = cy[k]; y = R[i]["high"] if k != "stop" else R[i]["low"]
                dy = pad * 1.1 if k != "stop" else -pad * 1.1
                ax.annotate(lab, (X(i), y), xytext=(X(i), y + dy), ha="center", fontsize=8, color=col, fontweight="bold",
                            arrowprops=dict(arrowstyle="-|>", color=col, lw=0.9))

    # 현재 베이스
    v = res["vcp"]
    if v.get("contr") and (td or not (res.get("cycles") and res["cycles"][-1]["active"] and res["cycles"][-1]["b"] > v["left_i"])):
        vcp_marks(v["contr"], "#ef6c00", detail=True, t_end=v.get("t") if td else None)
        li = v["left_i"]
        if li >= n0:  # 베이스 전체 기간 괄호
            yb = v["left_hi"] * 1.025
            xb = X(v["t"]) if td else n - 1  # 오늘 판정 시 베이스는 전날까지
            ax.annotate("", xy=(X(li), yb), xytext=(xb, yb), arrowprops=dict(arrowstyle="|-|,widthA=0.4,widthB=0.4", color="#ef6c00", lw=1))
            dd = " → ".join(f"{x['depth']:.1f}" for x in v["contr"])
            ax.text((X(li) + xb) / 2, yb, f"VCP 베이스 {(xb - X(li)) / 5:.0f}주({xb - X(li)}일) · 수축 {len(v['contr'])}회 {dd}%",
                    fontsize=8, color="#ef6c00", ha="center", va="bottom", fontweight="bold")
        L = v["contr"][-1]
        if not plan and L["lo_i"] >= n0:  # 손절 기준선(마지막 수축 저점)
            ax.hlines(L["lo"], X(L["lo_i"]), n - 1, color="#c62828", linewidth=0.8, linestyles=":")
            ax.text(n + 0.5, L["lo"], f"마지막 수축 저점(손절 기준) {fmt(L['lo'], cur)}", fontsize=7.3, color="#c62828", va="center")
    if res.get("plan") and not plan and v.get("pivot_i", -1) >= n0:  # 계획선 대신 미완성 피벗만 옅게
        pv = res["plan"]["pivot"]
        ax.hlines(pv, X(v["pivot_i"]), n - 1, color="#6a1b9a", linewidth=0.8, linestyles="--", alpha=0.6)
        ax.text(n + 0.5, pv, f"피벗(미완성) {fmt(pv, cur)} · 현재 {res['plan']['dist']:+.1f}%", fontsize=7.5, color="#6a1b9a", va="center")
    if plan:
        x0 = X(v["pivot_i"]) if v.get("pivot_i", 0) >= n0 else 0
        xe = n - 1 + RP
        lines = [(plan["pivot"], f"피벗 {fmt(plan['pivot'], cur)}", "#6a1b9a", "-", 1.4),
                 (plan["buy_top"], f"매수 상단 +5% {fmt(plan['buy_top'], cur)}", "#6a1b9a", "--", 0.9),
                 (plan["stop"], f"손절 {fmt(plan['stop'], cur)} ({plan['stop_pct']:+.1f}%)", "#c62828", "--", 1.0),
                 (plan["be_at"], f"본전 이동 +2R {fmt(plan['be_at'], cur)}", "#555", ":", 0.9),
                 (plan["t1"], f"1차 익절 +3R {fmt(plan['t1'], cur)} ({plan['t1_pct']:+.0f}%)", "#1a7f37", "--", 0.9)]
        ax.axhspan(plan["pivot"], plan["buy_top"], xmin=0, xmax=1, color="#e1bee7", alpha=0.25)
        ax.hlines(plan["pivot"], x0, n - 1, color="#6a1b9a", linewidth=1.2)
        ys_used = []
        for y, lab, col, ls, lw in lines:
            ax.hlines(y, n - 1, xe, color=col, linewidth=lw, linestyles=ls)
            yy = y
            for u in ys_used:
                if abs(yy - u) < pad * 0.55: yy = u + pad * 0.6 * (1 if yy >= u else -1)
            ys_used.append(yy)
            ax.text(xe + 0.5, yy, lab, fontsize=7.5, color=col, va="center")
    ax.set_xlim(-1, n - 1 + RP + max(40, n // 5))

    # 오늘(돌파 시도일) 표시
    if td:
        for i_, lab_ in ((td["i"], "첫 돌파" if td["first_date"] != td["date"] else "오늘"),) + (((len(R) - 1, "오늘"),) if td["first_date"] != td["date"] else ()):
            if i_ < n0: continue
            ok_ = td.get("b") if lab_ != "오늘" or td["first_date"] == td["date"] else None
            col_ = "#1a7f37" if ok_ else "#c62828"
            far_ = lab_ == "오늘" and td["first_date"] != td["date"]
            ax.annotate(lab_ + (" B" if ok_ else ""), (X(i_), R[i_]["high"]),
                        xytext=(X(i_) + (4 if far_ else -6), R[i_]["high"] + pad * (2.6 if far_ else 1.3)),
                        ha="left" if far_ else "right", fontsize=8, color=col_, fontweight="bold", arrowprops=dict(arrowstyle="-|>", color=col_, lw=1))
        av.text(X(td["i"]), R[td["i"]]["volume"], f" {td['volx'] if td['first_date'] == td['date'] else R[td['i']]['volume'] / (td['need_vol'] / 1.4):.1f}×",
                fontsize=7.5, color="#c62828", va="bottom", fontweight="bold")

    # RS선
    if axr is not None:
        ic = {r["date"]: r["close"] for r in I}  # RS선 = 종목/지수
        pts = [(j, V[j]["close"] / ic[V[j]["date"]]) for j in range(n) if V[j]["date"] in ic]
        if pts:
            axr.plot([a for a, _ in pts], [b for _, b in pts], color="#455a64", linewidth=1)
            ys = [b for _, b in pts]; k = max(range(len(ys)), key=lambda z: ys[z])
            axr.plot(pts[k][0], ys[k], "o", color="#1a7f37", ms=4)
        axr.set_yticks([]); axr.set_ylabel("RS선", fontsize=8)
        plt.setp(axr.get_xticklabels(), visible=False)

    # x 눈금: 월 시작
    ticks, labs, last = [], [], None
    for j, r in enumerate(V):
        m = r["date"][:7]
        if m != last and (j > 0 or r["date"][8:10] <= "05"): ticks.append(j); labs.append(r["date"][2:7].replace("-", "."))
        last = m
    av.set_xticks(ticks[::max(1, len(ticks) // 12)]); av.set_xticklabels(labs[::max(1, len(ticks) // 12)], fontsize=7)
    plt.setp(ax.get_xticklabels(), visible=False)
    ax.tick_params(labelsize=7.5); ax.grid(alpha=0.15); av.grid(alpha=0.12)
    ax.legend(loc="upper left", fontsize=7.5, frameon=False)
    if ymax / max(ymin, 1e-9) > 3.5:
        ax.set_yscale("log")  # 수식 해석을 꺼 두었으므로 로그축 눈금을 숫자로 직접 쓴다
        from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter
        ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1, 2, 3, 5, 7)))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}" if v >= 100 else f"{v:,.2f}"))
        ax.yaxis.set_minor_formatter(NullFormatter())

    # 제목
    vd = res["verdict"]
    col = {"통과(돌파)": "#1a7f37", "관심(조건부)": "#b7791f", "제외": "#c62828"}.get(vd[0], "#333")
    fig.text(0.045, 0.955, f"{name} ({ticker}) · 미너비니 차트", fontsize=16, fontweight="bold")
    fig.text(0.045, 0.925, f"기준일 {res['date']} 종가 {fmt(res['close'], cur)} · {res['stage'][0]}단계" +
             (f" · 2단계 베이스 {res['base_no']}번째(근사)" if res.get("base_no") else "") + (" · 주봉 모드" if res["weekly"] else ""),
             fontsize=10, color="#444")
    fig.text(0.715, 0.94, f"차트 판정: {vd[0]}", fontsize=14, fontweight="bold", color=col, ha="left")
    fig.text(0.715, 0.915, vd[1].replace("✕", "×")[:62], fontsize=8.5, color="#444", ha="left")
    ac = res.get("action")
    if ac:
        acol = {"매수 가능": "#1a7f37", "대기": "#1565c0", "B 아님": "#c62828", "추격 금지": "#c62828", "제외": "#c62828", "경고": "#c62828"}.get(ac[0], "#b7791f")
        fig.text(0.38, 0.955, f"행동: {ac[0]}", fontsize=13, fontweight="bold", color=acol, ha="left")
        fig.text(0.38, 0.928, ac[1].replace("✕", "×")[:70], fontsize=8.8, color=acol, ha="left")

    # 오른쪽 체크리스트
    nC = len(v.get("contr", [])) if v.get("must") else 0
    rows = 8 + 2 + max(1, len(v.get("must", []))) + (nC + 1 if nC else 0) + len(v.get("minus", [])) + 7 + 6 + 6 + (6 if td else 0)
    y = 0.985; dy = min(0.0245, 0.975 / rows)
    def line(sym, txt, val="", s_col="#333", bold=False, size=8.3):
        nonlocal y
        if dy < 0.021: size -= 0.5
        tx.text(0.0, y, sym, fontsize=size + 0.5, color=s_col, transform=tx.transAxes, va="top", fontweight="bold")
        tx.text(0.06, y, txt, fontsize=size, transform=tx.transAxes, va="top", fontweight="bold" if bold else "normal")
        if val: tx.text(1.0, y, val, fontsize=size - 0.4, transform=tx.transAxes, va="top", ha="right", color="#555")
        y -= dy
    def head(t):
        nonlocal y
        y -= dy * 0.25
        tx.text(0.0, y, t, fontsize=9.5 if dy > 0.02 else 8.8, fontweight="bold", transform=tx.transAxes, va="top", color="#0d47a1")
        tx.plot([0, 1], [y - dy * 0.86, y - dy * 0.86], color="#0d47a1", linewidth=0.6, transform=tx.transAxes)
        y -= dy * 1.15
    tt = res["tt"]
    if td:
        same = td["first_date"] == td["date"]
        head(f"★ 오늘 판정 — 기준 베이스 {v.get('base_asof', '')} 종가까지")
        line("○" if td["close"] > td["pivot"] else "×", f"종가 > 피벗 {fmt(td['pivot'], cur)}", f"{fmt(td['close'], cur)} ({td['dist']:+.1f}%)",
             SYM_C["ok" if td["close"] > td["pivot"] else "ng"])
        if same:
            vok = td["volx"] >= 1.4
            line("○" if vok else "×", "돌파 거래량 50일 평균×1.4", f"{td['volx']:.1f}배 ({td['vol']:,.0f}주)", SYM_C["ok" if vok else "ng"])
        else:
            line("·", f"첫 돌파 {td['first_date']}", td["first_result"].replace("✕", "×")[:34])
        mf = td["must_fail"]
        line("○" if not mf else "×", "VCP 필수(전날까지 베이스)", "충족" if not mf else ("× " + ", ".join(mf))[:34], SYM_C["ok" if not mf else "ng"])
        line("○" if td["tt_ok"] else "×", "트렌드 템플릿 1~7", "충족" if td["tt_ok"] else "✕", SYM_C["ok" if td["tt_ok"] else "ng"])
        line("○" if td.get("b") else "×", "결과", ("B(매수)" if td.get("b") else "B 아님")[:34], SYM_C["ok" if td.get("b") else "ng"], bold=True)
    head(f"① 트렌드 템플릿 (필수 8) — ○ {sum(1 for x in tt if x[4]=='ok')}/8")
    for x in tt:
        line(SYM[x[4]], f"{x[0]}. {x[1]}", x[3][:26], SYM_C[x[4]])
    st = res["stage"]
    head("② 단계")
    line("○" if st[0] == 2 else "×", f"{st[0]}단계", (st[1] or "")[:34], SYM_C["ok" if st[0] == 2 else "ng"])
    if res.get("base_no"):
        line("○" if res["base_no"] <= 2 else "△", f"2단계 베이스 {res['base_no']}번째(근사)", "1~2 우선, 3↑ 감점", SYM_C["ok" if res["base_no"] <= 2 else "mid"])
    head(f"③ VCP 필수 — " + (f"{v.get('base_asof')} 종가까지 베이스" if td else f"상태: {v.get('status', '')}"))
    if not v.get("must"):
        line("–", v.get("status", "확인 불가"), "", SYM_C["na"])
    for x in v.get("must", []):
        line("○" if x[3] else "×", x[0], f"{x[2]} (기준 {x[1]})"[:34], SYM_C["ok" if x[3] else "ng"])
    if nC:
        head("③-1 수축 상세 (폭 · 하락일/구간일 · 거래량 배수)")
        for q, (c, k) in enumerate(zip(v["contr"], contr_stats(R, v["contr"], v.get("t") if td else len(R) - 1)), 1):
            line(f"T{q}", f"{fmt(c['hi'], cur)} → {fmt(c['lo'], cur)}",
                 f"-{c['depth']:.1f}% · {k['down']}/{k['span']}일 · " + (f"{k['volx']:.2f}×" if k["volx"] is not None else "–"), "#ef6c00", size=7.8)
        line("·", "베이스 전체", f"{v.get('weeks', 0):.0f}주 · 좌측 고점 {fmt(v['left_hi'], cur)} ({R[v['left_i']]['date']})", size=7.8)
    if v.get("must"):
        head(f"④ 감점 — {v.get('minus_n', 0)}개 (3개↑ 최대 관심)")
        for x in v.get("minus", []):
            line("×" if x[1] else "·", x[0], (x[2] if len(x) > 2 else ""), SYM_C["ng" if x[1] else "na"], size=7.9)
    head("⑤ 가격 계획" + ("" if plan else " (피벗 -5%~+5% 밖 → 참고값)"))
    plan = res.get("plan")
    if plan:
        for a, b in (("피벗 / 현재 거리", f"{fmt(plan['pivot'], cur)} / {plan['dist']:+.1f}%"),
                     ("매수 범위 상단(+5%)", fmt(plan["buy_top"], cur)),
                     ("손절(마지막 수축 저점, -10% 상한)", f"{fmt(plan['stop'], cur)} ({plan['stop_pct']:+.1f}%)"),
                     ("본전 이동(+2R)", fmt(plan["be_at"], cur)),
                     ("1차 익절(+3R)", f"{fmt(plan['t1'], cur)} ({plan['t1_pct']:+.1f}%)"),
                     ("돌파 거래량(50일 평균×1.4)", f"{plan['bo_vol']:,.0f}")):
            line("·", a, b)
    else:
        line("–", "피벗 없음", v.get("status", ""), SYM_C["na"])
    rs = res.get("rs")
    if rs and rs.get("ok"):
        line("·", "RS 점수(가중 수익률)", f"{rs['score']:+.0f}%" + (f" · 지수 대비 {rs['rel']:+.0f}%p" if rs.get("rel") is not None else ""))
    fig.savefig(out, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv"); ap.add_argument("--name", required=True); ap.add_argument("--ticker", required=True)
    ap.add_argument("--cur", default="$"); ap.add_argument("--out", required=True)
    ap.add_argument("--index"); ap.add_argument("--universe"); ap.add_argument("--show", type=int, default=250)
    ap.add_argument("--weekly", action="store_true")
    a = ap.parse_args()
    setup_font()
    R = me.load(a.csv); me._DATES[:] = [r["date"] for r in R]
    if len(R) < (60 if a.weekly else 260):
        print(f"경고: {'주봉' if a.weekly else '일봉'} {len(R)}개 — 200일선·52주 판정에 부족(일봉 260개 이상 권장). 계산 불가 항목은 '–'로 표시.")
    I = me.load(a.index) if a.index else None
    U = me.minervini_rs.load_universe(a.universe) if a.universe else None
    res = me.analyze(R, I, U, a.ticker, weekly=a.weekly)
    print(me.summary(res))
    draw(R, res, a.name, a.ticker, a.cur, a.out, a.show, I)
    print("png:", os.path.abspath(a.out))


if __name__ == "__main__":
    main()
