#!/usr/bin/env python3
"""RS 백분위용 유니버스 만들기: 여러 종목의 가중 RS 점수(oneil_rs와 같은 공식)를 CSV로 저장한다.

**인터넷이 되는 사용자 PC에서 실행한다.** (클라우드 작업 환경에서는 시세 사이트 접속이 막혀 있다)
필요 패키지: 한국 `pip install finance-datareader`, 미국 `pip install yfinance pandas lxml`

사용:
  python3 build_rs_universe.py --market kr --out rs_universe_kr.csv            # 코스피+코스닥 전 종목(시간이 오래 걸림)
  python3 build_rs_universe.py --market kr --top 600 --out rs_universe_kr.csv  # 시가총액 상위 600종목
  python3 build_rs_universe.py --market us --out rs_universe_us.csv            # S&P 500+400+600(위키백과 목록)
  python3 build_rs_universe.py --tickers my_list.txt --market us --out u.csv   # 직접 준 티커 목록
출력 열: ticker,name,sector,industry,score,date,pct_from_high,new_high_2w
  score = 0.4×13주 + 0.2×26주 + 0.2×39주 + 0.2×52주 수익률 %
  pct_from_high = 종가의 52주 고가 대비 %, new_high_2w = 최근 10거래일 안에 52주 신고가(1/0)
  업종: 미국은 위키백과 S&P 목록의 GICS Sector/Sub-Industry, 한국은 FinanceDataReader 'KRX-DESC'의 Industry.
        (KRX-DESC 'Sector'는 코스닥 소속부라 비운다 → 한국 섹터 판정은 세부 업종 수준만 가능)
  거래정지(최근 10거래일 거래량 0) 종목은 뺀다.
        업종을 못 받으면 빈칸으로 두고, --sector-map(ticker,sector,industry CSV)으로 채울 수 있다.
기준일은 각 종목 마지막 주봉 날짜다. 기준일이 다른 종목은 백분위에서 빠지도록 --asof로 맞출 수 있다.
"""
import argparse, csv, datetime as dt, sys, time

W = ((13, 0.4), (26, 0.2), (39, 0.2), (52, 0.2))


def score_from_weekly(closes):
    if len(closes) < 53: return None
    return sum(w * (closes[-1] / closes[-1 - n] - 1) * 100 for n, w in W)


def high_stats(df, asof=None):
    """일봉 DataFrame(High, Close) → (52주 고가 대비 %, 최근 10거래일 안 52주 신고가 여부)."""
    d = df.dropna(subset=["Close"])
    if asof is not None: d = d[d.index <= asof]
    d = d.tail(252)
    if len(d) < 60: return None, None
    if "High" in d: d = d.assign(High=d["High"].where(d["High"] > 0))  # 거래정지일은 고가가 0으로 기록된다
    hi = d["High"].max() if "High" in d else d["Close"].max()
    if not hi or hi != hi: return None, None
    recent = d.tail(10)["High"].max() if "High" in d else d.tail(10)["Close"].max()
    return round((d["Close"].iloc[-1] / hi - 1) * 100, 1), int(recent >= hi)


def check_halted(df, asof=None):
    """최근 10거래일 거래량이 모두 0이면 거래정지로 보고 예외(가격이 고정돼 RS 백분위를 왜곡한다)."""
    if "Volume" not in df: return
    v = df["Volume"].dropna()
    if asof is not None: v = v[v.index <= asof]
    if len(v) >= 10 and v.tail(10).sum() == 0: raise ValueError("거래정지(최근 10거래일 거래량 0)")


def weekly_closes(series, asof=None):
    """pandas Series(일봉 종가, DatetimeIndex) → 주봉(금요일 기준) 종가 리스트와 마지막 날짜."""
    s = series.dropna()
    if asof is not None: s = s[s.index <= asof]
    wk = s.resample("W-FRI").last().dropna()
    return list(wk.values), (wk.index[-1].date().isoformat() if len(wk) else None)


def kr(top, asof, sleep):
    import FinanceDataReader as fdr
    lst = fdr.StockListing("KRX")
    sect = {}
    try:  # 업종(Sector/Industry). 실패하면 빈칸
        desc = fdr.StockListing("KRX-DESC"); dc = {c.lower(): c for c in desc.columns}
        for _, r in desc.iterrows():
            sc0 = r.get(dc.get("sector"), "") or ""
            if not isinstance(sc0, str) or sc0.endswith("부") or sc0.startswith("관리종목"): sc0 = ""  # KRX-DESC Sector는 코스닥 소속부라 업종이 아님
            ind0 = r.get(dc.get("industry"), "") or ""
            sect[str(r[dc.get("code") or dc.get("symbol")]).zfill(6)] = (sc0, ind0 if isinstance(ind0, str) else "")
    except Exception as e:
        print(f"업종 목록 실패(KRX-DESC): {e}", file=sys.stderr)
    cols = {c.lower(): c for c in lst.columns}
    code_c = cols.get("code") or cols.get("symbol"); name_c = cols.get("name")
    cap_c = cols.get("marcap") or cols.get("market cap")
    mk_c = cols.get("market")
    if mk_c: lst = lst[lst[mk_c].astype(str).str.upper().str.contains("KOSPI|KOSDAQ")]
    if top and cap_c: lst = lst.sort_values(cap_c, ascending=False).head(top)
    start = (dt.date.today() - dt.timedelta(days=420)).isoformat()
    for _, row in lst.iterrows():
        code = str(row[code_c]).zfill(6)
        try:
            df = fdr.DataReader(code, start); check_halted(df, asof)
            closes, last = weekly_closes(df["Close"], asof)
            pfh, nh = high_stats(df, asof); sc_, ind = sect.get(code, ("", ""))
            yield code, row[name_c] if name_c else "", sc_, ind, score_from_weekly(closes), last, pfh, nh
        except Exception as e:  # 개별 종목 실패는 건너뛴다
            print(f"skip {code}: {e}", file=sys.stderr)
        time.sleep(sleep)


def us_tickers():
    """S&P 500/400/600 티커와 GICS 업종. 반환: {ticker: (sector, industry)}"""
    import pandas as pd
    out = {}
    for url in ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
                "https://en.wikipedia.org/wiki/List_of_S%26P_400_companies",
                "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies"):
        try:
            import io, urllib.request  # 위키백과는 기본 urllib 요청을 403으로 막는다 → User-Agent 지정
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (rs-universe-builder)"})
            t = pd.read_html(io.StringIO(urllib.request.urlopen(req, timeout=30).read().decode("utf-8")))[0]
            col = [c for c in t.columns if str(c).lower() in ("symbol", "ticker symbol", "ticker")][0]
            sc = next((c for c in t.columns if "sector" in str(c).lower()), None)
            ic = next((c for c in t.columns if "sub-industry" in str(c).lower() or "industry" in str(c).lower()), None)
            for _, r in t.iterrows():
                out[str(r[col]).replace(".", "-")] = (str(r[sc]) if sc else "", str(r[ic]) if ic else "")
        except Exception as e:
            print(f"목록 실패 {url}: {e}", file=sys.stderr)
    return out


def us(tickers, asof, sect=None):
    import yfinance as yf
    sect = sect or {}
    for i in range(0, len(tickers), 200):  # 200개씩 묶어서 받는다
        chunk = tickers[i:i + 200]
        df = yf.download(chunk, period="15mo", interval="1d", auto_adjust=True, progress=False, group_by="ticker", threads=True)
        for t in chunk:
            try:
                check_halted(df[t], asof)
                closes, last = weekly_closes(df[t]["Close"], asof)
                pfh, nh = high_stats(df[t], asof); sc_, ind = sect.get(t, ("", ""))
                yield t, "", sc_, ind, score_from_weekly(closes), last, pfh, nh
            except Exception as e:
                print(f"skip {t}: {e}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", choices=("kr", "us"), required=True)
    ap.add_argument("--out", required=True); ap.add_argument("--top", type=int, default=0)
    ap.add_argument("--tickers", help="한 줄에 티커 하나인 파일(직접 지정)")
    ap.add_argument("--asof", help="기준일 YYYY-MM-DD(과거 시점 분석용)")
    ap.add_argument("--sleep", type=float, default=0.05)
    ap.add_argument("--sector-map", help="ticker,sector,industry CSV(업종을 직접 지정·덮어쓰기)")
    a = ap.parse_args()
    import pandas as pd
    asof = pd.Timestamp(a.asof) if a.asof else None
    if a.tickers:
        tk = [x.strip() for x in open(a.tickers, encoding="utf-8") if x.strip()]
        gen = us(tk, asof) if a.market == "us" else (x for x in kr(0, asof, a.sleep) if x[0] in set(tk))
    elif a.market == "kr":
        gen = kr(a.top, asof, a.sleep)
    else:
        st = us_tickers(); gen = us(sorted(st), asof, st)
    smap = {}
    if a.sector_map:
        for x in csv.DictReader(open(a.sector_map, encoding="utf-8-sig")):
            smap[x["ticker"].strip()] = (x.get("sector", "").strip(), x.get("industry", "").strip())
    n = ok = 0
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["ticker", "name", "sector", "industry", "score", "date", "pct_from_high", "new_high_2w"])
        for t, name, sec, ind, sc, last, pfh, nh in gen:
            n += 1
            if sc is None: continue
            if t in smap: sec, ind = smap[t]
            ok += 1; w.writerow([t, name, sec, ind, round(sc, 2), last, pfh, nh])
    print(f"저장 {a.out}: {ok}/{n}종목 (53주 미만·실패 제외)")


if __name__ == "__main__":
    main()
