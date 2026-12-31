#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
[증시] 통합 증시 브리핑 미니앱 — 지수 5종 · 미국/국내 시총 Top20 1년 차트 데이터 수집

  - 지수 5종: KOSPI · KOSDAQ · .INX(S&P 500) · .IXIC(나스닥) · .DJI(다우)
      · 1일(d1)  : 가장 최근 정규장 5분 스냅샷 (국내 = 네이버 분봉 1분 → 5분 다운샘플, 미국 = Yahoo 5m)
      · 1개월(m1): 최근 22거래일 일별 종가
      · 1년(y1)  : 최근 250거래일 일별 종가 (+ 60·120일선 계산용 앞 구간 포함 최대 370거래일)
  - 종목 40개: 미국 시총 Top20(hub_us_top_stocks) · 국내 시총 Top20(hub_kr_top_stocks) → 1년 일별 종가
      · 미국 종목: 네이버 해외주식 일별 차트(foreign/item/{심볼}/day) — 종목별 심볼은 .O → 원심볼 순으로 탐색
      · 국내 종목: Yahoo Finance .KS 일별 종가
        (네이버 국내 일별 차트 종가가 피클 저장값·3분증시 market.json(네이버 시세 피드)과
         12-23 기준 불일치가 있어, 저장값의 현재가·전일가와 20/20 일치하는 Yahoo .KS로 맞춘다.)
  - 미국 탭 6개 지표(+금): VIX(^VIX) · WTI 유가(CL=F) · 원/달러 환율(KRW=X) · 미국채 10년(^TNX) ·
    미국채 30년(^TYX) · Fear & Greed(CNN) · 금($/온스)(GC=F)
      · VIX·WTI·원/달러: 1일(5분) · 1개월(22거래일) · 1년(250거래일 + 60·120일선용 370종가)
      · 미국채 10년·30년: 1일(5분, range=1d) · 1개월 · 1년
      · Fear & Greed: 1개월 · 1년 (1일 분봉 없음)
      · 금($/온스): 1개월 · 1년 (GC=F는 24시간 거래라 당일 봉까지 실측 사용)
      · 기준일(cutoff) = 지수 세션의 미국 최근 정규장 날짜 — 장중 미완성 당일 봉은 제외한다.
      · 일부 지표 수집이 실패하면 기존 charts.json의 해당 값을 유지(폴백)한다.

쓰는 곳:
  web/data/charts.json (GitHub Pages 3분증시 — 웹/앱이 fetch, 피클 mini-apps/market-hub/charts-data.js 의 원본)

실행:
  python3 scripts/fetch_market_charts.py
"""

from __future__ import annotations

import datetime
import json
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "web" / "data"
OUT_JSON = OUT_DIR / "charts.json"

KST = datetime.timezone(datetime.timedelta(hours=9))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

NAVER_INDEX_DAY = "https://api.stock.naver.com/chart/{market}/index/{symbol}/day?startDateTime={start}&endDateTime={end}"
NAVER_INDEX_MIN = "https://api.stock.naver.com/chart/domestic/index/{symbol}/minute?startDateTime={start}&endDateTime={end}"
NAVER_ITEM_DAY = "https://api.stock.naver.com/chart/domestic/item/{code}/day?startDateTime={start}&endDateTime={end}"
NAVER_FOREIGN_ITEM_DAY = "https://api.stock.naver.com/chart/foreign/item/{symbol}/day?startDateTime={start}&endDateTime={end}"
NAVER_KR_TOP = "https://m.stock.naver.com/api/stocks/marketValue/KOSPI?page={page}&pageSize=40"
YAHOO_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?{query}"
CNN_FEAR_GREED = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
INDICATOR_KEYS = ["VIX", "WTI", "USDKRW", "US10Y", "US30Y", "FEARGREED", "GOLD"]

# 지수 정의: (코드, 표시 이름, 네이버 market, 시장 구분)
INDICES = [
    ("KOSPI", "코스피", "domestic", "kr"),
    ("KOSDAQ", "코스닥", "domestic", "kr"),
    (".INX", "S&P 500", "foreign", "us"),
    (".IXIC", "나스닥 종합", "foreign", "us"),
    (".DJI", "다우존스", "foreign", "us"),
]

# 미국 시총 Top20 — hub_us_top_stocks 의 한글 종목명과 정확히 같은 이름 → (네이버 해외심볼 후보, 키용 심볼)
# NASDAQ 종목은 ".O" 접미사, NYSE 종목은 심볼 그대로가 네이버 해외주식 차트에서 조회된다.
US_STOCKS = [
    ("애플", ["AAPL.O", "AAPL"], "AAPL"),
    ("알파벳", ["GOOGL.O", "GOOGL"], "GOOGL"),
    ("마이크로소프트", ["MSFT.O", "MSFT"], "MSFT"),
    ("엔비디아", ["NVDA.O", "NVDA"], "NVDA"),
    ("아마존", ["AMZN.O", "AMZN"], "AMZN"),
    ("스페이스X", ["SPCX.O", "SPCX"], "SPCX"),
    ("앤트로픽", ["ANT.O", "ANT"], "ANT"),
    ("브로드컴", ["AVGO.O", "AVGO"], "AVGO"),
    ("메타", ["META.O", "META"], "META"),
    ("TSMC", ["TSM.N", "TSM"], "TSM"),
    ("테슬라", ["TSLA.O", "TSLA"], "TSLA"),
    ("일라이릴리", ["LLY.N", "LLY"], "LLY"),
    ("버크셔해서웨이", ["BRKb", "BRK-B.O", "BRK-B"], "BRK-B"),
    ("월마트", ["WMT.O", "WMT"], "WMT"),
    ("마이크론", ["MU.O", "MU"], "MU"),
    ("JP모건", ["JPM.N", "JPM"], "JPM"),
    ("비자", ["V.N", "V"], "V"),
    ("AMD", ["AMD.O", "AMD"], "AMD"),
    ("엑슨모빌", ["XOM.N", "XOM"], "XOM"),
    ("존슨앤존슨", ["JNJ.N", "JNJ"], "JNJ"),
]

# 국내 시총 Top20 — hub_kr_top_stocks 의 한글 종목명 → Yahoo 심볼(.KS) + 6자리 종목코드
KR_STOCKS = [
    ("삼성전자", "005930.KS", "005930"),
    ("SK하이닉스", "000660.KS", "000660"),
    ("SK스퀘어", "402340.KS", "402340"),
    ("LG에너지솔루션", "373220.KS", "373220"),
    ("삼성바이오로직스", "207940.KS", "207940"),
    ("삼성전기", "009150.KS", "009150"),
    ("현대차", "005380.KS", "005380"),
    ("삼성생명", "032830.KS", "032830"),
    ("삼성물산", "028260.KS", "028260"),
    ("KB금융", "105560.KS", "105560"),
    ("셀트리온", "068270.KS", "068270"),
    ("기아", "000270.KS", "000270"),
    ("현대모비스", "012330.KS", "012330"),
    ("신한지주", "055550.KS", "055550"),
    ("SK", "034730.KS", "034730"),
    ("한화에어로스페이스", "012450.KS", "012450"),
    ("두산에너빌리티", "034020.KS", "034020"),
    ("삼성SDI", "006400.KS", "006400"),
    ("하나금융지주", "086790.KS", "086790"),
    ("HD현대중공업", "329180.KS", "329180"),
]

Y1_WINDOW = 250      # 차트에 그리는 1년 거래일 수
Y1_KEEP_CLOSES = 370  # 60·120일선을 그리려면 250 + 120 거래일 필요
M1_DAYS = 22         # 1개월 ≈ 22거래일


def log(msg: str) -> None:
    print(f"[fetch_market_charts] {msg}", flush=True)


def fetch_text(url: str, headers: dict | None = None, timeout: int = 20, tries: int = 3) -> str:
    hdrs = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "ko-KR,ko;q=0.9",
        "Referer": "https://stock.naver.com/",
    }
    if headers:
        hdrs.update(headers)
    last_err: Exception | None = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as e:  # noqa: BLE001
            last_err = e
            time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(f"요청 실패 {url[:120]}: {last_err}")


def fetch_json(url: str, headers: dict | None = None):
    return json.loads(fetch_text(url, headers=headers))


def iso8(yyyymmdd: str) -> str:
    s = str(yyyymmdd)
    return f"{s[0:4]}-{s[4:6]}-{s[6:8]}"


def round_to(v: float, nd: int):
    if nd <= 0:
        return int(round(float(v)))
    return round(float(v), nd)


# ── 일별(day) 시세 ──────────────────────────────────────────────────────
def naver_day(api_market: str, symbol: str, start: str, end: str):
    """네이버 일별 차트 → [(iso_date, close), ...] 오름차순."""
    url = NAVER_INDEX_DAY.format(market=api_market, symbol=urllib.parse.quote(symbol), start=start, end=end)
    rows = fetch_json(url)
    out = []
    for r in rows or []:
        d = str(r.get("localDate") or "")
        c = r.get("closePrice")
        if len(d) == 8 and c is not None:
            out.append((iso8(d), float(c)))
    out.sort(key=lambda x: x[0])
    return out


def naver_item_day(code: str, start: str, end: str):
    url = NAVER_ITEM_DAY.format(code=code, start=start, end=end)
    rows = fetch_json(url)
    out = []
    for r in rows or []:
        d = str(r.get("localDate") or "")
        c = r.get("closePrice")
        if len(d) == 8 and c is not None:
            out.append((iso8(d), float(c)))
    out.sort(key=lambda x: x[0])
    return out


def naver_us_day(cands, start: str, end: str):
    """네이버 해외주식 일별 차트 → [(iso_date, close), ...]. 후보 심볼을 차례로 시도한다."""
    last_err = None
    for sym in cands:
        try:
            url = NAVER_FOREIGN_ITEM_DAY.format(symbol=urllib.parse.quote(sym), start=start, end=end)
            rows = fetch_json(url)
        except Exception as e:  # noqa: BLE001
            last_err = e
            rows = []
        out = []
        for r in rows or []:
            d = str(r.get("localDate") or "")
            c = r.get("closePrice")
            if len(d) == 8 and c is not None:
                out.append((iso8(d), float(c)))
        out.sort(key=lambda x: x[0])
        if len(out) >= 2:
            return out, sym
    raise RuntimeError(f"네이버 해외주식 일별 실패 {cands}: {last_err}")


def yahoo_day(symbol: str):
    """Yahoo 일별(2년) → [(iso_date, close), ...] 오름차순."""
    q = urllib.parse.urlencode({"range": "2y", "interval": "1d"})
    url = YAHOO_CHART.format(symbol=urllib.parse.quote(symbol, safe=""), query=q)
    data = fetch_json(url, headers={"Referer": "https://finance.yahoo.com/"})
    res = (data.get("chart") or {}).get("result") or []
    if not res:
        raise RuntimeError(f"Yahoo 일별 결과 없음: {symbol}")
    r = res[0]
    meta = r.get("meta") or {}
    tz = datetime.timezone(datetime.timedelta(seconds=int(meta.get("gmtoffset") or 0)))
    ts = r.get("timestamp") or []
    closes = ((r.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    out = []
    for t, c in zip(ts, closes):
        if c is None or c <= 0:
            continue
        d = datetime.datetime.fromtimestamp(int(t), tz).strftime("%Y-%m-%d")
        out.append((d, float(c)))
    out.sort(key=lambda x: x[0])
    return out


# ── 1일(5분) 스냅샷 ─────────────────────────────────────────────────────
def kr_intraday(symbol: str, date_iso: str):
    """네이버 국내지수 1분봉 → 5분 간격(09:00~15:30) 다운샘플."""
    ymd = date_iso.replace("-", "")
    url = NAVER_INDEX_MIN.format(symbol=urllib.parse.quote(symbol), start=f"{ymd}0900", end=f"{ymd}1530")
    rows = fetch_json(url)
    pts = []
    for r in rows or []:
        dt = str(r.get("localDateTime") or "")
        c = r.get("currentPrice")
        if len(dt) < 12 or c is None:
            continue
        if dt[:8] != ymd:
            continue
        mm = int(dt[10:12])
        if mm % 5 != 0:
            continue
        pts.append((f"{dt[8:10]}:{dt[10:12]}", float(c)))
    pts.sort(key=lambda x: x[0])
    if len(pts) < 2:
        raise RuntimeError(f"{symbol} 분봉 데이터 부족({len(pts)})")
    return {"date": date_iso, "t": [p[0] for p in pts], "c": [round(p[1], 2) for p in pts]}


def us_intraday(symbol: str, expect_date: str):
    """Yahoo 5분봉(정규장 09:30~16:00 ET) → 최근 정규장 1일 스냅샷."""
    q = urllib.parse.urlencode({"range": "1d", "interval": "5m"})
    url = YAHOO_CHART.format(symbol=urllib.parse.quote(symbol, safe=""), query=q)
    data = fetch_json(url, headers={"Referer": "https://finance.yahoo.com/"})
    res = (data.get("chart") or {}).get("result") or []
    if not res:
        raise RuntimeError(f"Yahoo 분봉 결과 없음: {symbol}")
    r = res[0]
    meta = r.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    tz = datetime.timezone(datetime.timedelta(seconds=off))
    rmt = meta.get("regularMarketTime")
    if rmt:
        session_date = datetime.datetime.fromtimestamp(int(rmt), tz).strftime("%Y-%m-%d")
    else:
        session_date = expect_date
    ts = r.get("timestamp") or []
    closes = ((r.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    pts = []
    for t, c in zip(ts, closes):
        if c is None:
            continue
        dt = datetime.datetime.fromtimestamp(int(t), tz)
        if dt.strftime("%Y-%m-%d") != session_date:
            continue
        hm = dt.hour * 60 + dt.minute
        if hm < 9 * 60 + 30 or hm > 16 * 60:  # 정규장만
            continue
        pts.append((dt.strftime("%H:%M"), float(c)))
    pts.sort(key=lambda x: x[0])
    if len(pts) < 2:
        raise RuntimeError(f"{symbol} 분봉 데이터 부족({len(pts)})")
    return {"date": session_date, "t": [p[0] for p in pts], "c": [round(p[1], 2) for p in pts]}


# ── KR 종목명 → 종목코드 ───────────────────────────────────────────────
def kr_code_map() -> dict:
    m = {}
    for page in (1, 2):
        try:
            d = fetch_json(
                NAVER_KR_TOP.format(page=page),
                headers={"Referer": "https://m.stock.naver.com/"},
            )
        except Exception as e:  # noqa: BLE001
            log(f"국내 시총 피드 {page}페이지 실패: {e}")
            break
        for s in d.get("stocks") or []:
            nm = str(s.get("stockName") or "").strip()
            cd = str(s.get("itemCode") or "").strip()
            if nm and cd:
                m.setdefault(nm, cd)
    return m


# ── 미국 탭 6개 보조지표(+금) 차트 (VIX · WTI · 원/달러 · 미국채 10년·30년 · Fear & Greed · 금) ─
def indicator_daily(sym: str, cutoff: str):
    """Yahoo 일별(2년)에서 cutoff 이하 날짜만 → [(iso_date, close), ...] 오름차순."""
    seen = {}
    for d, c in yahoo_day(sym):
        if d <= cutoff:
            seen[d] = c
    pairs = sorted(seen.items())
    if len(pairs) < 30:
        raise RuntimeError(f"Yahoo 일별 데이터 부족: {sym} {len(pairs)}")
    return pairs


def indicator_series_block(pairs, nd: int) -> dict:
    """[(date, close)] → m1(22거래일) / y1(d 250, c 370) 블록."""
    dates = [p[0] for p in pairs]
    closes = [round_to(p[1], nd) for p in pairs]
    m1 = pairs[-M1_DAYS:]
    return {
        "m1": {"d": [p[0] for p in m1], "c": [round_to(p[1], nd) for p in m1]},
        "y1": {"d": dates[-Y1_WINDOW:], "c": closes[-Y1_KEEP_CLOSES:]},
    }


def indicator_d1_from_5m(sym: str, date_str: str, start_hm: tuple, end_hm: tuple, nd: int,
                         daily_close=None, shift_hm: int = 0) -> dict:
    """Yahoo 5분봉(5일)에서 date_str 세션만 추출 → d1 블록. shift_hm=KST 변환용 시간 이동."""
    q = urllib.parse.urlencode({"range": "5d", "interval": "5m"})
    url = YAHOO_CHART.format(symbol=urllib.parse.quote(sym, safe=""), query=q)
    data = fetch_json(url, headers={"Referer": "https://finance.yahoo.com/"})
    res = (data.get("chart") or {}).get("result") or []
    if not res:
        raise RuntimeError(f"Yahoo 분봉 결과 없음: {sym}")
    r = res[0]
    meta = r.get("meta") or {}
    off = int(meta.get("gmtoffset") or 0)
    tz = datetime.timezone(datetime.timedelta(seconds=off))
    ts = r.get("timestamp") or []
    closes = ((r.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
    pts = []
    for t, c in zip(ts, closes):
        if c is None:
            continue
        dt = datetime.datetime.fromtimestamp(int(t), tz)
        if dt.strftime("%Y-%m-%d") != date_str:
            continue
        hm = dt.hour * 60 + dt.minute + shift_hm * 60
        if hm < start_hm[0] * 60 + start_hm[1] or hm > end_hm[0] * 60 + end_hm[1]:
            continue
        pts.append((hm, float(c)))
    dedup = {}
    for hm, c in pts:
        dedup[hm] = c
    pts = sorted(dedup.items())
    if len(pts) < 2:
        raise RuntimeError(f"{sym} 분봉 데이터 부족({len(pts)})")
    times = [f"{(hm // 60) % 24:02d}:{hm % 60:02d}" for hm, _ in pts]
    out_closes = [round_to(c, nd) for _, c in pts]
    # 장 마감 마지막 점은 일별 종가로 맞춘다(지수 차트와 같은 규칙)
    if daily_close is not None:
        out_closes[-1] = round_to(daily_close, nd)
    return {"date": date_str, "t": times, "c": out_closes}


def cnn_fear_greed(cutoff: str):
    """CNN Fear & Greed 일별 히스토리 → [(iso_date, score), ...] 오름차순."""
    d = fetch_json(CNN_FEAR_GREED, headers={
        "Referer": "https://edition.cnn.com/markets/fear-and-greed",
        "Origin": "https://edition.cnn.com",
    })
    hist = (d.get("fear_and_greed_historical") or {}).get("data") or []
    by_date = {}
    for p in hist:
        y = p.get("y")
        x = p.get("x")
        if y is None or x is None:
            continue
        dstr = datetime.datetime.fromtimestamp(float(x) / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")
        if dstr > cutoff:
            continue
        by_date[dstr] = float(y)
    pairs = sorted(by_date.items())
    if len(pairs) < 30:
        raise RuntimeError(f"CNN F&G 데이터 부족: {len(pairs)}")
    return pairs


def build_indicator_quote(sym: str, name: str, decimals: int, unit: str, cutoff: str,
                          d1_start: tuple, d1_end: tuple, use_daily_close: bool,
                          shift_hm: int, warnings: list) -> dict:
    """1일(5분)이 있는 지표(VIX·WTI·원/달러·미국채 10년·30년). 1일 분봉만 실패하면 1개월·1년만 남긴다."""
    pairs = indicator_daily(sym, cutoff)
    last_date, last_close = pairs[-1]
    prev_close = pairs[-2][1]
    entry = {
        "name": name,
        "decimals": decimals,
        "unit": unit,
        "periods": ["d1", "m1", "y1"],
        "cur": round_to(last_close, decimals),
        "prev": round_to(prev_close, decimals),
    }
    try:
        entry["d1"] = indicator_d1_from_5m(
            sym, last_date, d1_start, d1_end, decimals,
            daily_close=(last_close if use_daily_close else None), shift_hm=shift_hm)
    except Exception as e:  # noqa: BLE001
        entry["periods"] = ["m1", "y1"]
        warnings.append(f"indicator {name} d1: {e}")
        log(f"지표 {name} 1일 분봉 실패 → 1개월·1년만 유지: {e}")
    entry.update(indicator_series_block(pairs, decimals))
    return entry


def build_indicator_daily_only(sym: str, name: str, decimals: int, unit: str, cutoff: str) -> dict:
    """1일 분봉이 없는 지표(1개월·1년만)."""
    pairs = indicator_daily(sym, cutoff)
    last_close = pairs[-1][1]
    prev_close = pairs[-2][1]
    entry = {
        "name": name,
        "decimals": decimals,
        "unit": unit,
        "periods": ["m1", "y1"],
        "cur": round_to(last_close, decimals),
        "prev": round_to(prev_close, decimals),
    }
    entry.update(indicator_series_block(pairs, decimals))
    return entry


def build_indicator_gold() -> dict:
    """금($/온스) — GC=F 실측 1개월·1년. 24시간 거래라 당일 봉까지 최신 그대로 쓴다."""
    pairs = [(d, c) for d, c in yahoo_day("GC=F") if c and c > 0]
    if len(pairs) < 30:
        raise RuntimeError(f"Yahoo 일별 데이터 부족: GC=F {len(pairs)}")
    entry = {
        "name": "금 ($/온스)",
        "decimals": 1,
        "unit": "$",
        "periods": ["m1", "y1"],
        "cur": round_to(pairs[-1][1], 1),
        "prev": round_to(pairs[-2][1], 1),
    }
    entry.update(indicator_series_block(pairs, 1))
    return entry


def build_indicator_feargreed(cutoff: str) -> dict:
    """CNN Fear & Greed — 1개월·1년."""
    pairs = cnn_fear_greed(cutoff)
    entry = {
        "name": "Fear & Greed",
        "decimals": 0,
        "unit": "",
        "periods": ["m1", "y1"],
        "cur": round_to(pairs[-1][1], 1),
        "prev": round_to(pairs[-2][1], 1),
    }
    entry.update(indicator_series_block(pairs, 1))
    return entry


def fmt_indicator(v, dec: int, unit: str) -> str:
    s = f"{v:,.{dec}f}"
    if unit == "$":
        return "$" + s
    if unit == "%":
        return s + "%"
    if unit == "원":
        return s + "원"
    return s


def log_indicator(key: str, e: dict) -> None:
    unit = e.get("unit", "")
    dec = int(e.get("decimals") or 0)
    extra = ""
    d1 = e.get("d1")
    if isinstance(d1, dict) and d1.get("c"):
        extra = (f" · d1 {len(d1['c'])}pt {d1['date']} {d1['t'][0]}~{d1['t'][-1]}"
                 f" last {fmt_indicator(d1['c'][-1], dec, unit)}")
    m1, y1 = e["m1"], e["y1"]
    log(f"지표 {key}({e.get('name', key)}) OK · cur={fmt_indicator(e['cur'], dec, unit)}"
        f" prev={fmt_indicator(e['prev'], dec, unit)}"
        f" · periods={e.get('periods')}"
        f" · m1 {m1['d'][0]}~{m1['d'][-1]} ({len(m1['c'])})"
        f" · y1 {y1['d'][0]}~{y1['d'][-1]} d{len(y1['d'])}/c{len(y1['c'])}{extra}")


def collect_indicators(cutoff: str, old: dict | None = None):
    """미국 탭 보조지표(VIX·WTI·원/달러·미국채 10년·30년·Fear & Greed·금)를 수집한다.
    개별 실패는 기존 charts.json의 해당 값으로 폴백한다."""
    old = old or {}
    ind: dict = {}
    warnings: list[str] = []
    fresh = 0

    def put(key: str, builder) -> None:
        nonlocal fresh
        try:
            entry = builder()
            ind[key] = entry
            fresh += 1
            log_indicator(key, entry)
        except Exception as e:  # noqa: BLE001
            log(f"지표 {key} 실패: {e}")
            warnings.append(f"indicator {key}: {e}")
            if isinstance(old.get(key), dict):
                ind[key] = old[key]
                log(f"지표 {key} → 기존 charts.json 값 유지")

    put("VIX", lambda: build_indicator_quote("^VIX", "VIX", 2, "", cutoff, (8, 30), (15, 15), True, 0, warnings))
    put("WTI", lambda: build_indicator_quote("CL=F", "WTI 유가", 2, "$", cutoff, (9, 30), (16, 0), True, 0, warnings))
    put("USDKRW", lambda: build_indicator_quote("KRW=X", "원/달러 환율", 1, "원", cutoff, (9, 0), (15, 30), False, 9, warnings))
    put("US10Y", lambda: build_indicator_quote("^TNX", "미국채 10년", 3, "%", cutoff, (0, 0), (23, 59), True, 0, warnings))
    put("US30Y", lambda: build_indicator_quote("^TYX", "미국채 30년", 3, "%", cutoff, (0, 0), (23, 59), True, 0, warnings))
    put("FEARGREED", lambda: build_indicator_feargreed(cutoff))
    put("GOLD", lambda: build_indicator_gold())

    # 어떤 이유로든 빠진 키는 기존 값으로라도 채워 통째로 비지 않게 한다
    for key in INDICATOR_KEYS:
        if key not in ind and isinstance(old.get(key), dict):
            ind[key] = old[key]
            log(f"지표 {key} 누락 → 기존 charts.json 값 유지")

    return ind, warnings, fresh


def fallback_us_cutoff(now: datetime.datetime) -> str:
    """지수 세션을 못 읽었을 때 쓰는 보수적 기준일: 어제(KST)에서 주말을 거슬러 평일로."""
    d = (now - datetime.timedelta(days=1)).date()
    while d.weekday() >= 5:
        d -= datetime.timedelta(days=1)
    return d.isoformat()


def series_tail(pairs, keep):
    """[(date, close)] → 마지막 keep개 (date, close) 리스트."""
    if keep and len(pairs) > keep:
        return pairs[-keep:]
    return list(pairs)


def build_stock_entry(name: str, market: str, pairs, nd: int) -> dict:
    """종목 1년(y1) 페이로드: d = 마지막 250거래일 날짜, c = 마지막 370거래일 종가(앞부분은 60·120일선 계산용)."""
    if len(pairs) < 2:
        raise RuntimeError(f"{name} 일별 데이터 부족({len(pairs)})")
    dates = [p[0] for p in pairs]
    closes = [p[1] for p in pairs]
    c_keep = series_tail(list(zip(dates, closes)), Y1_KEEP_CLOSES)
    d_keep = c_keep[-Y1_WINDOW:]
    return {
        "name": name,
        "market": market,
        "decimals": nd,
        "cur": round_to(closes[-1], nd),
        "y1": {
            "d": [x[0] for x in d_keep],
            "c": [round_to(x[1], nd) for x in c_keep],
        },
    }


def main() -> int:
    now = datetime.datetime.now(KST)
    end_ymd = now.strftime("%Y%m%d")
    start_dt = (now - datetime.timedelta(days=760)).strftime("%Y%m%d") + "0000"
    end_dt = end_ymd + "2359"

    # 기존 charts.json — 일부 수집이 실패해도 해당 값을 유지(폴백)하기 위해 먼저 읽어 둔다
    old: dict = {}
    if OUT_JSON.exists():
        try:
            loaded = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                old = loaded
        except Exception as e:  # noqa: BLE001
            log(f"기존 charts.json 읽기 실패(폴백 생략): {e}")
    old_indices = old.get("indices") if isinstance(old.get("indices"), dict) else {}
    old_stocks = old.get("stocks") if isinstance(old.get("stocks"), dict) else {}
    old_indicators = old.get("indicators") if isinstance(old.get("indicators"), dict) else {}

    charts = {
        "generated": now.isoformat(timespec="seconds"),
        "session": {},
        "indices": {},
        "stocks": {},
    }
    errors: list[str] = []

    # 1) 지수 5종
    for code, name, api_market, mkt in INDICES:
        try:
            pairs = naver_day(api_market, code, start_dt, end_dt)
            if len(pairs) < 30:
                raise RuntimeError(f"일별 데이터 부족({len(pairs)})")
            nd = 2
            dates = [p[0] for p in pairs]
            closes = [p[1] for p in pairs]
            latest_date = dates[-1]
            prev_close = closes[-2]

            if mkt == "kr":
                d1 = kr_intraday(code, latest_date)
            else:
                ysym = {".INX": "^GSPC", ".IXIC": "^IXIC", ".DJI": "^DJI"}[code]
                d1 = us_intraday(ysym, latest_date)
            # 1일 마지막 점(장 마감)은 일별 종가와 정확히 같은 값으로 맞춘다 (분봉 반올림 차이 제거)
            if d1["date"] == latest_date and d1["c"]:
                d1["c"][-1] = round_to(closes[-1], nd)

            m1_pairs = pairs[-M1_DAYS:]
            c_keep = series_tail(pairs, Y1_KEEP_CLOSES)
            d_keep = c_keep[-Y1_WINDOW:]

            charts["indices"][code] = {
                "name": name,
                "market": mkt,
                "decimals": nd,
                "cur": round_to(closes[-1], nd),
                "prev": round_to(prev_close, nd),
                "d1": d1,
                "m1": {
                    "d": [p[0] for p in m1_pairs],
                    "c": [round_to(p[1], nd) for p in m1_pairs],
                },
                "y1": {
                    "d": [p[0] for p in d_keep],
                    "c": [round_to(p[1], nd) for p in c_keep],
                },
            }
            log(f"지수 {code} OK · d1 {len(d1['c'])}pt {d1['date']} {d1['t'][0]}~{d1['t'][-1]} · m1 {len(m1_pairs)} · y1 {len(d_keep)}/{len(c_keep)} · 최근 {dates[-1]} {closes[-1]}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"index {code}: {e}")
            log(f"지수 {code} 실패: {e}")

    # 2) 미국 시총 Top20 (네이버 해외주식 일별 — 전 거래일 종가까지 저장값과 일치)
    us_ok = 0
    for name, cands, key_sym in US_STOCKS:
        try:
            pairs, used = naver_us_day(cands, start_dt, end_dt)
            entry = build_stock_entry(name, "us", pairs, 2)
            charts["stocks"][f"us:{key_sym}"] = entry
            us_ok += 1
            log(f"US {name}({key_sym}, {used}) OK · {len(entry['y1']['d'])}d / {len(entry['y1']['c'])}c · {pairs[0][0]}~{pairs[-1][0]} · {entry['cur']}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"us stock {name}({cands}): {e}")
            log(f"US {name}({cands}) 실패: {e}")
        time.sleep(0.05)

    # 3) 국내 시총 Top20 (Yahoo .KS 일별 종가 — hub_kr_top_stocks·3분증시 market.json 과 숫자 일치)
    kr_ok = 0
    for name, ysym, code in KR_STOCKS:
        try:
            pairs = yahoo_day(ysym)
            if not pairs:
                raise RuntimeError("일별 데이터 없음")
            nd = 0
            entry = build_stock_entry(name, "kr", pairs, nd)
            charts["stocks"][f"kr:{code}"] = entry
            kr_ok += 1
            log(f"KR {name}({code}, {ysym}) OK · {len(entry['y1']['d'])}d / {len(entry['y1']['c'])}c · {pairs[0][0]}~{pairs[-1][0]} · {entry['cur']}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"kr stock {name}({ysym}): {e}")
            log(f"KR {name}({ysym}) 실패: {e}")

    # 일시 실패한 지수·종목은 기존 charts.json 값으로 폴백 (기존 구조가 깨지지 않게)
    for code, _name, _api_market, _mkt in INDICES:
        if code not in charts["indices"] and isinstance(old_indices.get(code), dict):
            charts["indices"][code] = old_indices[code]
            log(f"지수 {code} 실패 → 기존 charts.json 값 유지")
    carried_stocks = 0
    for key, val in old_stocks.items():
        if key not in charts["stocks"] and isinstance(val, dict):
            charts["stocks"][key] = val
            carried_stocks += 1
    if carried_stocks:
        log(f"종목 {carried_stocks}개 실패 → 기존 charts.json 값 유지")

    # 세션 날짜 요약
    for code in charts["indices"]:
        m = charts["indices"][code].get("market")
        d1 = charts["indices"][code].get("d1") or {}
        if m and d1.get("date"):
            charts["session"][m] = d1["date"]
    for m, d_ in (old.get("session") or {}).items():
        charts["session"].setdefault(m, d_)

    # 4) 미국 탭 6개 보조지표 + 금 (VIX · WTI · 원/달러 · 미국채 10년·30년 · Fear & Greed · 금)
    #    기준일 = 지수 세션의 미국 최근 정규장 날짜(장중 미완성 당일 봉 제외)
    cutoff = str(charts["session"].get("us") or "").strip() or fallback_us_cutoff(now)
    log(f"지표 기준일(cutoff) = {cutoff}")
    indicators, ind_warnings, ind_fresh = collect_indicators(cutoff, old_indicators)
    charts["indicators"] = {k: indicators[k] for k in INDICATOR_KEYS if k in indicators}
    for k, v in indicators.items():
        if k not in charts["indicators"]:
            charts["indicators"][k] = v
    errors.extend(ind_warnings)

    # 저장
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(charts, ensure_ascii=False, separators=(",", ":"))
    OUT_JSON.write_text(payload, encoding="utf-8")

    idx_ok = len(charts["indices"])
    log("──── 요약 ────")
    log(f"지수 {idx_ok}/5 · 미국 {us_ok}/20 · 국내 {kr_ok}/20 · 지표 {ind_fresh}/{len(INDICATOR_KEYS)} (기준일 {cutoff})")
    for code in charts["indices"]:
        ix = charts["indices"][code]
        log(f"  {code}: d1 {len(ix['d1']['c'])}pt ({ix['d1']['date']} {ix['d1']['t'][0]}~{ix['d1']['t'][-1]}) · m1 {len(ix['m1']['c'])} ({ix['m1']['d'][0]}~{ix['m1']['d'][-1]}) · y1 {len(ix['y1']['c'])}c/{len(ix['y1']['d'])}d ({ix['y1']['d'][0]}~{ix['y1']['d'][-1]})")
    for key in INDICATOR_KEYS:
        e = charts["indicators"].get(key)
        if e:
            log_indicator(key, e)
        else:
            log(f"  지표 {key}: 없음")
    log(f"charts.json {OUT_JSON.stat().st_size:,} bytes")
    if errors:
        log(f"실패 {len(errors)}건:")
        for e in errors:
            log("  - " + e)
        return 1
    if us_ok != 20 or kr_ok != 20 or idx_ok != 5 or ind_fresh != len(INDICATOR_KEYS):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
