#!/usr/bin/env python3
"""한국 종목 투자자별 일별 순매수(수량) → I1·I2 판정용 합계.

입력: 신한투자증권 '매경 증권센터 종목별동향' 페이지
  https://open.shinhansec.com/goodicyber/mk/1206.jsp?code=<6자리 코드>
를 WebFetch로 읽어 표의 데이터 행을 원문 그대로 저장한 텍스트 파일.
한 행 = 날짜 + 숫자 10개, 열 순서(페이지 헤더 기준):
  개인, 외국인계, 기관계, 증권, 투신, 은행, 종금, 보험, 기금, 기타
'기금'은 KRX 분류의 '연기금 등'으로 보고 연기금으로 쓴다(페이지에 명시는 없음).
사모펀드 열은 없다(기관계 - 하위 합계로 남는 값). 단위는 주(수량)이고 금액이 아니다.
페이지는 최근 약 44거래일만 보여 준다.

검증: 개인+외국인+기관+기타는 거의 0이 되어야 한다. 합이 4개 절댓값 합의 2%를 넘는 행은
WebFetch 전사 오류로 보고 버린다(버린 행 수를 출력).

단독 실행: python3 inst_flow.py flow.txt [--asof YYYY-MM-DD] [--days 20]
"""
import datetime as _dt
import re
import sys

COLS = ["indiv", "foreign", "inst", "sec", "invtrust", "bank", "merchant", "insur", "pension", "etc"]
ROW = re.compile(r"(\d{4})[/.-](\d{1,2})[/.-](\d{1,2})((?:\s+[-+]?[\d,]+){10})\s*$")
MAX_GAP_DAYS = 10   # 수급 마지막 날짜가 분석 기준일보다 10일 넘게 오래되면 확인 불가
MIN_ROWS = 15       # 창(기본 20거래일)에 이 행 수보다 적으면 확인 불가


def parse(path):
    rows, bad = {}, 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = ROW.search(line.strip())
            if not m:
                continue
            d = _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            vals = [int(x.replace(",", "")) for x in m.group(4).split()]
            r = dict(zip(COLS, vals))
            core = [r["indiv"], r["foreign"], r["inst"], r["etc"]]
            gross = sum(abs(v) for v in core)
            if gross and abs(sum(core)) > 0.02 * gross:
                bad += 1
                continue
            r["date"] = d
            rows[d] = r
    out = sorted(rows.values(), key=lambda r: r["date"], reverse=True)  # 최신 순
    return out, bad


def summarize(rows, asof=None, days=20, bad=0):
    """asof: date 또는 'YYYY-MM-DD'. 없으면 오늘. 반환 dict(ok=False면 why에 사유)."""
    if isinstance(asof, str):
        asof = _dt.date.fromisoformat(asof[:10])
    asof = asof or _dt.date.today()
    use = [r for r in rows if r["date"] <= asof]
    res = {"ok": False, "asof": asof.isoformat(), "bad_rows": bad, "rows_total": len(rows)}
    if not use:
        res["why"] = f"수급 확인 불가: 기준일 {asof} 이전 행 없음(페이지는 최근 약 44거래일만 제공)"
        return res
    last = use[0]["date"]
    gap = (asof - last).days
    if gap > MAX_GAP_DAYS:
        res["why"] = f"수급 확인 불가: 마지막 수급일 {last}이 기준일 {asof}보다 {gap}일 오래됨(캐시 사본 의심)"
        return res
    win = use[:days]
    if len(win) < MIN_ROWS:
        res["why"] = f"수급 확인 불가: {days}거래일 창에 {len(win)}행뿐(과거 시점이거나 전사 오류 행 {bad}개 제외)"
        return res
    s = {k: sum(r[k] for r in win) for k in COLS}
    s5 = {k: sum(r[k] for r in use[:5]) for k in ("inst", "foreign", "pension")}
    res.update(ok=True, last=last.isoformat(), first=win[-1]["date"].isoformat(), n=len(win), days=days,
               inst=s["inst"], foreign=s["foreign"], pension=s["pension"], inst_foreign=s["inst"] + s["foreign"],
               pension_pos_days=sum(1 for r in win if r["pension"] > 0),
               inst5=s5["inst"], foreign5=s5["foreign"], pension5=s5["pension"],
               all_n=len(use), all_inst_foreign=sum(r["inst"] + r["foreign"] for r in use),
               all_pension=sum(r["pension"] for r in use))
    return res


def summary(r):
    if not r.get("ok"):
        return r["why"]
    t = (f"{r['first']}~{r['last']} {r['n']}거래일 순매수(주): 기관 {r['inst']:+,} · 외국인 {r['foreign']:+,} "
         f"· 합계 {r['inst_foreign']:+,} · 연기금 {r['pension']:+,}(순매수일 {r['pension_pos_days']}/{r['n']}) "
         f"| 최근 5일 기관 {r['inst5']:+,} 외국인 {r['foreign5']:+,} 연기금 {r['pension5']:+,} "
         f"| 전체 {r['all_n']}거래일 기관+외국인 {r['all_inst_foreign']:+,} 연기금 {r['all_pension']:+,}")
    if r.get("bad_rows"):
        t += f" | 전사 오류 의심 행 {r['bad_rows']}개 제외"
    return t


def load(path, asof=None, days=20):
    rows, bad = parse(path)
    return summarize(rows, asof, days, bad)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--asof")
    ap.add_argument("--days", type=int, default=20)
    a = ap.parse_args()
    r = load(a.path, a.asof, a.days)
    print("[inst]", summary(r))
    sys.exit(0 if r.get("ok") else 1)
