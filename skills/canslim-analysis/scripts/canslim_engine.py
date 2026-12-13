"""CANSLIM auto-judging engine — every check is decided from numbers.

Input data.json (see assets/example_*.json):
  quarters  : [{q:"1Q23", revenue, net_income}, ...]   (16+ quarters, oldest -> newest)
  metrics   : raw numbers for every check (see METRIC KEYS in SKILL.md)
  manual    : ONLY for unavailable data: {sub_id: {"verdict": "na", "status": "<어디서 찾았는데 없었는지>"}}
              Any other manual verdict is rejected — judgments must come from metrics.
  market_csv: {"S&P500": "spy.csv", "나스닥100": "qqq.csv"}  (first key = 기준 지수 for L3, 60거래일 이상)
  ticker + rs_universe_csv: 섹터 판정(업종 RS 순위·업종 내 신고가 수) 자동. 외부 수치는 metrics.sector{group,rank,of,new_highs,source,date}.
  index_weekly_csv: 같은 기간 지수 주봉(선택). 있으면 L1(가중 RS)·L3(RS선 신고가)을 계산. rs_universe_csv(ticker,score)가 있으면 RS 백분위.
  weekly_csv: 주봉 2년치. 있으면 N3 피벗을 oneil_base(oneil-chart와 같은 모듈)로 정한다.

Every sub-check must end up with a verdict (auto, or na with a reason); otherwise build fails.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_days
import oneil_base
import oneil_rs
import inst_flow
import oneil_sector

# id, letter, check name, criterion text, core?
SPEC = [
    ("C1", "C", "분기 EPS 증가율(일회성 제외)", "≥25% ○ / 18~25% △", True),
    ("C2", "C", "EPS 증가율 가속", "증가율 상승 ○ / 마이너스 ✕", False),
    ("C3", "C", "매출 증가율", "≥25% 또는 3분기 가속", False),
    ("C4", "C", "실적 서프라이즈", "EPS·매출 컨센서스 상회", False),
    ("A1", "A", "3년 연속 EPS 증가율", "매년 ≥25%", True),
    ("A2", "A", "ROE", "≥17% ○ / 10~17% △", False),
    ("A3", "A", "이익 안정성", "최근 3년 감익·적자 없음", False),
    ("A4", "A", "이익의 질(현금)", "FCF ≥ 순이익", False),
    ("N1", "N", "신제품·신사업", "신동력 지표 ≥25% ○ / 10~25% △", False),
    ("N2", "N", "52주 고점 근접", "고점 대비 -15% 이내", True),
    ("N3", "N", "바닥 패턴 후 피벗 돌파", "피벗 대비 0~+5% ○", False),
    ("N4", "N", "장기 추세", "200일선 위", False),
    ("S1", "S", "돌파일 거래량", "평균의 1.4배 이상", True),
    ("S2", "S", "자사주 매입·주식 수", "주식 수 -0.5% 이하 ○", False),
    ("S3", "S", "희석 요인", "1년 희석 2% 미만 ○ / 10%↑ ✕", False),
    ("S4", "S", "유통주식 규모", "시총 $2B 미만 ○ / $20B↑ ✕", False),
    ("L1", "L", "상대강도(RS)", "RS 백분위 ≥80 ○ / 70~79 △ (없으면 지수 대비 가중 RS +20%p↑)", True),
    ("L2", "L", "업종 내 순위", "업종 3위 이내", False),
    ("L3", "L", "RS선 신고가", "최근 4주 RS선 신고가 ○ / 고점 -5% 이내 △", False),
    ("I1", "I", "보유 기관 수 증가", "기관+외국인 20일 순매수 / 13F 매수>매도", True),
    ("I2", "I", "우량 기관 동향", "연기금(한국)·우량 펀드 순매수", False),
    ("I3", "I", "과다 보유 여부", "기관 보유 60% 미만 ○", False),
    ("M1", "M", "지수 추세", "고점 -5% 이내", True),
    ("M2", "M", "상승 확인일(FTD)", "반등 4일차+ ≥1.25%·거래량↑", False),
    ("M3", "M", "분산일 누적", "최근 25거래일 4회 미만", False),
]
NAMES = {"C": "분기 실적", "A": "연간 실적", "N": "신고가·신동력", "S": "수급",
         "L": "주도주", "I": "기관", "M": "시장"}
WEIGHTS = {"C": 20, "A": 15, "N": 15, "S": 10, "L": 15, "I": 10, "M": 15}  # 합계 100
PTS = {"ok": 2, "mid": 1, "ng": 0}

def pct(a, b): return (a / b - 1) * 100
def num(x): return isinstance(x, (int, float)) and not isinstance(x, bool)

def _yoy(quarters, key):
    out = []
    for i in range(4, len(quarters)):
        p = quarters[i-4][key]
        out.append(pct(quarters[i][key], p) if p and p > 0 else None)
    return out

def _annual(q):
    years = {}
    for x in q: years.setdefault(2000 + int(x["q"][-2:]), []).append(x["net_income"])
    return [(y, sum(v)) for y, v in sorted(years.items()) if len(v) == 4]

def _ratio_rule(buy, sell):
    if buy >= sell * 1.1 and buy > 0: return "ok"
    if buy >= sell * 0.9: return "mid"
    return "ng"

def auto_checks(d, base_dir):
    m = d.get("metrics", {}); q = d["quarters"]; res = {}
    def put(i, v, st): res[i] = {"verdict": v, "status": st}

    # ---------- C ----------
    e = m.get("eps_growth_adj")
    note = f" ({m['eps_note']})" if m.get("eps_note") else ""
    if num(e):
        put("C1", "ok" if e >= 25 else "mid" if e >= 18 else "ng", f"조정 EPS {e:+.0f}%{note}")
    elif num(m.get("eps_now")) and num(m.get("eps_prev")):
        en, ep = m["eps_now"], m["eps_prev"]
        ef = lambda x: f"{x:,.0f}" if abs(x) >= 100 else f"{x:,.2f}"
        oo = m.get("one_off_pct", 0) or 0
        if en <= 0: put("C1", "ng", f"EPS {ef(en)} 적자{note}")
        elif ep <= 0:
            put("C1", "ok" if oo < 50 else "ng", f"EPS {ef(ep)} → {ef(en)} 흑자전환, 일회성 비중 {oo:.0f}%{note}")
        else:
            g = pct(en, ep); put("C1", "ok" if g >= 25 else "mid" if g >= 18 else "ng", f"EPS {ef(ep)} → {ef(en)} ({g:+.0f}%){note}")
    h = m.get("eps_growth_hist")
    if not (isinstance(h, list) and len(h) >= 2):
        ng = []
        for x in reversed(_yoy(q, "net_income")):  # 최근부터 연속으로 계산 가능한 증가율만(최대 3개)
            if x is None or len(ng) == 3: break
            ng.insert(0, x)
        h = ng if len(ng) >= 2 else None
        src = "순이익 YoY "
    else:
        src = "조정 EPS 증가율 "
    if h:
        d1 = h[-1] - h[-2]
        two_down = len(h) >= 3 and h[-1] < h[-2] < h[-3]
        v = "ok" if d1 > 1 else ("ng" if (d1 < -8 or (two_down and d1 < -3)) else "mid")
        if h[-1] < 0: v = "ng"
        put("C2", v, src + " → ".join(f"{x:+.0f}%" for x in h[-3:]))
    else:
        lv = [x["net_income"] for x in q[-3:]]
        v = "ok" if lv[0] < lv[1] < lv[2] and lv[2] > 0 else "ng" if lv[0] > lv[1] > lv[2] or lv[2] <= 0 else "mid"
        put("C2", v, "분기 순이익(전년 적자로 증가율 계산 불가) " + " → ".join(f"{x:,.0f}" for x in lv))
    rg = _yoy(q, "revenue")[-3:]
    if len(rg) == 3 and all(x is not None for x in rg):
        acc = rg[0] < rg[1] < rg[2]
        v = "ok" if (rg[-1] >= 25 or acc) else "mid" if rg[-1] >= 15 else "ng"
        put("C3", v, "매출 YoY " + " → ".join(f"{x:+.1f}%" for x in rg) + (" (3분기 가속)" if acc else ""))
    s = m.get("surprise")
    if s:
        eb = s["eps_actual"] > s["eps_est"]; rb = s["rev_actual"] > s["rev_est"]
        v = "ok" if eb and rb else "mid" if (eb or rb) else "ng"
        lb = s.get("label", "EPS")  # EPS 컨센서스가 없을 때만 '영업이익' 등 이익 지표로 대체(라벨 명시)
        put("C4", v, f"{lb} {s['eps_actual']} vs 예상 {s['eps_est']}, 매출 {s['rev_actual']} vs {s['rev_est']}")

    # ---------- A ----------
    a = m.get("annual_eps_growth"); lab = m.get("annual_eps_labels")
    if not (isinstance(a, list) and a):
        yrs = _annual(q)[-4:]
        if len(yrs) == 4:
            a = [pct(yrs[i][1], yrs[i-1][1]) if yrs[i-1][1] > 0 and yrs[i][1] > 0 else (None if yrs[i][1] <= 0 else 999)
                 for i in range(1, 4)]
            lab = [f"'{str(y)[2:]}" for y, _ in yrs[1:]]
    if isinstance(a, list) and a:
        if any(x is None or x <= 0 or x == 999 for x in a): v = "ng"
        elif all(x >= 25 for x in a): v = "ok"
        elif sum(1 for x in a if x >= 15) >= len(a) - 1: v = "mid"
        else: v = "ng"
        lab = lab or [f"Y{i+1}" for i in range(len(a))]
        fmt = lambda x: "적자" if x is None else ("흑전" if x == 999 else f"{x:+.0f}%")
        put("A1", v, ", ".join(f"{l} {fmt(x)}" for l, x in zip(lab, a)))
    r = m.get("roe")
    if num(r): put("A2", "ok" if r >= 17 else "mid" if r >= 10 else "ng", f"ROE {r:.1f}% (최근 12개월)")
    full = _annual(q)[-3:]
    if len(full) == 3:
        ni = [v for _, v in full]
        v = "ng" if any(x <= 0 for x in ni) else "ok" if ni[0] < ni[1] < ni[2] else "mid"
        put("A3", v, "연간 순이익 " + ", ".join(f"{y} {x:,.0f}" for y, x in full))
    if num(m.get("fcf_ttm")) and num(m.get("ni_ttm")):
        f, n = m["fcf_ttm"], m["ni_ttm"]
        v = "ok" if f >= n else ("mid" if n > 0 and f >= 0.8 * n else "ng")
        fm = (lambda x: f"{x:,.1f}") if max(abs(f), abs(n)) < 1000 else (lambda x: f"{x:,.0f}")
        put("A4", v, f"FCF {fm(f)} vs 순이익 {fm(n)}{m.get('cash_unit', '')} (최근 12개월)")

    # ---------- N ----------
    nd = m.get("new_driver")
    if nd and num(nd.get("value")):
        val = nd["value"]
        put("N1", "ok" if val >= 25 else "mid" if val >= 10 else "ng", f"{nd.get('desc', '신동력 지표')} {val:+.0f}%")
    p, hi, ma = m.get("price"), m.get("high_52w"), m.get("ma200")
    cur = m.get("currency", "$")
    money = (lambda x: f"{x:,.0f}원") if cur in ("원", "KRW") else (lambda x: f"{cur}{x:,.2f}")
    dd = None
    if p and hi:
        dd = pct(p, hi)
        put("N2", "ok" if dd >= -15 else "mid" if dd >= -25 else "ng", f"{money(p)} vs 고점 {money(hi)} → {dd:+.1f}%")
    pv = m.get("pivot")
    if p and num(pv):
        g = pct(p, pv)
        v = "ok" if 0 <= g <= 5 else "mid" if (g > 5 or g >= -15) else "ng"
        tag = "매수 범위" if 0 <= g <= 5 else "매수 범위 초과" if g > 5 else "피벗 아래(형성 중)" if g >= -15 else "피벗 크게 하회"
        src = f" · {m['_pivot_note']}" if m.get("_pivot_note") else ""
        put("N3", v, f"피벗 {money(pv)} 대비 {g:+.1f}% ({tag}{src})")
    if p and ma:
        g = pct(p, ma)
        put("N4", "ok" if g >= 0 else "mid" if g >= -3 else "ng", f"200일선 {money(ma)} 대비 {g:+.1f}%")

    # ---------- S ----------
    if "breakout" in m:
        b = m["breakout"]
        if not b: put("S1", "ng", "최근 베이스 돌파 없음")
        else:
            ratio = b["volume"] / b["avg_volume"]
            put("S1", "ok" if ratio >= 1.4 else "mid" if ratio > 1.0 else "ng",
                f"{b['date']} {b.get('change', 0):+.1f}%, 거래량 평균의 {ratio:.1f}배")
    sc = m.get("shares_change_yoy")
    if num(sc): put("S2", "ok" if sc <= -0.5 else "mid" if sc < 0.5 else "ng", f"주식 수 전년 대비 {sc:+.1f}%")
    dl = m.get("dilution_pct")
    if num(dl):
        put("S3", "ok" if dl < 2 else "mid" if dl < 10 else "ng",
            f"최근 1년 희석 {dl:.1f}%" + (f" ({m['dilution_note']})" if m.get("dilution_note") else ""))
    mc_ = m.get("market_cap_usd_b")
    if num(mc_):
        put("S4", "ok" if mc_ < 2 else "mid" if mc_ <= 20 else "ng", f"시가총액 약 ${mc_:,.1f}B")

    # ---------- L ----------
    rs = d.get("_rs")
    ext = m.get("rs_percentile") if isinstance(m.get("rs_percentile"), dict) else None
    pct_val, pct_src = (ext.get("value"), f"{ext.get('source', '외부')} {ext.get('date', '')}".strip()) if ext and num(ext.get("value")) else \
                       ((rs["percentile"], f"유니버스 {rs['universe_n']}종목 계산") if rs and rs.get("ok") and rs.get("percentile") is not None else (None, None))
    r1, ri = m.get("return_1y"), m.get("index_return_1y")
    if pct_val is not None:
        extra = f", 지수 대비 {rs['rel']:+.1f}%p" if rs and rs.get("ok") else ""
        put("L1", "ok" if pct_val >= 80 else "mid" if pct_val >= 70 else "ng", f"RS 백분위 {pct_val:.0f} ({pct_src}){extra}")
    elif rs and rs.get("ok"):
        # 백분위를 모르면 지수 대비 점수가 좋아도 최대 △(지침: RS 80 이상은 백분위로만 확인)
        put("L1", "mid" if rs["rel"] >= 0 else "ng",
            f"가중 RS {rs['score']:+.0f}% vs {d.get('_rs_index', '지수')} {rs['index_score']:+.0f}% → {rs['rel']:+.1f}%p · 백분위 확인 불가(최대 △)")
    elif num(r1) and num(ri):
        put("L1", "ok" if r1 >= ri + 20 else "mid" if r1 >= ri else "ng",
            f"1년 {r1:+.1f}% vs {m.get('index_name', '지수')} {ri:+.1f}%")
    ir = m.get("industry_rank")
    if ir and num(ir.get("rank")):
        rk, of = ir["rank"], ir.get("of") or ir["rank"]
        put("L2", "ok" if rk <= 3 else "mid" if rk <= of / 2 else "ng",
            f"{ir.get('basis', '업종')} {rk}위/{of}개")

    # ---------- I ----------
    ib = m.get("inst") or {}
    kf = d.get("kr_flow_file")
    if kf:
        # 한국: 신한 종목별동향 페이지 원문 행(inst_flow.py) → 20거래일 기관+외국인 / 연기금 순매수(주)
        fr = inst_flow.load(os.path.join(base_dir, kf), d.get("asof"), int(d.get("kr_flow_days", 20)))
        d["_inst"] = fr
        if fr.get("ok"):
            per = f"{fr['first'][5:].replace('-', '/')}~{fr['last'][5:].replace('-', '/')} {fr['n']}거래일"
            v1 = fr["inst_foreign"]
            put("I1", "ok" if v1 > 0 else "mid" if v1 == 0 else "ng",
                f"{per} 기관 {fr['inst']:+,}·외국인 {fr['foreign']:+,} = {v1:+,}주")
            v2 = fr["pension"]
            put("I2", "ok" if v2 > 0 else "mid" if v2 == 0 else "ng",
                f"{per} 연기금 {v2:+,}주 (순매수일 {fr['pension_pos_days']}/{fr['n']})")
        else:
            put("I1", "na", fr["why"]); put("I2", "na", fr["why"])
    if "I1" not in res and num(ib.get("buyers")) and num(ib.get("sellers")):
        put("I1", _ratio_rule(ib["buyers"], ib["sellers"]), f"{ib.get('period', '최근 분기')} 매수 {ib['buyers']}곳 vs 매도 {ib['sellers']}곳")
    elif "I1" not in res and num(ib.get("net_buy")):
        nb = ib["net_buy"]
        put("I1", "ok" if nb > 0 else "mid" if nb == 0 else "ng", f"{ib.get('period', '최근')} 기관·외국인 순매수 {nb:+,.0f}{ib.get('unit', '')}")
    if num(ib.get("ownership")):
        o = ib["ownership"]
        put("I3", "ok" if o < 60 else "mid" if o <= 85 else "ng", f"기관 보유 {o:.0f}%")
    qi = m.get("quality_inst") or {}
    if "I2" not in res and num(qi.get("buyers")) and num(qi.get("sellers")):
        put("I2", _ratio_rule(qi["buyers"], qi["sellers"]), f"{qi.get('desc', '우량 기관')} 매수 {qi['buyers']} vs 매도 {qi['sellers']}")
    elif "I2" not in res and num(qi.get("net")):
        nt = qi["net"]
        put("I2", "ok" if nt > 0 else "mid" if nt == 0 else "ng", f"{qi.get('desc', '우량 기관')} 순매수 {nt:+,.2f}{qi.get('unit', '')}")

    # ---------- M (+ L3 uses the index drawdown) ----------
    mcsv = d.get("market_csv")
    if mcsv:
        an = {name: market_days.analyze(os.path.join(base_dir, path)) for name, path in mcsv.items()}
        worst = min(a["drawdown_pct"] for a in an.values())
        last = list(an.values())[0]["last_date"][5:].replace("-", "/")
        ma_txt = lambda a: "" if a["ma50"] is None else f"(50일선 {a['ma50_gap_pct']:+.1f}%)"
        put("M1", "ok" if worst > -5 else "mid" if worst > -10 else "ng",
            f"{last} 고점 대비 " + ", ".join(f"{k} {a['drawdown_pct']:+.1f}%{ma_txt(a)}" for k, a in an.items()))
        if worst > -3:
            put("M2", "ok", "지수 고점 부근, 해당 없음")
        else:
            fs = [(k, a) for k, a in an.items() if a["ftd"]]
            if fs:
                k, a = fs[0]; put("M2", "ok", f"{k} {a['ftd'][0][5:].replace('-', '/')} FTD {a['ftd'][1]:+.2f}% (반등 {a['ftd'][2]}일차)")
            else:
                a0 = list(an.values())[0]; ld = a0['low_date'][5:].replace('-', '/')
                if a0["failed"]: put("M2", "ng", "반등 시도 실패(저점 이탈)")
                elif a0["rally_day"] < 4: put("M2", "mid", f"{ld} 저점 후 반등 {a0['rally_day']}일차, 대기")
                else: put("M2", "ng", f"{ld} 저점 후 반등 {a0['rally_day']}일째, FTD 없음")
        mx = max(a["dist_active"] for a in an.values())
        put("M3", "ok" if mx < 4 else "mid" if mx == 4 else "ng", ", ".join(f"{k} {a['dist_active']}회" for k, a in an.items()))
        key = m.get("rs_index") or list(an.keys())[0]
        idd = m.get("index_dd_52w", an[key]["drawdown_pct"])
        if rs and rs.get("ok"):
            v = "ok" if rs["rs_new_high_4w"] else "mid" if rs["rs_line_pct_of_high"] >= -5 else "ng"
            put("L3", v, f"RS선 52주 최고 대비 {rs['rs_line_pct_of_high']:+.1f}%, 최근 4주 신고가 {'○' if rs['rs_new_high_4w'] else '✕'}"
                + (", 주가보다 먼저 신고가" if rs["rs_leads_price"] else ""))
        elif dd is not None:
            v = "ok" if (dd >= -5 and dd >= idd) else "mid" if dd >= idd else "ng"
            put("L3", v, f"(근사) 종목 고점 대비 {dd:+.1f}% vs {key} {idd:+.1f}%")
        res["_market"] = an
        res["_market_state"] = market_days.market_state(an)
    return res

def base_pivot(d, base_dir):
    """weekly_csv가 있으면 oneil_base로 피벗을 정해 metrics.pivot에 넣는다(oneil-chart와 같은 피벗).
    직접 넣은 pivot과 1% 넘게 다르면 경고를 남기고 베이스 피벗을 쓴다."""
    if not d.get("weekly_csv"): return None
    R = oneil_base.load(os.path.join(base_dir, d["weekly_csv"]))
    cur = oneil_base.analyze(R)["current"]
    m = d.setdefault("metrics", {}); note = None
    if cur.get("pivot"):
        old = m.get("pivot")
        if num(old) and abs(old / cur["pivot"] - 1) > 0.01:
            note = f"WARNING: metrics.pivot {old} ≠ 베이스 피벗 {cur['pivot']:.2f} → 베이스 피벗 사용"
        m["pivot"] = cur["pivot"]; m["_pivot_note"] = f"{cur['pivot_src']}, {cur['status']}"
    else:
        m["_pivot_note"] = cur["status"]
        note = f"베이스 없음({cur['status']}): N3는 입력 pivot(없으면 52주 고점)으로 판정"
    return {"current": cur, "note": note}

def sector_check(d, base_dir):
    """섹터 판정. ① metrics.sector{group, rank, of, new_highs, source, date}(외부 수치) 우선
    ② rs_universe_csv + ticker 로 자동 계산. 둘 다 없으면 확인 불가."""
    ms = (d.get("metrics") or {}).get("sector")
    if isinstance(ms, dict) and (num(ms.get("rank")) or num(ms.get("new_highs"))):
        v, c1, c2 = oneil_sector.judge(ms.get("rank"), ms.get("of"), ms.get("new_highs"))
        return {"ok": True, "verdict": v, "text": f"{v} — {ms.get('group', '업종')} {ms.get('rank', '?')}위/{ms.get('of', '?')}개, "
                f"52주 신고가 {ms.get('new_highs', '확인불가')}개 ({ms.get('source', '외부')} {ms.get('date', '')})".strip()}
    if d.get("rs_universe_csv") and d.get("ticker"):
        up = os.path.join(base_dir, d["rs_universe_csv"])
        ud = oneil_sector.universe_date(up); ad = (d.get("_rs") or {}).get("date") or d.get("asof")
        if ud and ad:  # 유니버스가 분석 기준일과 10일 넘게 다르면 섹터 순위를 쓰지 않는다(RS 백분위와 같은 기준)
            import datetime as _d
            gap = abs((_d.date.fromisoformat(ud) - _d.date.fromisoformat(str(ad)[:10])).days)
            if gap > 10:
                return {"ok": False, "verdict": "확인 불가", "text": f"섹터 판정 확인 불가: 유니버스 기준일 {ud}가 분석 기준일 {str(ad)[:10]}와 {gap}일 차이(10일 초과). PC에서 유니버스 갱신 필요"}
        r = oneil_sector.analyze(oneil_sector.load(up), str(d["ticker"]))
        return {"ok": r["ok"], "verdict": r.get("verdict", "확인 불가"), "text": oneil_sector.summary(r)}
    return {"ok": False, "verdict": "확인 불가", "text": "섹터 판정 확인 불가: 유니버스(rs_universe_csv+ticker)나 metrics.sector 없음"}

def build_canslim(d, base_dir):
    """Return canslim list + missing/rejected messages + market analysis."""
    bp = base_pivot(d, base_dir)
    if bp:
        d["_base"] = bp
    if d.get("weekly_csv") and d.get("index_weekly_csv"):
        R = oneil_base.load(os.path.join(base_dir, d["weekly_csv"]))
        I = oneil_base.load(os.path.join(base_dir, d["index_weekly_csv"]))
        uni = oneil_rs.load_universe(os.path.join(base_dir, d["rs_universe_csv"])) if d.get("rs_universe_csv") else None
        d["_rs"] = oneil_rs.compute(R, I, uni); d["_rs_index"] = d.get("index_weekly_name", "지수")
    d["_sector"] = sector_check(d, base_dir)
    auto = auto_checks(d, base_dir)
    man = d.get("manual", {})
    letters, missing = [], []
    for sid, L, check, crit, core in SPEC:
        src = None
        if sid in man:
            mm = man[sid]
            if mm.get("verdict") != "na":
                missing.append(f"{sid} {check} (수동 판정 금지: metrics에 객관 지표로 입력하거나, 데이터가 없으면 na+사유)")
                continue
            if len(mm.get("status", "")) < 8:
                missing.append(f"{sid} {check} (na 사유 부족: 어디서 찾았는지 적을 것)"); continue
            src = {"verdict": "na", "status": mm["status"], "auto": False}
        elif sid in auto:
            src = dict(auto[sid]); src["auto"] = True
        if src is None:
            missing.append(f"{sid} {check}"); continue
        sub = {"id": sid, "check": check, "criterion": crit, "status": src["status"],
               "verdict": src["verdict"], "auto": src["auto"]}
        if core: sub["core"] = True
        if not letters or letters[-1]["k"] != L:
            letters.append({"k": L, "name": NAMES[L], "subs": []})
        letters[-1]["subs"].append(sub)
    d["_market_state"] = auto.get("_market_state")
    return letters, missing, auto.get("_market")

def score_letter(subs):
    vals = [PTS[s["verdict"]] for s in subs if s["verdict"] in PTS]
    if not vals: return "mid", None
    avg = sum(vals) / len(vals)
    v = "ok" if avg >= 1.5 else "mid" if avg >= 0.8 else "ng"
    if v == "ok" and any(s.get("core") and s["verdict"] in ("ng", "na") for s in subs): v = "mid"
    return v, avg

def total_score(letters_scored):
    """가중 종합점수(0~100). 항목 평균(0~2)을 비율로 바꿔 WEIGHTS로 가중. 데이터 없는 항목은 제외 후 재가중."""
    tw = ts = 0
    for L, v, avg in letters_scored:
        if avg is None: continue
        a = min(avg, 1.49) if v != "ok" else avg  # 핵심 체크 ✕/– 로 '부분'에 묶인 항목은 충족 점수를 주지 않음
        w = WEIGHTS[L["k"]]; tw += w; ts += w * a / 2
    return round(100 * ts / tw) if tw else None

def overall(letters_scored):
    v = {L["k"]: s for L, s, _ in letters_scored}
    others = sum(1 for k in "NSLI" if v.get(k) == "ok")
    if all(v.get(k) == "ok" for k in "CAM") and others >= 3: o = "매수 후보"
    elif v.get("C") == "ng" and v.get("A") == "ng": o = "부적합"
    else: o = "관찰 단계"
    return o, v.get("M") == "ng"
