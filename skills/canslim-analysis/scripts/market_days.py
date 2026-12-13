#!/usr/bin/env python3
"""Count distribution days and detect a follow-through day (FTD) from daily index data.

Usage: python3 market_days.py prices.csv [--window 25] [--ftd-min 1.25]
prices.csv columns: date,close,volume   (any date order; oldest->newest is inferred by sorting)
Use an index or its ETF proxy (SPY = S&P500, QQQ = Nasdaq-100; for KOSPI use KODEX 200 etc.).

Market state (project rule, not IBD's official call; worst index decides):
- 확인된 상승: FTD (or index within 3% of high) + distribution days <= 4 + close above 50-day MA
- 조정: distribution days >= 6, or (no FTD / rally failed) and close below 50-day MA
- 상승 압력: everything else. Without 50 sessions the state can't be '확인된 상승'.
Feed >= 60 sessions so the 50-day MA exists.

Rules (O'Neil / IBD):
- Distribution day: close down >= 0.2% on volume higher than the previous session.
  Counted within the last `window` sessions (default 25). A distribution day expires early if the
  index later closes >= 5% above that day's close.
- Rally attempt: starts on the first up close after the lowest close of the recent correction
  (lowest close in the last 40 sessions). The attempt fails if the index closes below that low.
- Follow-through day: rally day 4 or later, close up >= ftd-min % on higher volume than the previous session.
"""
import csv, sys, argparse
from datetime import datetime

def parse_date(s):
    for f in ("%Y-%m-%d", "%b %d, %Y", "%m/%d/%Y"):
        try: return datetime.strptime(s.strip(), f)
        except ValueError: pass
    raise ValueError(s)

def load_csv(path):
    rows = []
    for r in csv.DictReader(open(path, encoding="utf-8")):
        rows.append((parse_date(r["date"]), float(r["close"]), float(str(r["volume"]).replace(",", ""))))
    rows.sort()
    return rows

def analyze(path, window=25, ftd_min=1.25):
    """Return dict: dist_active, dist_list, low_date, ftd (date,chg,day) or None, failed, rally_day, drawdown_pct, last_date."""
    rows = load_csv(path); n = len(rows)
    chg = [None] + [(rows[i][1] / rows[i-1][1] - 1) * 100 for i in range(1, n)]
    dist = []
    for i in range(max(1, n - window), n):
        if chg[i] <= -0.2 and rows[i][2] > rows[i-1][2]:
            expired = any(rows[j][1] >= rows[i][1] * 1.05 for j in range(i + 1, n))
            dist.append((rows[i][0].date().isoformat(), round(chg[i], 2), expired))
    lb = max(0, n - 40)
    low_i = min(range(lb, n), key=lambda i: rows[i][1])
    day = 0; ftd = None; failed = False
    for i in range(low_i + 1, n):
        if rows[i][1] < rows[low_i][1]: failed = True; break
        if day == 0 and chg[i] > 0: day = 1
        elif day >= 1: day += 1
        if day >= 4 and chg[i] >= ftd_min and rows[i][2] > rows[i-1][2]:
            ftd = (rows[i][0].date().isoformat(), round(chg[i], 2), day); break
    hi = max(r[1] for r in rows[lb:])
    ma50 = sum(r[1] for r in rows[-50:]) / 50 if n >= 50 else None
    return {"ma50": ma50, "above_ma50": None if ma50 is None else rows[-1][1] > ma50,
            "ma50_gap_pct": None if ma50 is None else round((rows[-1][1] / ma50 - 1) * 100, 1),
            "dist_active": sum(1 for d in dist if not d[2]), "dist_list": dist,
            "low_date": rows[low_i][0].date().isoformat(), "ftd": ftd, "failed": failed, "rally_day": day,
            "drawdown_pct": round((rows[-1][1] / hi - 1) * 100, 1), "last_date": rows[-1][0].date().isoformat(),
            "sessions": n}

def market_state(an):
    """지수별 analyze 결과 dict → (상태, 근거). 프로젝트 규칙(IBD 공식 판정 아님). 가장 나쁜 지수가 기준."""
    def one(a):
        ftd_ok = bool(a["ftd"]) or a["drawdown_pct"] > -3
        if a["above_ma50"] is None:
            return "상승 압력" if ftd_ok and a["dist_active"] <= 4 else "조정"
        if ftd_ok and a["dist_active"] <= 4 and a["above_ma50"]: return "확인된 상승"
        if a["dist_active"] >= 6 or ((not ftd_ok or a["failed"]) and not a["above_ma50"]): return "조정"
        return "상승 압력"
    order = {"확인된 상승": 0, "상승 압력": 1, "조정": 2}
    per = {k: one(a) for k, a in an.items()}
    worst = max(per.values(), key=lambda v: order[v])
    why = "; ".join(
        f"{k} {per[k]}: " + (f"FTD {a['ftd'][0]}" if a['ftd'] else (f"고점 {a['drawdown_pct']:+.1f}%(FTD 불필요)" if a['drawdown_pct'] > -3 else "FTD 없음")) + f", 분산일 {a['dist_active']}회, "
        + ("50일선 확인 불가(60거래일 미만)" if a["ma50"] is None else f"50일선 {a['ma50_gap_pct']:+.1f}%")
        for k, a in an.items())
    return worst, why

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv"); ap.add_argument("--window", type=int, default=25)
    ap.add_argument("--ftd-min", type=float, default=1.25)
    a = ap.parse_args()
    rows = []
    for r in csv.DictReader(open(a.csv, encoding="utf-8")):
        rows.append((parse_date(r["date"]), float(r["close"]), float(str(r["volume"]).replace(",", ""))))
    rows.sort()
    n = len(rows)
    chg = [None] + [(rows[i][1] / rows[i-1][1] - 1) * 100 for i in range(1, n)]
    # distribution days
    start = max(1, n - a.window)
    dist = []
    for i in range(start, n):
        if chg[i] <= -0.2 and rows[i][2] > rows[i-1][2]:
            expired = any(rows[j][1] >= rows[i][1] * 1.05 for j in range(i + 1, n))
            dist.append((rows[i][0].date(), round(chg[i], 2), expired))
    active = [d for d in dist if not d[2]]
    print(f"Distribution days in last {a.window} sessions: {len(active)} active "
          f"({len(dist)} total, {len(dist)-len(active)} expired by +5% rally)")
    for d, c, e in dist:
        print(f"  {d}  {c:+.2f}%{'  (expired)' if e else ''}")
    # follow-through day
    lb = max(0, n - 40)
    low_i = min(range(lb, n), key=lambda i: rows[i][1])
    print(f"\nCorrection low (last 40 sessions): {rows[low_i][0].date()} close {rows[low_i][1]:.2f}")
    day = 0; ftd = None; failed = False
    for i in range(low_i + 1, n):
        if rows[i][1] < rows[low_i][1]: failed = True; break
        if day == 0 and chg[i] > 0: day = 1
        elif day >= 1: day += 1
        if day >= 4 and chg[i] >= a.ftd_min and rows[i][2] > rows[i-1][2]:
            ftd = (rows[i][0].date(), round(chg[i], 2), day); break
    if failed: print("Rally attempt failed (undercut the low).")
    elif ftd: print(f"Follow-through day: {ftd[0]} ({ftd[1]:+.2f}%, rally day {ftd[2]})")
    else: print(f"No follow-through day yet (rally day count {day}).")
    hi = max(r[1] for r in rows[lb:]); last = rows[-1][1]
    print(f"Last close {last:.2f} = {(last/hi-1)*100:+.1f}% from 40-session high {hi:.2f}")
    a50 = analyze(a.csv, a.window, a.ftd_min)
    print("50-day MA: " + ("n/a (<50 sessions)" if a50["ma50"] is None else f"{a50['ma50']:.2f} (last close {a50['ma50_gap_pct']:+.1f}%)"))
    st, why = market_state({"index": a50}); print(f"Market state (project rule): {st} — {why}")

if __name__ == "__main__":
    main()
