#!/usr/bin/env python3
"""섹터(업종) 판정: 주도섹터 / 부분 / 비주도. 프로젝트 규칙(IBD 197업종 순위가 아니라 유니버스로 계산한 근사치).

사용: python3 oneil_sector.py rs_universe.csv TICKER [--level industry|sector] [--min 3]
  rs_universe.csv: build_rs_universe.py 출력(ticker,name,sector,industry,score,date,pct_from_high,new_high_2w)

규칙
  업종 강도 = 업종 소속 종목 가중 RS 점수의 중앙값(소수 종목이 순위를 흔들지 않게 평균 대신 중앙값)
  업종 순위 = 소속 종목이 --min(기본 3)개 이상인 업종 중 순위. 상위 20% 이내면 ① 충족
  업종 내 52주 신고가 종목 수 = 최근 10거래일 안에 52주 신고가를 낸 종목 수. 2개 이상이면 ② 충족
  ①② 모두 = 주도섹터, 하나 = 부분, 없음 = 비주도
  세부 업종(industry) 종목이 --min 미만이면 상위 섹터(sector)로 올려서 판정하고 그렇게 표시한다.
외부 수치로 판정할 때(finviz Groups, 네이버 업종 등): judge(rank, of, new_highs) 를 쓴다.
"""
import argparse, csv, statistics, sys

TOP_PCT, MIN_NH = 20, 2


def judge(rank, of, new_highs):
    """순위·업종 수·신고가 수 → (판정, ①충족, ②충족). 값이 None이면 해당 조건은 확인 불가."""
    c1 = None if rank is None or not of else rank <= max(1, round(of * TOP_PCT / 100))
    c2 = None if new_highs is None else new_highs >= MIN_NH
    if c1 is None and c2 is None: return "확인 불가", c1, c2
    hits = sum(1 for c in (c1, c2) if c)
    if c1 is None or c2 is None:  # 하나만 확인되면 최대 '부분'
        return ("부분" if hits else "비주도") + "(일부 확인 불가)", c1, c2
    return {2: "주도섹터", 1: "부분", 0: "비주도"}[hits], c1, c2


def load(path):
    rows = []
    for x in csv.DictReader(open(path, encoding="utf-8-sig")):
        try: sc = float(x["score"])
        except (KeyError, ValueError): continue
        nh = x.get("new_high_2w")
        rows.append({"ticker": x["ticker"].strip(), "name": x.get("name", ""), "sector": (x.get("sector") or "").strip(),
                     "industry": (x.get("industry") or "").strip(), "score": sc,
                     "new_high": None if nh in (None, "") else nh.strip() in ("1", "True", "true")})
    return rows


def universe_date(path):
    """유니버스 기준일(가장 많은 행의 date). 없으면 None."""
    from collections import Counter
    c = Counter((x.get("date") or "")[:10] for x in csv.DictReader(open(path, encoding="utf-8-sig")))
    c.pop("", None)
    return c.most_common(1)[0][0] if c else None


def norm_ticker(t):
    """Yahoo식 한국 티커(005930.KS, 035720.KQ)를 유니버스 형식(005930)으로."""
    t = str(t).strip()
    return t.split(".")[0] if t.upper().endswith((".KS", ".KQ")) else t


def analyze(rows, ticker, level="industry", min_n=3):
    ticker = norm_ticker(ticker)
    me = next((r for r in rows if r["ticker"] == ticker), None)
    if me is None: return {"ok": False, "why": f"유니버스에 {ticker} 없음"}
    for lv in ((level, "sector") if level == "industry" else ("sector",)):
        key = me[lv]
        if not key: continue
        groups = {}
        for r in rows:
            if r[lv]: groups.setdefault(r[lv], []).append(r)
        if len(groups.get(key, [])) < min_n: continue
        elig = {g: v for g, v in groups.items() if len(v) >= min_n}
        med = {g: statistics.median(x["score"] for x in v) for g, v in elig.items()}
        order = sorted(med, key=lambda g: -med[g]); rank = order.index(key) + 1
        mem = elig[key]
        nh_known = [x for x in mem if x["new_high"] is not None]
        nh = sum(1 for x in nh_known if x["new_high"]) if nh_known else None
        verdict, c1, c2 = judge(rank, len(order), nh)
        top = sorted(mem, key=lambda x: -x["score"])
        return {"ok": True, "level": "세부 업종" if lv == "industry" else "섹터", "group": key, "rank": rank, "of": len(order),
                "median_score": round(med[key], 1), "members": len(mem), "new_highs": nh,
                "new_high_names": [x["name"] or x["ticker"] for x in mem if x["new_high"]][:8],
                "stock_rank_in_group": [x["ticker"] for x in top].index(ticker) + 1,
                "leaders": [(x["name"] or x["ticker"], round(x["score"], 1)) for x in top[:3]],
                "verdict": verdict, "c1": c1, "c2": c2}
    return {"ok": False, "why": f"{ticker}의 업종 정보가 없거나 업종 종목 수가 {min_n}개 미만"}


def summary(r):
    if not r["ok"]: return f"섹터 판정 확인 불가: {r['why']}"
    f = lambda c: "확인불가" if c is None else ("○" if c else "✕")
    return (f"{r['verdict']} — {r['level']} '{r['group']}' 강도 {r['rank']}위/{r['of']}개(중앙값 {r['median_score']:+.1f}%, 상위 20% {f(r['c1'])}), "
            f"52주 신고가 {r['new_highs'] if r['new_highs'] is not None else '확인불가'}개/{r['members']}종목(2개↑ {f(r['c2'])}), "
            f"업종 내 RS {r['stock_rank_in_group']}위, 상위: " + ", ".join(f"{n} {s:+.0f}%" for n, s in r["leaders"]))


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("universe"); ap.add_argument("ticker")
    ap.add_argument("--level", default="industry", choices=("industry", "sector")); ap.add_argument("--min", type=int, default=3)
    a = ap.parse_args()
    print(summary(analyze(load(a.universe), a.ticker, a.level, a.min)))


if __name__ == "__main__":
    main()
