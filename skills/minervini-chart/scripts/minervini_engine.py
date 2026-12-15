#!/usr/bin/env python3
"""미너비니 판정 엔진: 일봉 CSV → 트렌드 템플릿 8, 단계(1~4), VCP(수축·피벗·거래량), 매매 계획.

사용: python3 minervini_engine.py daily.csv [--index index_daily.csv] [--universe rs_universe.csv] [--ticker T] [--json]
CSV 열: date,open,high,low,close,volume (일봉, 최소 260거래일 권장 = 200일선 + 1개월 기울기 + 52주 고저)
주봉만 있으면 --weekly: 이동평균을 10·30·40주로 바꿔 트렌드 템플릿·단계만 판정하고 VCP는 '확인 불가'.

모든 기준값은 아래 CFG 한 곳에 있다. 사용자와 합의한 값으로 바꿀 때 CFG와 SKILL.md 표를 함께 고친다.
원서 수치(Trade Like a Stock Market Wizard, 2013)와 이 스킬의 제안값(원서에 고정 수치 없음)을 구분해 주석에 적었다.
판정은 그날까지의 데이터만 쓴다(사후 정보 없음). 과거 B·S 표시는 매일 그날까지의 데이터로 다시 판정한 결과다.
"""
import argparse, csv, json, os, sys, datetime as _dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import minervini_rs

CFG = {
    # --- 트렌드 템플릿 (원서) ---
    "ma": (50, 150, 200),          # 주봉 모드는 (10, 30, 40)
    "ma200_up_days": 21,           # 200일선이 1개월 이상 상승 (원서: 최소 1개월, 가급적 4~5개월)
    "ma200_up_pref_days": 105,     # 가점: 5개월 상승
    "above_low_pct": 30,           # 52주 저가 대비 +30% 이상 (원서)
    "within_high_pct": 25,         # 52주 고가 대비 -25% 이내 (원서)
    "rs_min": 70, "rs_pref": 80,   # 원서 70 이상, 프로젝트 지침 80 이상 → 70 미만 ✕ / 70~79 △ / 80+ ○
    # --- VCP (☆ = 제안값) ---
    "prior_up_pct": 30,            # ☆ 베이스 직전 6개월 저점 → 좌측 고점 상승률
    "prior_up_lookback": 126,
    "zigzag_pct": 3.0,             # ☆ 이 비율 미만의 되돌림은 수축으로 세지 않음
    "contr_hi_pos": 0.5,           # ☆ 수축 시작 고점은 베이스 상단 절반 이상(좌측 고점·그때까지 최저가의 중간값). 아래 고점은 직전 수축에 흡수
    "n_contr": (2, 6),             # 수축 2~6회 (보통 2~4)
    "shrink_ratio": 1.0,           # 각 수축 깊이 < 직전 × 이 값 (필수)
    "half_ratio": 0.6,             # ☆ 가점: 직전의 약 절반(≤0.6배)
    "first_max": 35, "first_void": 50,   # ☆ 첫 수축 35% 이하, 35~50% 감점, 50% 초과 무효
    "last_max": 10,                # ☆ 마지막 수축 10% 이하
    "weeks": (3, 65),              # 기간 3~65주 (원서)
    "dryup_ratio": 0.7,            # ☆ 마지막 수축 평균 거래량 < 50일 평균 × 0.7
    "vol_avg_days": 50,
    "bo_vol_x": 1.4,               # ☆ 돌파 거래량 50일 평균 1.4배 이상(원서는 '평균을 크게 웃도는 거래량', 고정 수치 없음)
    "buy_range_pct": 5,            # ☆ 매수 범위 피벗 +5% 이내(원서: 피벗 근처에서 매수, 고정 수치 없음)
    "wait_pct": 5,                 # 피벗 -5% 이내 = 피벗 대기
    "stop_cap_pct": 10,            # ★ 손절 = 마지막 수축 저점, 단 매수가 -10% 상한(원서: 손실은 최대 10%)
    "be_r": 2.0,                   # ☆ 수익이 손절폭(R)의 2배 → 손절을 본전으로(원서 원칙: 수익 난 거래를 손실로 끝내지 않음)
    "t1_r": 3.0,                   # ☆ 1차 익절 = 매수가 + 3R(원서의 손익비 3:1 지향)
    "tight_stop_pct": 8,           # ☆ 감점: 마지막 수축 저점까지 -8% 초과(손절 폭이 넓음)
    "minus_limit": 3,              # 감점 3개 이상 → 최대 '관심'
    "far_high_pct": 15,            # 감점: 52주 고가 대비 -15% 초과
}


# ---------------- 데이터 ----------------
def load(path):
    rows = []
    for x in csv.DictReader(open(path, encoding="utf-8-sig")):
        x = {k.strip().lower(): v for k, v in x.items() if k}
        try:
            rows.append({"date": x["date"][:10], **{k: float(str(x[k]).replace(",", "")) for k in ("open", "high", "low", "close", "volume")}})
        except (KeyError, ValueError, TypeError):
            continue
    rows.sort(key=lambda r: r["date"])
    out = []
    for r in rows:  # 같은 날짜 중복 행은 마지막 행만
        if out and out[-1]["date"] == r["date"]: out[-1] = r
        else: out.append(r)
    return out


def to_weekly(R):
    """일봉 → 주봉(월요일 라벨). 주봉 모드 입력 확인용."""
    W = {}
    for r in R:
        d = _dt.date.fromisoformat(r["date"]); wk = (d - _dt.timedelta(days=d.weekday())).isoformat()
        if wk not in W: W[wk] = dict(r, date=wk)
        else:
            m = W[wk]; m["high"] = max(m["high"], r["high"]); m["low"] = min(m["low"], r["low"])
            m["close"] = r["close"]; m["volume"] += r["volume"]
    return list(W.values())


def sma(vals, n):
    out, s = [None] * len(vals), 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= n: s -= vals[i - n]
        if i >= n - 1: out[i] = s / n
    return out


# ---------------- 트렌드 템플릿·단계 ----------------
def trend_template(R, t, M, rs_pct=None, cfg=CFG, weekly=False):
    """t일 기준 8개 조건. 반환: [(번호, 이름, 기준, 실제값, 'ok'|'mid'|'ng'|'na')]"""
    f, m, s = cfg["ma"] if not weekly else (10, 30, 40)
    c = R[t]["close"]; a50, a150, a200 = M[f][t], M[m][t], M[s][t]
    up = cfg["ma200_up_days"] if not weekly else 4
    pref = cfg["ma200_up_pref_days"] if not weekly else 21
    yr = 252 if not weekly else 52
    lab = ("50일", "150일", "200일") if not weekly else ("10주", "30주", "40주")
    res = []
    def add(no, name, crit, val, ok):
        res.append((no, name, crit, val, "na" if ok is None else ("ok" if ok is True else ok if isinstance(ok, str) else "ng")))
    if a200 is None or a150 is None or a50 is None:
        for i, n in enumerate(["주가>150·200", "150>200", "200 상승", "50>150·200", "주가>50", "저가+30%", "고가-25%", "RS"], 1):
            add(i, n, "", f"이동평균 계산 불가({len(R[:t+1])}봉)", None)
        return res
    add(1, f"주가 > {lab[1]}·{lab[2]}선", "위", f"{c/a150*100-100:+.1f}% / {c/a200*100-100:+.1f}%", c > a150 and c > a200)
    add(2, f"{lab[1]} > {lab[2]}선", "위", f"{a150/a200*100-100:+.1f}%", a150 > a200)
    p200 = M[s][t - up] if t - up >= 0 else None
    if p200 is None: add(3, f"{lab[2]}선 상승", "1개월↑", "기간 부족", None)
    else:
        k = 0  # 연속 상승 일수(전일 대비)
        while t - k - 1 >= 0 and M[s][t - k - 1] is not None and M[s][t - k] > M[s][t - k - 1]: k += 1
        ok = M[s][t] > p200 and k >= up
        v = f"{(M[s][t]/p200-1)*100:+.1f}%/1개월, 연속 {k}{'일' if not weekly else '주'}"
        add(3, f"{lab[2]}선 1개월↑ 상승", f"{up}{'일' if not weekly else '주'} 연속(5개월이면 가점)", v, ok if ok else ("mid" if M[s][t] > p200 else False))
        res[-1] = res[-1] + ({"pref": k >= pref},)
    add(4, f"{lab[0]} > {lab[1]}·{lab[2]}선", "위", f"{a50/a150*100-100:+.1f}% / {a50/a200*100-100:+.1f}%", a50 > a150 and a50 > a200)
    add(5, f"주가 > {lab[0]}선", "위", f"{c/a50*100-100:+.1f}%", c > a50)
    w = R[max(0, t - yr + 1): t + 1]
    lo = min(r["low"] for r in w); hi = max(r["high"] for r in w)
    short = len(w) < yr
    add(6, "52주 저가 대비", f"+{cfg['above_low_pct']}% 이상", f"{c/lo*100-100:+.0f}%" + (" (52주 미만)" if short else ""), c >= lo * (1 + cfg["above_low_pct"] / 100))
    add(7, "52주 고가 대비", f"-{cfg['within_high_pct']}% 이내", f"{c/hi*100-100:+.1f}%" + (" (52주 미만)" if short else ""), c >= hi * (1 - cfg["within_high_pct"] / 100))
    if rs_pct is None: add(8, "RS 백분위", f"{cfg['rs_min']}↑(80↑ ○)", "확인 불가", None)
    else: add(8, "RS 백분위", f"{cfg['rs_min']}↑(80↑ ○)", f"{rs_pct}", "ok" if rs_pct >= cfg["rs_pref"] else ("mid" if rs_pct >= cfg["rs_min"] else False))
    return res


def stage(R, t, M, cfg=CFG, weekly=False):
    """1 바닥 / 2 상승 / 3 천장 / 4 하락 (제안 근사: 이동평균 배열과 200일선 기울기)."""
    f, m, s = cfg["ma"] if not weekly else (10, 30, 40)
    up = cfg["ma200_up_days"] if not weekly else 4
    if t - up < 0 or M[s][t - up] is None or M[f][t] is None:
        return None, "이동평균 계산 불가"
    c = R[t]["close"]; a50, a150, a200 = M[f][t], M[m][t], M[s][t]
    sl = (a200 / M[s][t - up] - 1) * 100
    L2 = "40주선" if weekly else "200선"
    if c > a150 > a200 and a50 > a150 and sl > 0:
        return 2, f"주가>중기>장기선, 단기선 최상단, {L2} {sl:+.1f}%/1개월"
    if c < a200 and sl < -0.5:
        return 4, f"주가 {L2} 아래, {L2} {sl:+.1f}%/1개월 하락"
    look = 126 if not weekly else 26
    was2 = any(M[f][k] and M[m][k] and M[s][k] and M[s][max(0, k - up)] and R[k]["close"] > M[m][k] > M[s][k] and M[f][k] > M[m][k]
               and M[s][k] > M[s][max(0, k - up)] for k in range(max(0, t - look), t))
    if was2 and sl >= -0.5:
        return 3, f"최근 6개월 내 2단계 → 이동평균 배열 붕괴, {L2} {sl:+.1f}%/1개월(평탄·상승)"
    return 1, f"{L2} {sl:+.1f}%/1개월(평탄), 2단계 배열 아님"


def stage2_base_count(R, t, M, cfg=CFG):
    """2단계 진입 이후 베이스 순번(근사): 10% 이상 조정 후 신고가로 끝난 구간 수 + 현재 베이스."""
    f, m, s = cfg["ma"]; up = cfg["ma200_up_days"]
    k0 = t
    while k0 - 1 >= 0 and all(M[x][k0 - 1] is not None for x in (f, m, s)) and k0 - 1 - up >= 0 and M[s][k0 - 1 - up] is not None \
            and R[k0 - 1]["close"] > M[s][k0 - 1] and M[m][k0 - 1] > M[s][k0 - 1]:
        k0 -= 1
    hi, low, n, inbase = R[k0]["high"], None, 0, False
    for k in range(k0, t + 1):
        h, l = R[k]["high"], R[k]["low"]
        if h > hi:
            if inbase: n += 1; inbase = False
            hi = h; low = None
        elif l <= hi * 0.9:
            inbase = True
    return n + (1 if inbase else 0) or 1, R[k0]["date"]


# ---------------- VCP ----------------
def zigzag(R, a, b, pct):
    """a~b 구간 고가·저가 지그재그. 반환 [(idx, 'H'|'L', price)], a는 H로 시작."""
    pts = [(a, "H", R[a]["high"])]; mode = "H"; ext = (a, R[a]["high"])
    for k in range(a + 1, b + 1):
        h, l = R[k]["high"], R[k]["low"]
        if mode == "H":
            if h >= ext[1]: ext = (k, h); pts[-1] = (k, "H", h)
            elif l <= ext[1] * (1 - pct / 100): mode = "L"; ext = (k, l); pts.append((k, "L", l))
        else:
            if l <= ext[1]: ext = (k, l); pts[-1] = (k, "L", l)
            elif h >= ext[1] * (1 + pct / 100): mode = "H"; ext = (k, h); pts.append((k, "H", h))
    return pts


def contractions(R, a, b, cfg=CFG):
    """좌측 고점 a부터 b까지의 수축(고점→저점) 목록. 직전 저점을 깨는 다리는 직전 수축에 합친다."""
    pts = zigzag(R, a, b, cfg["zigzag_pct"])
    C = []
    for j in range(len(pts) - 1):
        if pts[j][1] != "H" or pts[j + 1][1] != "L": continue
        c = {"hi_i": pts[j][0], "hi": pts[j][2], "lo_i": pts[j + 1][0], "lo": pts[j + 1][2]}
        # 2026-12-15 사용자 결정: 오른쪽에서 고점이 높아지는 수축도 센다(예전: 더 높은 회복 고점이 나오면 아래 고점 수축 삭제).
        # 단, 베이스 하단 절반에서 시작한 되돌림은 새 수축으로 세지 않고 직전 수축에 흡수한다(바닥권 등락 제외).
        runmin = min(R[k]["low"] for k in range(a, c["hi_i"] + 1))
        mid = runmin + (R[a]["high"] - runmin) * cfg["contr_hi_pos"]
        if C and c["hi"] < mid:
            if c["lo"] < C[-1]["lo"]: C[-1].update(lo=c["lo"], lo_i=c["lo_i"])
        else:
            C.append(c)
        # 저점이 직전 수축 저점을 깨면(언더컷) 직전 수축에 합친다: VCP는 저점이 높아지는 수축의 연속
        while len(C) > 1 and C[-1]["lo"] < C[-2]["lo"]:
            last = C.pop(); C[-1].update(lo=last["lo"], lo_i=last["lo_i"])
    # 바깥 봉(같은 날 신저가와 더 높은 고가) 때문에 지그재그가 놓친 고점 보정:
    # 수축 고점 = 직전 수축 저점(첫 수축은 좌측 고점) 다음 날부터 이 수축 저점 전날까지의 최고 고가
    for j, c in enumerate(C):
        s0 = a if j == 0 else C[j - 1]["lo_i"] + 1
        if c["lo_i"] - 1 >= s0:
            k = max(range(s0, c["lo_i"]), key=lambda x: (R[x]["high"], x))
            if R[k]["high"] > c["hi"]: c.update(hi=R[k]["high"], hi_i=k)
    for c in C: c["depth"] = (c["hi"] - c["lo"]) / c["hi"] * 100
    # 마지막 저점 이후 아직 지그재그 기준만큼 못 내려간 진행 중 되돌림은 수축으로 세지 않는다
    return C


def vol_avg(R, k, n):
    seg = R[max(0, k - n):k]
    return sum(r["volume"] for r in seg) / len(seg) if seg else None


def vcp(R, t, M, cfg=CFG, max_days=None):
    """t일 기준 현재 베이스의 VCP 판정. 피벗 = 마지막 수축의 고점."""
    max_days = max_days or cfg["weeks"][1] * 5
    a0 = max(0, t - max_days)
    hi_i = max(range(a0, t + 1), key=lambda k: (R[k]["high"], k))
    out = {"t": t, "left_i": hi_i, "left_hi": R[hi_i]["high"], "contr": [], "must": [], "minus": [], "status": None, "pivot": None}
    days = t - hi_i
    if days < 5:
        out["status"] = "신고가 진행(베이스 없음)"; return out
    C = contractions(R, hi_i, t, cfg)
    out["contr"] = C
    if not C:
        out["status"] = "베이스 형성 중(수축 없음)"; return out
    # 진행 중 상태 판단: 마지막 수축의 저점 이후
    last = C[-1]
    pv = last["hi"]; out["pivot"] = pv; out["pivot_i"] = last["hi_i"]
    c = R[t]["close"]
    lb = max(0, hi_i - cfg["prior_up_lookback"])
    pre_lo = min(r["low"] for r in R[lb:hi_i + 1]) if hi_i > lb else R[hi_i]["low"]
    prior = (R[hi_i]["high"] / pre_lo - 1) * 100
    wk = days / 5
    d = [x["depth"] for x in C]
    shrink = all(d[i] < d[i - 1] * cfg["shrink_ratio"] for i in range(1, len(d)))
    half = all(d[i] <= d[i - 1] * cfg["half_ratio"] for i in range(1, len(d))) if len(d) > 1 else False
    va = vol_avg(R, last["hi_i"], cfg["vol_avg_days"])
    seg = R[last["hi_i"]: t + 1]
    vlast = sum(r["volume"] for r in seg) / len(seg)
    dry = va and vlast / va
    base_vols = sorted(r["volume"] for r in R[hi_i: t + 1])
    low10 = base_vols[min(len(base_vols) - 1, 9)]
    lowest_in_last = any(r["volume"] <= low10 for r in seg)
    must = [
        ("베이스 전 상승", f"+{cfg['prior_up_pct']}%↑", f"{prior:+.0f}%", prior >= cfg["prior_up_pct"]),
        ("수축 횟수", f"{cfg['n_contr'][0]}~{cfg['n_contr'][1]}회", f"{len(C)}회", cfg["n_contr"][0] <= len(C) <= cfg["n_contr"][1]),
        ("수축이 점점 얕아짐", "각 < 직전", " → ".join(f"{x:.0f}%" for x in d), shrink and len(d) >= 2),
        ("첫 수축 깊이", f"≤{cfg['first_max']}%", f"{d[0]:.0f}%", d[0] <= cfg["first_max"]),
        ("마지막 수축 깊이", f"≤{cfg['last_max']}%", f"{d[-1]:.1f}%", d[-1] <= cfg["last_max"]),
        ("기간", f"{cfg['weeks'][0]}~{cfg['weeks'][1]}주", f"{wk:.0f}주", cfg["weeks"][0] <= wk <= cfg["weeks"][1]),
        ("마지막 수축 거래량 마름", f"<50일 평균×{cfg['dryup_ratio']}", f"{dry:.2f}배" if dry else "–", bool(dry) and dry < cfg["dryup_ratio"]),
    ]
    # 우측(마지막 수축 이후 포함) 대량 하락일 vs 대량 상승일
    right = R[C[0]["lo_i"]: t + 1]
    va_r = vol_avg(R, C[0]["lo_i"], cfg["vol_avg_days"]) or 1
    hd = sum(1 for k in range(C[0]["lo_i"], t + 1) if k > 0 and R[k]["close"] < R[k - 1]["close"] and R[k]["volume"] >= 1.4 * va_r)
    hu = sum(1 for k in range(C[0]["lo_i"], t + 1) if k > 0 and R[k]["close"] > R[k - 1]["close"] and R[k]["volume"] >= 1.4 * va_r)
    stop_gap = (pv - last["lo"]) / pv * 100
    yr = R[max(0, t - 251): t + 1]; hi52 = max(r["high"] for r in yr)
    minus = [
        ("수축 1회 또는 7회 이상", len(C) == 1 or len(C) > cfg["n_contr"][1]),
        ("우측 대량 하락일 > 대량 상승일", hd > hu, f"{hd} vs {hu}"),
        (f"마지막 수축 저점까지 -{cfg['tight_stop_pct']}% 초과", stop_gap > cfg["tight_stop_pct"], f"{stop_gap:.1f}%"),
        (f"첫 수축 {cfg['first_max']}~{cfg['first_void']}%", cfg["first_max"] < d[0] <= cfg["first_void"]),
        (f"52주 고가 대비 -{cfg['far_high_pct']}% 초과", c < hi52 * (1 - cfg["far_high_pct"] / 100), f"{c/hi52*100-100:+.1f}%"),
    ]
    out.update(prior=prior, weeks=wk, depths=d, half=half, dry=dry, lowest_vol_in_last=lowest_in_last,
               must=must, minus=minus, stop_gap=stop_gap, heavy=(hd, hu))
    must_ok = all(x[3] for x in must)
    out["must_ok"] = must_ok; out["minus_n"] = sum(1 for x in minus if x[1])
    if d[0] > cfg["first_void"] or R[t]["low"] < min(x["lo"] for x in C) * 0.999 and c < C[0]["lo"]:
        out["status"] = "무효(첫 수축 50% 초과 또는 베이스 저점 이탈)"
    elif c > pv:
        out["status"] = "돌파(매수 범위)" if c <= pv * (1 + cfg["buy_range_pct"] / 100) else "돌파(추격 금지)"
    elif c >= pv * (1 - cfg["wait_pct"] / 100):
        out["status"] = "피벗 대기"
    else:
        out["status"] = "수축 진행 중"
    return out


# ---------------- 과거 타점(매일 그날까지의 데이터로 재판정) ----------------
def backtest(R, M, cfg=CFG):
    f = cfg["ma"][0]
    cycles, k, misses = [], 0, []
    n = len(R); start = max(cfg["ma"][2] + cfg["ma200_up_days"], 60)
    t = start
    while t < n:
        v = vcp(R, t - 1, M, cfg)
        pv = v.get("pivot")
        if pv and v.get("must_ok") and v["status"] in ("피벗 대기", "수축 진행 중") and R[t]["close"] > pv:
            tt = trend_template(R, t, M, None, cfg)
            tt_ok = all(x[4] in ("ok", "na") for x in tt[:7])
            va = vol_avg(R, t, cfg["vol_avg_days"]); vx = R[t]["volume"] / va if va else 0
            if not (tt_ok and vx >= cfg["bo_vol_x"]):
                misses.append({"i": t, "pivot": pv, "volx": vx, "why": "거래량 미달" if tt_ok else "트렌드 템플릿 미충족"})
                t += 1; continue
            buy = pv; lo = v["contr"][-1]["lo"]
            stop = max(lo, buy * (1 - cfg["stop_cap_pct"] / 100)); r = buy - stop
            cy = {"b": t, "pivot": pv, "buy": buy, "stop0": stop, "volx": vx, "chase": R[t]["close"] > pv * (1 + cfg["buy_range_pct"] / 100),
                  "contr": v["contr"], "left_i": v["left_i"]}
            t1 = buy + cfg["t1_r"] * r; be = False; end = None; mg = mv = 0
            for k in range(t + 1, n):
                if R[k]["low"] <= stop:
                    cy["stop"] = k; cy["stop_px"] = stop; cy["be_stop"] = be; end = k; break
                if not be and R[k]["high"] >= buy + cfg["be_r"] * r:
                    be = True; stop = buy; cy["be"] = k
                if "s1" not in cy and R[k]["high"] >= t1: cy["s1"] = k
                g = R[k]["close"] / R[k - 1]["close"] - 1
                newg, newv = g > mg and g > 0, R[k]["volume"] > mv
                mg, mv = max(mg, g), max(mv, R[k]["volume"])
                r15 = k >= 15 and R[k]["close"] / R[k - 15]["close"] - 1 >= 0.25
                if k - t >= 10 and g > 0 and r15 and (newg or newv):
                    cy["sc"] = k; end = k; break
                if M[f][k] and R[k]["close"] < M[f][k] and R[k]["volume"] >= (vol_avg(R, k, cfg["vol_avg_days"]) or 0):
                    cy["s2"] = k; end = k; break
            cy["active"] = end is None
            cycles.append(cy)
            t = (end + 1) if end is not None else n
            continue
        t += 1
    return cycles, misses


# ---------------- 오늘 판정(어제 베이스 기준) ----------------
def anchor_base(R, t, M, cfg=CFG, look=10):
    """오늘(또는 최근 며칠) 피벗을 넘본 경우, 그 직전까지의 베이스를 찾는다.
    돌파일에는 장중 신고가가 좌측 고점을 새로 잡아 베이스가 사라지므로, 판정은 '어제 종가까지의 베이스' 기준으로 한다.
    반환: (k, vcp(k)) — k = 기준 베이스의 마지막 날, k+1 = 피벗을 처음 넘본 날. 없으면 (None, None)"""
    for k in range(t - 1, max(0, t - look) - 1, -1):
        vk = vcp(R, k, M, cfg)
        st = vk.get("status") or ""
        if vk.get("pivot") and not st.startswith(("돌파", "무효", "신고가")) and R[k + 1]["high"] > vk["pivot"]:
            return k, vk
        if not st.startswith(("돌파", "신고가")): break
    return None, None


def judge_day(R, d, M, v, tt, cfg=CFG):
    """d일 봉을 베이스 v(전날까지)의 피벗에 대해 판정"""
    pv = v["pivot"]; c = R[d]["close"]
    va = vol_avg(R, d, cfg["vol_avg_days"]) or 0
    vx = R[d]["volume"] / va if va else 0
    tt_ok = all(x[4] in ("ok", "na") for x in tt[:7])
    must_fail = [x[0] for x in v.get("must", []) if not x[3]]
    out = {"i": d, "date": R[d]["date"], "close": c, "high": R[d]["high"], "pivot": pv, "dist": (c / pv - 1) * 100,
           "vol": R[d]["volume"], "volx": vx, "need_vol": va * cfg["bo_vol_x"], "must_fail": must_fail, "tt_ok": tt_ok, "b": False}
    if c > pv * (1 + cfg["buy_range_pct"] / 100):
        why = []
        if must_fail: why.append("VCP 필수 ✕")
        if vx < cfg["bo_vol_x"]: why.append("거래량 미달")
        out["result"] = "돌파(추격 금지)" + (f" · 원래도 B 아님({', '.join(why)})" if why else "")
    elif c > pv:
        why = []
        if must_fail: why.append("VCP 필수 ✕(" + ", ".join(must_fail) + ")")
        if not tt_ok: why.append("트렌드 템플릿 1~7 ✕")
        if vx < cfg["bo_vol_x"]: why.append(f"거래량 {vx:.1f}배 < {cfg['bo_vol_x']}배")
        out["b"] = not why
        out["result"] = "돌파(매수 범위) · B" if not why else "피벗 돌파 · B 아님: " + " / ".join(why)
    else:
        out["result"] = "장중 돌파 실패(종가 피벗 아래)"
    return out


def action(res, cfg=CFG):
    """맨 위 행동 한 줄: (라벨, 설명)"""
    vd = res["verdict"]; v = res["vcp"]; p = res.get("plan"); td = res.get("today")
    if vd[0] == "제외" and not (td and "추격" in (v.get("status") or "")):
        return "제외", vd[1]
    f = _f
    if td:
        if v["status"].startswith("돌파(추격"):
            return "추격 금지", f"피벗 {f(td['pivot'])} 대비 {td['dist']:+.1f}% > +{cfg['buy_range_pct']}% → 다음 베이스 대기"
        if td.get("b") and v["status"].startswith("돌파(매수"):
            return "매수 가능", f"상단 {f(p['buy_top'])}까지 · 손절 {f(p['stop'])}({p['stop_pct']:+.1f}%) · 1차 익절 {f(p['t1'])}"
        if "B 아님" in v["status"]:
            return "B 아님", v["status"].split("B 아님: ")[-1]
        if v["status"].startswith("장중 돌파 실패"):
            return "대기", f"장중 {f(td['high'])}까지 넘었으나 종가 {f(td['close'])} < 피벗 {f(td['pivot'])} → 종가 돌파 + 거래량 ≥{td['need_vol']:,.0f} 필요"
        if v["status"].startswith("돌파 후 피벗 아래"):
            return "경고", f"돌파 후 종가가 피벗 {f(td['pivot'])} 아래로 재진입"
    st = v.get("status") or ""
    if st.startswith("신고가"):
        return "관망", "베이스 없음(신고가 진행) → 새 베이스·수축 형성 대기"
    if st.startswith("무효"):
        return "제외", st
    if p and v.get("must"):
        fails = [x[0] for x in v["must"] if not x[3]]
        if fails:
            return "관망", "VCP 필수 ✕(" + ", ".join(fails) + ") → 피벗을 넘어도 B 아님"
        return "대기", f"종가 > 피벗 {f(p['pivot'])} + 거래량 ≥{p['bo_vol']:,.0f}주면 매수 · 상단 {f(p['buy_top'])} · 손절 {f(p['stop'])}"
    return "관망", st


# ---------------- 종합 ----------------
def analyze(R, I=None, universe=None, ticker=None, cfg=CFG, weekly=False):
    closes = [r["close"] for r in R]
    per = cfg["ma"] if not weekly else (10, 30, 40)
    M = {p: sma(closes, p) for p in per}
    t = len(R) - 1
    rs = minervini_rs.compute(R, I, universe, weekly)
    rs_pct = rs.get("percentile")
    tt = trend_template(R, t, M, rs_pct, cfg, weekly)
    st = stage(R, t, M, cfg, weekly)
    res = {"date": R[t]["date"], "close": R[t]["close"], "tt": tt, "stage": st, "rs": rs, "weekly": weekly, "M": M}
    if weekly:
        res["vcp"] = {"status": "확인 불가(주봉 모드: VCP 수축은 일봉 필요)", "contr": [], "must": [], "minus": []}
        res["cycles"], res["misses"] = [], []
    else:
        res["base_no"], res["stage2_from"] = stage2_base_count(R, t, M, cfg) if st[0] == 2 else (None, None)
        v = vcp(R, t, M, cfg)
        k, vk = anchor_base(R, t, M, cfg)
        if vk is not None:  # 피벗을 넘본 날: 어제(k) 종가까지의 베이스로 고정하고 오늘 봉을 판정
            first = judge_day(R, k + 1, M, vk, trend_template(R, k + 1, M, rs_pct, cfg), cfg)
            v = dict(vk); v["base_asof"] = R[k]["date"]  # v["t"] = k(베이스 마지막 날)
            td = dict(first); td["first_date"] = first["date"]; td["first_result"] = first["result"]; td["first_volx"] = first["volx"]
            if k + 1 == t:
                v["status"] = first["result"]
            else:
                c = R[t]["close"]; pv = vk["pivot"]; n_after = t - (k + 1)
                td.update(close=c, high=R[t]["high"], dist=(c / pv - 1) * 100, date=R[t]["date"],
                          vol=R[t]["volume"], volx=R[t]["volume"] / (vol_avg(R, t, cfg["vol_avg_days"]) or 1))
                if c > pv * (1 + cfg["buy_range_pct"] / 100): v["status"] = f"돌파(추격 금지) · 첫 돌파 {first['date']} 후 {n_after}일"
                elif c > pv: v["status"] = (f"돌파(매수 범위) · 첫 돌파 {first['date']} 후 {n_after}일" if first["b"]
                                            else f"피벗 위 {n_after}일째 · B 아님: 첫 돌파일 {first['result'].split(': ')[-1]}")
                else: v["status"] = f"돌파 후 피벗 아래 재진입 · 첫 돌파 {first['date']}"
            res["today"] = td
        res["vcp"] = v
        res["cycles"], res["misses"] = backtest(R, M, cfg)
        if v.get("pivot"):
            pv = v["pivot"]; lo = v["contr"][-1]["lo"]
            stop = max(lo, pv * (1 - cfg["stop_cap_pct"] / 100))
            R1 = pv - stop
            res["plan"] = {"pivot": pv, "buy_top": pv * (1 + cfg["buy_range_pct"] / 100), "stop": stop,
                           "stop_pct": (stop / pv - 1) * 100, "R": R1, "be_at": pv + cfg["be_r"] * R1,
                           "t1": pv + cfg["t1_r"] * R1, "t1_pct": cfg["t1_r"] * R1 / pv * 100,
                           "dist": (R[t]["close"] / pv - 1) * 100,
                           "bo_vol": (vol_avg(R, t + 1, cfg["vol_avg_days"]) or 0) * cfg["bo_vol_x"]}
            if res.get("today"): res["plan"]["bo_vol"] = res["today"]["need_vol"]
    res["verdict"] = verdict(res, cfg)
    res["action"] = action(res, cfg)
    return res


def verdict(res, cfg=CFG):
    """차트 판정(시장·섹터·펀더멘털 제외): 통과 / 관심(조건부) / 제외 + 이유"""
    tt = res["tt"]; v = res["vcp"]
    ng = [x for x in tt if x[4] == "ng"]; na = [x for x in tt if x[4] == "na"]
    if ng: return "제외", f"트렌드 템플릿 ✕ {len(ng)}개(" + ", ".join(str(x[0]) for x in ng) + ") → 2단계 아님"
    if res["stage"][0] != 2: return "제외", f"{res['stage'][0]}단계"
    st = v.get("status") or ""
    if st.startswith("돌파(추격"): return "제외", f"추격 금지(피벗 {res.get('plan', {}).get('dist', 0):+.1f}%)"
    if "B 아님" in st: return "관심(조건부)", st.replace("피벗 돌파 · ", "피벗 돌파했으나 ")
    if st.startswith(("장중 돌파 실패", "돌파 후 피벗 아래")): return "관심(조건부)", st
    if st.startswith("무효"): return "제외", st
    if res["weekly"]: return "관심(조건부)", "주봉 모드 → VCP 확인 불가"
    if not v.get("must"): return "관심(조건부)", st
    fails = [x[0] for x in v["must"] if not x[3]]
    if fails: return "관심(조건부)", "VCP 필수 ✕: " + ", ".join(fails)
    if v.get("minus_n", 0) >= cfg["minus_limit"]: return "관심(조건부)", f"VCP 감점 {v['minus_n']}개"
    if na: return "관심(조건부)", "확인 불가: " + ", ".join(x[1] for x in na) + " → 확인 전까지 최대 관심"
    if st.startswith("돌파(매수 범위)"):
        td = res.get("today")
        if td and not td.get("b"): return "관심(조건부)", "매수 범위지만 첫 돌파일이 B 아님: " + td.get("first_result", "")
        return "통과(돌파)", "VCP 필수 충족 + 매수 범위 내" + (f" + 돌파일 {td['first_date'][5:]} 거래량 {td['first_volx']:.1f}배" if td else "(돌파일 거래량은 출력 확인)")
    return "관심(조건부)", f"VCP 충족, {st} → 피벗 돌파 + 거래량 {cfg['bo_vol_x']}배 대기"


def _f(v): return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}"


def summary(res, cfg=CFG):
    S = {"ok": "○", "mid": "△", "ng": "✕", "na": "–"}
    L = [f"[기준일] {res['date']} 종가 {_f(res['close'])}" + (" (주봉 모드)" if res["weekly"] else "")]
    L.append(f"[판정] {res['verdict'][0]} — {res['verdict'][1]}")
    if res.get("action"): L.append(f"[행동] {res['action'][0]} — {res['action'][1]}")
    td = res.get("today")
    if td:
        L.append(f"[오늘 판정] 기준 베이스 = {res['vcp']['base_asof']} 종가까지 · {td['date']} 종가 {_f(td['close'])} vs 피벗 {_f(td['pivot'])} ({td['dist']:+.1f}%)"
                 f" · 거래량 {td['vol']:,.0f} = 50일 평균 {td['volx']:.1f}배(기준 {CFG['bo_vol_x']}배, ≥{td['need_vol']:,.0f})"
                 + (f" · 첫 돌파 {td['first_date']}: {td['first_result']}" if td['first_date'] != td['date'] else ""))
    st = res["stage"]
    L.append(f"[단계] {st[0]}단계 — {st[1]}" + (f" · 2단계 베이스 {res['base_no']}번째(근사, 2단계 시작 {res['stage2_from']})" if res.get("base_no") else ""))
    L.append(f"[트렌드 템플릿] {sum(1 for x in res['tt'] if x[4]=='ok')}/8 ○")
    for x in res["tt"]:
        L.append(f"  {x[0]} {S[x[4]]} {x[1]} | 기준 {x[2]} | {x[3]}" + (" · 5개월 상승(가점)" if len(x) > 5 and x[5].get("pref") else ""))
    v = res["vcp"]
    L.append(f"[VCP] 상태 {v.get('status')}" + (f" · 피벗 {_f(v['pivot'])}" if v.get("pivot") else ""))
    for c in v.get("contr", []):
        L.append(f"  T: {_f(c['hi'])} → {_f(c['lo'])} (-{c['depth']:.1f}%)")
    for x in v.get("must", []):
        L.append(f"  필수 {'○' if x[3] else '✕'} {x[0]} | 기준 {x[1]} | {x[2]}")
    if v.get("half"): L.append("  가점: 수축이 직전의 약 절반씩 줄어듦")
    if v.get("must") and v.get("lowest_vol_in_last"): L.append("  가점: 베이스 최저 거래량 10일 중 하루 이상이 마지막 수축에 있음")
    for x in v.get("minus", []):
        L.append(f"  감점 {'✕' if x[1] else '·'} {x[0]}" + (f" ({x[2]})" if len(x) > 2 else ""))
    if res.get("plan"):
        p = res["plan"]
        L.append(f"[계획] 피벗 {_f(p['pivot'])} (현재 {p['dist']:+.1f}%) / 매수 상단 {_f(p['buy_top'])} / 손절 {_f(p['stop'])} ({p['stop_pct']:+.1f}%, 1R={_f(p['R'])})"
                 f" / 본전 이동 {_f(p['be_at'])}(+2R) / 1차 익절 {_f(p['t1'])}(+3R, {p['t1_pct']:+.1f}%) / 돌파 거래량 ≥{p['bo_vol']:,.0f}")
    L.append("[RS] " + minervini_rs.summary(res["rs"]))
    for cy in res.get("cycles", []):
        e = []
        for k, nm in (("be", "본전 이동"), ("s1", "S1 +3R"), ("stop", "손절"), ("sc", "SC"), ("s2", "S2 50일선 대량 이탈")):
            if k in cy: e.append(f"{nm} {res_date(res, cy[k])}")
        L.append(f"[과거 B] {res_date(res, cy['b'])} 피벗 {_f(cy['pivot'])} 거래량 {cy['volx']:.1f}배" + (" ※추격" if cy["chase"] else "") + " → " + (", ".join(e) or "") + (" (진행 중)" if cy["active"] else ""))
    if res.get("misses"):
        L.append(f"[참고] 매수로 치지 않은 피벗 돌파 {len(res['misses'])}회(거래량 미달·트렌드 템플릿 미충족)")
    return "\n".join(L)


_DATES = []
def res_date(res, i): return _DATES[i] if i < len(_DATES) else str(i)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv"); ap.add_argument("--index"); ap.add_argument("--universe"); ap.add_argument("--ticker")
    ap.add_argument("--weekly", action="store_true"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    R = load(a.csv); _DATES[:] = [r["date"] for r in R]
    I = load(a.index) if a.index else None
    U = minervini_rs.load_universe(a.universe) if a.universe else None
    res = analyze(R, I, U, a.ticker, weekly=a.weekly)
    if a.json:
        res.pop("M", None); print(json.dumps(res, ensure_ascii=False, default=str))
    else:
        print(summary(res))


if __name__ == "__main__":
    main()
