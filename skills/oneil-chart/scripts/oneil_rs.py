#!/usr/bin/env python3
"""상대강도(RS): 지수 대비 RS선과 가중 RS 점수, (유니버스가 있으면) RS 백분위. oneil-chart·canslim-analysis 공용 — 두 곳을 함께 고친다.

사용: python3 oneil_rs.py stock_weekly.csv index_weekly.csv [--universe universe.csv]
  주봉 CSV 열: date,open,high,low,close,volume (oneil_base.load 형식, 최소 53주)
  universe.csv: build_rs_universe.py 출력(ticker,name,score,date). 사용자 PC에서 만든다. 종목 기준일과 주가 다른 행은 뺀다.

정의
  가중 RS 점수 = 0.4×13주 수익률 + 0.2×26주 + 0.2×39주 + 0.2×52주 (%, IBD 공개 근사식: 최근 분기 2배 가중)
  지수 대비 점수 = 종목 점수 - 지수 점수 (%p)
  RS선 = 종목 종가 / 지수 종가. RS선 신고가 = 이번 주 RS선 ≥ 직전 52주 RS선 최고치
  RS선 선행 신고가 = RS선은 신고가인데 주가는 52주 고가 -5% 밖(오닐: 강한 신호)
  RS 백분위 = 유니버스 점수 중 이 종목 점수보다 낮은 비율(1~99). 유니버스가 없으면 '확인 불가'.
주의: IBD RS Rating은 전 종목 백분위다. 지수 대비 점수만으로는 백분위를 알 수 없다.
"""
import argparse, csv, json, os, sys, datetime as _dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oneil_base

W = ((13, 0.4), (26, 0.2), (39, 0.2), (52, 0.2))


def weighted_score(closes):
    """closes: 오래된→최신 주봉 종가. 53개 이상 필요."""
    if len(closes) < 53: return None
    return sum(w * (closes[-1] / closes[-1 - n] - 1) * 100 for n, w in W)


def compute(R, I, universe=None):
    """R: 종목 주봉 rows, I: 지수 주봉 rows (oneil_base.load). 공통 날짜로 맞춘다."""
    ic = {r["date"]: r["close"] for r in I}
    rows = [r for r in R if r["date"] in ic]
    if len(rows) < 53:
        return {"ok": False, "why": f"공통 주봉 {len(rows)}주(53주 미만)"}
    sc = [r["close"] for r in rows]; ix = [ic[r["date"]] for r in rows]
    s_stock, s_idx = weighted_score(sc), weighted_score(ix)
    line = [a / b for a, b in zip(sc, ix)]
    prior = line[-53:-1]; hi = max(prior)
    rs_new_high = line[-1] >= hi
    price_hi52 = max(r["high"] for r in rows[-52:])
    near_price_high = rows[-1]["close"] >= price_hi52 * 0.95
    recent_hi = any(line[k] >= max(line[max(0, k - 52):k]) for k in range(len(line) - 4, len(line)))  # 최근 4주 내 RS선 신고가
    res = {"ok": True, "date": rows[-1]["date"], "score": round(s_stock, 1), "index_score": round(s_idx, 1),
           "rel": round(s_stock - s_idx, 1),
           "rets": {f"{n}주": round((sc[-1] / sc[-1 - n] - 1) * 100, 1) for n, _ in W},
           "rs_line_pct_of_high": round((line[-1] / hi - 1) * 100, 1),
           "rs_new_high": rs_new_high, "rs_new_high_4w": recent_hi,
           "rs_leads_price": rs_new_high and not near_price_high,
           "percentile": None, "universe_n": 0}
    if universe:
        d0 = _dt.date.fromisoformat(rows[-1]["date"])
        def same_week(x):  # 기준일이 6일 넘게 다른 종목은 뺀다(날짜 없으면 포함)
            try: return x is None or abs((_dt.date.fromisoformat(x[:10]) - d0).days) <= 6 + 4
            except ValueError: return True
        vals = [v for v, dd in universe if v is not None and same_week(dd)]
        res["universe_dropped"] = len(universe) - len(vals)
        if vals:
            below = sum(1 for v in vals if v < s_stock)
            res["percentile"] = max(1, min(99, round(below / len(vals) * 100)))
            res["universe_n"] = len(vals)
    return res


def load_universe(path):
    """build_rs_universe.py 출력(ticker,name,score,date) → [(score, date)]"""
    out = []
    for x in csv.DictReader(open(path, encoding="utf-8-sig")):
        try: out.append((float(x["score"]), x.get("date") or None))
        except (KeyError, ValueError): pass
    return out


def summary(r):
    if not r["ok"]: return f"RS 계산 불가: {r['why']}"
    pct = (f"RS 백분위 {r['percentile']} (유니버스 {r['universe_n']}종목)" if r["percentile"] is not None else
           "RS 백분위 확인 불가(유니버스 기준일이 10일 넘게 다름 → PC에서 유니버스 갱신)" if r.get("universe_dropped") else
           "RS 백분위 확인 불가(유니버스 없음)")
    return (f"{r['date']} 가중 RS 점수 {r['score']:+.1f}% vs 지수 {r['index_score']:+.1f}% → 지수 대비 {r['rel']:+.1f}%p · {pct}\n"
            f"  RS선: 52주 최고치 대비 {r['rs_line_pct_of_high']:+.1f}%, 신고가 {'○' if r['rs_new_high'] else '✕'}"
            f"(최근 4주 내 {'○' if r['rs_new_high_4w'] else '✕'}), 주가보다 먼저 신고가 {'○' if r['rs_leads_price'] else '✕'}\n"
            f"  기간 수익률: " + ", ".join(f"{k} {v:+.1f}%" for k, v in r["rets"].items()))


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("stock"); ap.add_argument("index")
    ap.add_argument("--universe"); ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = compute(oneil_base.load(a.stock), oneil_base.load(a.index), load_universe(a.universe) if a.universe else None)
    print(json.dumps(r, ensure_ascii=False) if a.json else summary(r))


if __name__ == "__main__":
    main()
