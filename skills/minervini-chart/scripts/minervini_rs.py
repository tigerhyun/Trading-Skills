#!/usr/bin/env python3
"""미너비니 트렌드 템플릿 8번(RS 순위)용 상대강도. 이 스킬 전용 파일(다른 스킬과 공유하지 않음).

RS 점수 = 0.4×63거래일 + 0.2×126 + 0.2×189 + 0.2×252 수익률(%) — IBD RS Rating 공개 근사식(미너비니는 IBD RS 순위를 인용).
RS 백분위 = 유니버스(assets/rs_universe_*.csv의 score 열: 같은 식을 주봉으로 계산한 값) 중 이 종목보다 낮은 비율(1~99).
  유니버스 기준일(date 열)이 종목 기준일과 10일 넘게 다르면 '확인 불가'.
RS선(종목/지수)은 지수 일봉이 있을 때만 그린다. 백분위는 지수 없이도 계산한다.
"""
import csv, datetime as _dt

W = ((63, 0.4), (126, 0.2), (189, 0.2), (252, 0.2))
WW = ((13, 0.4), (26, 0.2), (39, 0.2), (52, 0.2))  # 주봉 모드


def score(closes, weekly=False):
    w = WW if weekly else W
    need = w[-1][0] + 1
    if len(closes) < need: return None
    return sum(k * (closes[-1] / closes[-1 - n] - 1) * 100 for n, k in w)


def load_universe(path):
    out = []
    for x in csv.DictReader(open(path, encoding="utf-8-sig")):
        try: out.append((float(x["score"]), (x.get("date") or "")[:10] or None))
        except (KeyError, ValueError): pass
    return out


def compute(R, I=None, universe=None, weekly=False):
    c = [r["close"] for r in R]
    s = score(c, weekly)
    res = {"ok": s is not None, "date": R[-1]["date"], "score": None if s is None else round(s, 1),
           "percentile": None, "universe_n": 0, "why": None, "rel": None, "line_hi": None}
    if s is None:
        res["why"] = f"{'53주' if weekly else '253거래일'} 미만 → RS 점수 계산 불가"; return res
    if universe:
        d0 = _dt.date.fromisoformat(R[-1]["date"])
        if weekly: d0 += _dt.timedelta(days=4)  # 주봉 라벨(월요일) → 그 주 금요일
        def fresh(d):
            try: return d is None or abs((_dt.date.fromisoformat(d) - d0).days) <= 10
            except ValueError: return True
        vals = [v for v, d in universe if fresh(d)]
        if vals:
            res["percentile"] = max(1, min(99, round(sum(1 for v in vals if v < s) / len(vals) * 100)))
            res["universe_n"] = len(vals)
        else:
            res["why"] = "유니버스 기준일이 10일 넘게 다름 → PC에서 유니버스 갱신"
    else:
        res["why"] = "유니버스 없음"
    if I:
        ic = {r["date"]: r["close"] for r in I}
        rows = [r for r in R if r["date"] in ic]
        si = score([ic[r["date"]] for r in rows], weekly)
        if si is not None: res["rel"] = round(s - si, 1)
        line = [r["close"] / ic[r["date"]] for r in rows]
        n = 52 if weekly else 252
        if len(line) > 20:
            hi = max(line[-n - 1:-1]) if len(line) > 1 else line[-1]
            res["line_hi"] = round((line[-1] / hi - 1) * 100, 1)
    return res


def summary(r):
    if not r["ok"]: return r["why"]
    p = f"RS 백분위 {r['percentile']} (유니버스 {r['universe_n']}종목)" if r["percentile"] is not None else f"RS 백분위 확인 불가({r['why']})"
    x = f"RS 점수 {r['score']:+.1f}% · {p}"
    if r["rel"] is not None: x += f" · 지수 대비 {r['rel']:+.1f}%p"
    if r["line_hi"] is not None: x += f" · RS선 52주 최고 대비 {r['line_hi']:+.1f}%"
    return x
