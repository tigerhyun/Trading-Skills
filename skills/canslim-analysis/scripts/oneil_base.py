#!/usr/bin/env python3
"""오닐 베이스·피벗 판정 (주봉). oneil-chart와 canslim-analysis가 같은 파일을 쓴다 — 고칠 때 두 곳을 함께 바꾼다.

사용: python3 oneil_base.py weekly.csv [--index index_weekly.csv] [--json]
CSV 열: date,open,high,low,close,volume (주봉, 최근 약 2년)

상태 기계(주 단위로 앞에서부터, 그 주까지의 데이터만 사용 — 사후 정보 없음)
  추세: 고점(peak)을 갱신하며 진행. 저가가 고점 -8% 이하로 내려가면 베이스 시작(좌측 고점 = peak).
  베이스: 베이스 저점, 우측 고점, 핸들을 추적한다.
    핸들: 우측 고점이 베이스 상단 절반이고 좌측 고점의 85% 이상인 뒤 저가가 4% 이상 밀리면 시작.
          핸들 저점이 베이스 중간값 아래로 가거나 핸들 깊이가 15%를 넘으면 핸들 취소(우측 진행으로 복귀).
          핸들 중 고가가 핸들 고점을 넘었지만 종가가 못 넘으면 핸들 고점(=피벗)을 그 고가로 올린다.
    피벗: 핸들 고점 > 더블바텀 가운데 고점 > 좌측 고점 순으로 정한다.
    돌파: 주봉 종가 > 피벗(직전 주까지로 계산한 피벗).
  돌파 후: 저가가 피벗 -8% 이하로 내려가면 돌파 실패 → 같은 베이스로 복귀(재돌파 시 재진입).
           돌파 후 고점에서 -8% 하락하면 새 베이스. 직전 돌파 후 +20% 이상 올랐고 새 저점이 직전 베이스 저점보다 높으면 단계 +1,
           +20% 미만이면 같은 단계, 직전 베이스 저점을 깨면 1단계로 리셋.
  베이스가 65주를 넘으면 최근 40주 최고가로 좌측 고점을 다시 잡는다.
판정 기준(오닐 『최고의 주식 최적의 타이밍』 기준, 수치는 프로젝트 규칙)
  깊이 12~33%(평평한 베이스 ≤15%), 50% 초과는 무효. 기간: 평평한 베이스 5주↑, 컵·더블바텀 7주↑.
  돌파 거래량: 돌파 주 거래량 ≥ 직전 10주 평균 × 1.4 (일봉 50일 평균 대용).
"""
import argparse, csv, json, sys, datetime as _dt

START_PULL, HANDLE_PULL, HANDLE_MAX, MAX_BASE, VOL_MULT = 0.08, 0.04, 0.15, 65, 1.4


def load(path):
    rows = []
    for x in csv.DictReader(open(path, encoding="utf-8-sig")):
        try:
            rows.append({"date": x["date"][:10], **{k: float(str(x[k]).replace(",", "")) for k in ("open", "high", "low", "close", "volume")}})
        except (KeyError, ValueError):
            continue
    rows.sort(key=lambda r: r["date"])
    merged = {}
    for r in rows:  # 같은 주(월요일 기준) 행 병합
        d = _dt.date.fromisoformat(r["date"]); wk = (d - _dt.timedelta(days=d.weekday())).isoformat()
        if wk not in merged: merged[wk] = dict(r, date=wk)
        else:
            m = merged[wk]; m["high"] = max(m["high"], r["high"]); m["low"] = min(m["low"], r["low"])
            m["close"] = r["close"]; m["volume"] += r["volume"]
    return list(merged.values())


def _ma(c, n):
    return [sum(c[i - n + 1:i + 1]) / n if i >= n - 1 else None for i in range(len(c))]


def _volx(R, t):
    prev = [x["volume"] for x in R[max(0, t - 10):t]]
    return R[t]["volume"] / (sum(prev) / len(prev)) if prev and sum(prev) > 0 else None


def _new_base(R, L, stage, prev_low):
    return {"L": L, "P": R[L]["high"], "low": R[L]["high"], "low_i": L, "rh": None, "handle": None,
            "stage": stage, "prev_low": prev_low}


def _double_bottom(R, b, t_end):
    """두 번째 저점(베이스 최저점)이 첫 저점을 0~5% 밑돌고, 가운데 고점이 첫 저점 +8% 이상이면 더블바텀. 가운데 고점 인덱스 반환."""
    lo_i = b["low_i"]; mid = (b["P"] + b["low"]) / 2
    if lo_i - b["L"] < 6: return None
    for A in range(b["L"] + 1, lo_i - 3):
        if not (R[lo_i]["low"] <= R[A]["low"] <= R[lo_i]["low"] * 1.05): continue
        if any(R[k]["low"] < R[A]["low"] for k in range(b["L"] + 1, A)): continue  # A는 그때까지의 최저점
        M = max(range(A + 1, lo_i), key=lambda k: R[k]["high"])
        if R[M]["high"] >= R[A]["low"] * 1.10 and mid <= R[M]["high"] < b["P"]:
            return M
    return None


def _pivot(R, b, t_end):
    if b["handle"]: return b["handle"]["high"], "핸들 고점"
    M = _double_bottom(R, b, t_end)
    if M is not None and (b["rh"] is None or R[b["rh"]]["high"] < b["P"]):
        return R[M]["high"], "더블바텀 가운데 고점"
    return b["P"], "좌측 고점"


def _update(R, b, t):
    r = R[t]; mid = (b["P"] + b["low"]) / 2
    if r["low"] < b["low"]:
        b["low"], b["low_i"], b["rh"], b["handle"] = r["low"], t, None, None
        return
    h = b["handle"]
    if h is None:
        if b["rh"] is None or r["high"] > R[b["rh"]]["high"]:
            b["rh"] = t; return
        rhh = R[b["rh"]]["high"]
        if rhh >= mid and rhh >= b["P"] * 0.85 and r["low"] <= rhh * (1 - HANDLE_PULL):
            b["handle"] = {"start": b["rh"], "high": rhh, "low": r["low"], "low_i": t}
            h = b["handle"]
        else:
            return
    else:
        if r["high"] > h["high"]: h["high"] = r["high"]
        if r["low"] < h["low"]: h["low"], h["low_i"] = r["low"], t
    if h["low"] < mid or h["low"] < h["high"] * (1 - HANDLE_MAX):  # 핸들 취소
        b["handle"], b["rh"] = None, None


def _start_base(R, peak, t, lv):
    """peak를 좌측 고점으로 새 베이스 시작. 단계: 마지막 유효 베이스 돌파 후 +20% 이상 올랐으면 +1, 아니면 같은 단계,
    새 베이스 저점이 마지막 유효 베이스 저점을 깨면 1단계."""
    if lv is None: stage, pl = 1, None
    else:
        stage = lv["stage"] + 1 if R[peak]["high"] / lv["pivot"] - 1 >= 0.20 else lv["stage"]; pl = lv["low"]
    b = _new_base(R, peak, stage, pl)
    for k in range(peak + 1, t + 1): _update(R, b, k)
    if pl is not None and b["low"] < pl: b["stage"] = 1
    return b


def evaluate(R, b, t_end, ma10, idx_close=None):
    """t_end(미포함)까지의 베이스 b를 평가해 유형·깊이·기간·체크리스트를 낸다."""
    P, low, L = b["P"], b["low"], b["L"]
    depth = (1 - low / P) * 100; weeks = t_end - L
    pv, pv_src = _pivot(R, b, t_end)
    seg = R[L:t_end]; vol_all = sum(x["volume"] for x in seg) / max(1, len(seg))
    last3 = R[max(L, t_end - 3):t_end]; vol3 = sum(x["volume"] for x in last3) / max(1, len(last3))
    dry = vol3 < vol_all * 0.7
    near_low = sum(1 for x in seg if x["low"] <= low * 1.05)
    h = b["handle"]; dbm = _double_bottom(R, b, t_end)
    if depth > 50: typ = "무효(깊이 50% 초과)"
    elif weeks < 5: typ = "형성 초기(5주 미만)"
    elif depth <= 15 and weeks >= 5: typ = "평평한 베이스"
    elif h: typ = "컵위드핸들"
    elif dbm is not None: typ = "더블바텀"
    else: typ = "컵(핸들 없음)"
    min_w = 5 if typ == "평평한 베이스" else 7
    pre = R[max(0, L - 26):L + 1]
    prior_up = (P / min(x["low"] for x in pre) - 1) * 100 if len(pre) >= 8 else None
    # 우측 거래량: 베이스 저점 이후 하락 주(거래량 평균↑) vs 상승 주(거래량 평균↑)
    up_w = dn_w = 0
    for k in range(max(b["low_i"], L + 1), t_end):
        if R[k]["volume"] >= vol_all:
            if R[k]["close"] >= R[k - 1]["close"]: up_w += 1
            else: dn_w += 1
    loose = sum(1 for k in range(L + 1, t_end) if abs(R[k]["close"] / R[k - 1]["close"] - 1) >= 0.10)
    rs_down = None
    if idx_close:
        a, z = idx_close.get(R[L]["date"]), idx_close.get(R[t_end - 1]["date"])
        if a and z: rs_down = (R[t_end - 1]["close"] / z) < (R[L]["close"] / a)
    res = {"left_date": R[L]["date"], "left_high": P, "low": low, "low_date": R[b["low_i"]]["date"],
           "depth_pct": round(depth, 1), "weeks": weeks, "type": typ, "stage": b["stage"],
           "pivot": pv, "pivot_src": pv_src, "dryup": dry, "vol_last3_ratio": round(vol3 / vol_all, 2) if vol_all else None,
           "u_shape": near_low >= 2, "prior_up_pct": None if prior_up is None else round(prior_up, 1),
           "min_weeks_ok": weeks >= min_w, "depth_ok": (depth <= 15) if typ == "평평한 베이스" else (12 <= depth <= 33),
           "handle": None, "rs_line_down": rs_down, "updown_vol_weeks": [up_w, dn_w], "loose_weeks": loose}
    if h:
        hw = t_end - h["start"]; hd = (1 - h["low"] / h["high"]) * 100
        hseg = R[h["start"]:t_end]; hvol = sum(x["volume"] for x in hseg) / len(hseg)
        lows = [x["low"] for x in R[h["low_i"]:t_end]]
        wedge = len(hseg) >= 3 and all(hseg[i]["low"] > hseg[i - 1]["low"] for i in range(1, len(hseg)))
        res["handle"] = {"start": R[h["start"]]["date"], "weeks": hw, "depth_pct": round(hd, 1),
                         "upper_half": h["low"] > (P + low) / 2, "above_ma10": ma10[h["low_i"]] is not None and h["low"] >= ma10[h["low_i"]],
                         "vol_down": hvol < vol_all, "wedging": wedge}
    return res


def checklist(ev, volx=None):
    """컵위드핸들 필수 10 / 감점 8 (초안: 사용자 원문 확인 전). 값: True/False/None(확인 불가)."""
    h = ev["handle"] or {}
    must = [
        ("베이스 전 +30% 이상 상승", None if ev["prior_up_pct"] is None else ev["prior_up_pct"] >= 30),
        ("컵 깊이 12~33%", 12 <= ev["depth_pct"] <= 33),
        ("기간 7주 이상", ev["weeks"] >= 7),
        ("U자 바닥(저점 +5% 안 2주 이상)", ev["u_shape"]),
        ("핸들 1주 이상", bool(h) and h["weeks"] >= 1),
        ("핸들 깊이 12% 이내", bool(h) and h["depth_pct"] <= 12),
        ("핸들이 컵 상단 절반", bool(h) and h["upper_half"]),
        ("핸들 저점이 10주선 위", bool(h) and h["above_ma10"]),
        ("핸들 구간 거래량 감소", bool(h) and h["vol_down"]),
        ("돌파 거래량 1.4배 이상", None if volx is None else volx >= VOL_MULT),
    ]
    minus = [
        ("핸들이 위로 기울어짐", bool(h) and h["wedging"]),
        ("핸들 저점이 컵 하단 절반", bool(h) and not h["upper_half"]),
        ("V자 컵", not ev["u_shape"]),
        ("깊이 33% 초과", ev["depth_pct"] > 33),
        ("3단계 이상 베이스", ev["stage"] >= 3),
        ("우측 대량 하락 주 > 대량 상승 주", ev["updown_vol_weeks"][1] > ev["updown_vol_weeks"][0]),
        ("넓고 느슨함(주간 ±10% 3회 이상)", ev["loose_weeks"] >= 3),
        ("RS선 하락(베이스 기간)", ev["rs_line_down"]),
    ]
    return must, minus


def analyze(R, idx_close=None):
    c = [r["close"] for r in R]; ma10 = _ma(c, 10)
    n = len(R); state, peak, b, post = "trend", 0, None, None
    events, lv, fails = [], None, []  # lv: 마지막 유효 베이스(단계 계산용)
    for t in range(n):
        r = R[t]
        if state == "trend":
            if r["high"] >= R[peak]["high"]: peak = t; continue
            if r["low"] <= R[peak]["high"] * (1 - START_PULL):
                b = _start_base(R, peak, t, lv); state = "base"
            continue
        if state == "base":
            if t - b["L"] > MAX_BASE:  # 너무 긴 베이스 → 좌측 고점 재설정
                L2 = max(range(t - 40, t), key=lambda k: R[k]["high"])
                nb = _new_base(R, L2, b["stage"], b["prev_low"])
                for k in range(L2 + 1, t): _update(R, nb, k)
                b = nb
            pv, src = _pivot(R, b, t)
            if t > b["L"] + 1 and r["close"] > pv:
                ev = evaluate(R, b, t, ma10, idx_close); vx = _volx(R, t)
                must, minus = checklist(ev, vx)
                valid = not ev["type"].startswith("무효") and ev["min_weeks_ok"]
                e = {"i": t, "date": r["date"], "pivot": pv, "pivot_src": src, "close": r["close"], "volx": vx,
                     "vol_ok": vx is not None and vx >= VOL_MULT, "valid_base": valid, "base": ev,
                     "chase": r["close"] > pv * 1.05, "must": must, "minus": minus}
                e["buy"] = valid and e["vol_ok"]
                events.append(e)
                post = {"pivot": pv, "stage": b["stage"], "base_low": b["low"], "base": b, "event": e}
                if valid: lv = {"pivot": pv, "stage": b["stage"], "low": b["low"]}
                state, peak = "post", t
                continue
            if t > b["L"] + 1 and r["high"] > pv: fails.append(r["date"])  # 장중 돌파 후 종가 실패
            _update(R, b, t)
            if b["prev_low"] is not None and b["low"] < b["prev_low"]: b["stage"] = 1
            continue
        if state == "post":
            if r["low"] <= post["pivot"] * 0.92:  # 돌파 실패 → 같은 베이스로 복귀
                b = post["base"]; state = "base"
                for k in range(post["event"]["i"], t + 1): _update(R, b, k)
                continue
            if r["high"] >= R[peak]["high"]: peak = t; continue
            if r["low"] <= R[peak]["high"] * (1 - START_PULL):
                b = _start_base(R, peak, t, lv); state = "base"
    # 현재 상태
    last = R[-1]; cur = {"date": last["date"], "close": last["close"], "ma10": ma10[-1]}
    if state == "base":
        ev = evaluate(R, b, n, ma10, idx_close); pv = ev["pivot"]; mid = (b["P"] + b["low"]) / 2
        g = (last["close"] / pv - 1) * 100
        if ev["type"].startswith("무효"): st = "무효"
        elif last["close"] >= pv * 0.95: st = "피벗 대기"
        elif b["handle"]: st = "핸들 형성"
        elif last["close"] >= mid: st = "우측 진행"
        else: st = "베이스 형성 중"
        if st not in ("무효",) and not ev["min_weeks_ok"]: st += "(기간 미달)"
        must, minus = checklist(ev, None)
        cur.update({"status": st, "pivot": pv, "pivot_src": ev["pivot_src"], "dist_pct": round(g, 1), "base": ev,
                    "must": must, "minus": minus})
    elif state == "post":
        e = post["event"]; pv = post["pivot"]; g = (last["close"] / pv - 1) * 100
        if last["close"] < pv: st = "돌파 후 피벗 아래 재진입(경고)"
        elif g > 5: st = "돌파(추격 구간 — 추격 금지)"
        else: st = "돌파(매수 범위)"
        cur.update({"status": st, "pivot": pv, "pivot_src": e["pivot_src"], "dist_pct": round(g, 1), "base": e["base"],
                    "breakout": e["date"], "must": e["must"], "minus": e["minus"]})
    else:
        cur.update({"status": "신고가 진행(베이스 없음)", "pivot": None, "dist_pct": None})
    return {"events": events, "current": cur, "ma10": ma10, "intraweek_fails": len(fails), "intraweek_fail_dates": fails}


def _fmt_cl(must, minus):
    f = lambda v: "확인불가" if v is None else ("○" if v else "✕")
    m_ok = sum(1 for _, v in must if v); p = sum(1 for _, v in minus if v)
    lines = [f"  필수 {m_ok}/10 충족 · 감점 {p}/8"]
    lines += [f"    필수 {i+1:>2} {f(v)} {k}" for i, (k, v) in enumerate(must)]
    lines += [f"    감점 {i+1:>2} {f(v) if v is not None else '확인불가'} {k}" for i, (k, v) in enumerate(minus)]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("csv"); ap.add_argument("--index"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    R = load(a.csv)
    ic = {r["date"]: r["close"] for r in load(a.index)} if a.index else None
    res = analyze(R, ic)
    if a.json:
        res.pop("ma10"); print(json.dumps(res, ensure_ascii=False, indent=1, default=str)); return
    for e in res["events"]:
        bs = e["base"]
        print(f"돌파 {e['date']} 피벗 {e['pivot']:,.2f}({e['pivot_src']}) 종가 {e['close']:,.2f} 거래량 {e['volx']:.1f}배 "
              f"| {bs['type']} {bs['stage']}단계 깊이 {bs['depth_pct']}% {bs['weeks']}주 → "
              + ("B(매수)" if e["buy"] else "매수 아님(" + ("베이스 무효/기간 미달" if not e["valid_base"] else "거래량 미달") + ")"))
    c = res["current"]
    print(f"\n현재 {c['date']} 종가 {c['close']:,.2f}: {c['status']}")
    if c.get("pivot"):
        bs = c["base"]
        print(f"  피벗 {c['pivot']:,.2f}({c['pivot_src']}), 거리 {c['dist_pct']:+.1f}%, 매수범위 상단 {c['pivot']*1.05:,.2f}")
        print(f"  베이스: {bs['type']}, {bs['stage']}단계, 깊이 {bs['depth_pct']}%, {bs['weeks']}주 (좌측 고점 {bs['left_date']} {bs['left_high']:,.2f}, 저점 {bs['low_date']} {bs['low']:,.2f})")
        print(f"  우측 거래량 마름: {'○' if bs['dryup'] else '✕'} (최근 3주/베이스 평균 {bs['vol_last3_ratio']}배)")
        if bs["handle"]: print(f"  핸들: {bs['handle']}")
        print(_fmt_cl(c["must"], c["minus"]))


if __name__ == "__main__":
    main()
