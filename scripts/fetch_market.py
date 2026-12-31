#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
증시 브리핑 앱 데이터 수집 스크립트 (표준 라이브러리만 사용, API 키 불필요)

네이버 증권 공개 API에서 아래 값을 읽어 web/data/market.json을 갱신한다.

  - 미국 3대 지수 (S&P 500 · 나스닥 종합 · 다우존스 — 피클 표기·순서와 동일)
  - VIX, CNN Fear & Greed, 미국채 10년·30년 금리, 원/달러 환율, WTI 유가
  - 코스피 · 코스닥 지수와 투자자별(개인·외국인·기관) 순매수·순매도
  - 코스피 시가총액 1~20위 종목(보통주)
  - 미국 시가총액 상위 20개 종목 (Yahoo Finance 시세·시총)
  - scripts/events.json의 경제지표 일정 D-day 계산 (당월+다음달 예정 / 지난 발표 기록)
  - scripts/us_earnings.json의 미국 주요 기업 실적 일정·최근 발표 결과

갱신 모드(MARKET_MODE 환경변수 또는 --mode 인자):
  - us    : 미국증시 3대 지수·지표 + 미국 실적 + 미국 시총 1~20위 + 미국증시 요약
  - kr    : 국내증시 지수·수급·시총 1~20위 + 국내증시 요약
  - macro : 경제지표 캘린더(hub_macro_upcoming · hub_macro_past)만 갱신
  - all   : 세 모드를 모두 갱신 (기본값)
  선택한 모드의 키만 새로 쓰고 나머지 영역(예: macro가 us·kr 수치)은 기존 값을 그대로 보존한다.
  각 모드가 실제로 갱신되면 hub_<모드>_updated_at에 실행 시각을 남긴다.

원리는 간단하다.
  1) 기존 web/data/market.json을 읽는다.
  2) 항목별로 새 값을 받아온다. 하나라도 실패하면 그 항목은 기존 값을 그대로 둔다.
  3) 모든 항목을 다 합쳐 임시 파일에 쓰고, 문제가 없을 때만 원본 파일과 바꿔치기한다.
     (중간에 끊겨도 JSON이 깨지지 않는다)

실행:
    python3 scripts/fetch_market.py                 # all
    python3 scripts/fetch_market.py --mode us
    MARKET_MODE=kr python3 scripts/fetch_market.py
"""

from __future__ import annotations

import argparse
import datetime
import http.cookiejar
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "web" / "data" / "market.json"
EVENTS_PATH = ROOT / "scripts" / "events.json"
US_EARNINGS_PATH = ROOT / "scripts" / "us_earnings.json"

KST = datetime.timezone(datetime.timedelta(hours=9))
WEEKDAY_KR = ["월", "화", "수", "목", "금", "토", "일"]

UA_PC = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)
UA_MOBILE = (
    "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36"
)

# ── 네이버 증권 공개 API 주소 ────────────────────────────────────────────
URL_US_INDEX = "https://polling.finance.naver.com/api/realtime/worldstock/index/.DJI,.INX,.IXIC"
URL_VIX = "https://polling.finance.naver.com/api/realtime/worldstock/index/.VIX"
URL_BOND_USA = "https://stock.naver.com/api/securityService/marketindex/bond/nation/USA"
URL_FX_USDKRW = "https://stock.naver.com/api/securityService/marketindex/exchange/FX_USDKRW"
URL_WTI_POLL = "https://polling.finance.naver.com/api/realtime/marketindex/energy/CLcv1,LCOcv1"
URL_WTI_DETAIL = "https://stock.naver.com/api/securityService/marketindex/energy/CLcv1"
URL_CNN_FEAR_GREED = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
URL_YAHOO_COOKIE = "https://fc.yahoo.com"
URL_YAHOO_CRUMB = "https://query1.finance.yahoo.com/v1/test/getcrumb"
URL_YAHOO_QUOTE = "https://query1.finance.yahoo.com/v7/finance/quote"
URL_KR_INDEX = "https://polling.finance.naver.com/api/realtime/domestic/index/KOSPI,KOSDAQ"
URL_KR_TREND = (
    "https://stock.naver.com/api/domestic/market/trend/daily"
    "?tradeType=KRX&marketType=KOSPI&bizdate={bizdate}&startIdx=0&pageSize=20"
)
URL_KR_TOP = "https://m.stock.naver.com/api/stocks/marketValue/KOSPI?page=1&pageSize=30"

# CNN Fear & Greed 등급(영문) → 한글 5단계 괄호 표기 (2027-01-01 확정: "41(공포)", 숫자+괄호 밀착)
FG_RATING_KO = {
    "extreme fear": "극단공포",
    "fear": "공포",
    "neutral": "중립",
    "greed": "탐욕",
    "extreme greed": "극단탐욕",
}


def vix_rating_ko(v: float) -> str:
    """VIX 한글 등급 (2027-01-01 확정: 20 미만 안정 · 20~30 미만 주의 · 30 이상 공포)."""
    if v < 20:
        return "안정"
    if v < 30:
        return "주의"
    return "공포"

US_INDEX_NAMES = [(".INX", "S&P 500"), (".IXIC", "나스닥 종합"), (".DJI", "다우존스")]

# 미국 시가총액 상위 후보 풀 (Yahoo 심볼, 한국어 표시 이름).
# 이 중에서 실제 시가총액 내림차순 1~20위를 골라 hub_us_top_stocks에 저장한다.
US_TOP_POOL = [
    ("NVDA", "엔비디아"), ("AAPL", "애플"), ("MSFT", "마이크로소프트"),
    ("GOOGL", "알파벳"), ("AMZN", "아마존"), ("META", "메타"),
    ("AVGO", "브로드컴"), ("TSM", "TSMC"), ("TSLA", "테슬라"),
    ("BRK-B", "버크셔 해서웨이"), ("WMT", "월마트"), ("LLY", "일라이 릴리"),
    ("ORCL", "오라클"), ("JPM", "JP모건"), ("V", "비자"), ("MA", "마스터카드"),
    ("XOM", "엑슨모빌"), ("COST", "코스트코"), ("NFLX", "넷플릭스"),
    ("UNH", "유나이티드헬스"), ("JNJ", "존슨앤존슨"), ("PG", "P&G"),
    ("HD", "홈디포"), ("KO", "코카콜라"), ("BAC", "뱅크오브아메리카"),
    ("AMD", "AMD"), ("PLTR", "팔란티어"), ("MU", "마이크론"),
    ("CRM", "세일즈포스"), ("IBM", "IBM"), ("ABBV", "애브비"),
    ("CVX", "셰브런"), ("MRK", "머크"), ("PEP", "펩시코"),
    ("TMO", "써모피셔"), ("ADBE", "어도비"), ("CSCO", "시스코"),
    ("ACN", "액센츄어"), ("WFC", "웰스파고"),
]


def log(msg: str) -> None:
    print(f"[fetch_market] {msg}", flush=True)


# ── HTTP ────────────────────────────────────────────────────────────────
def fetch_json(url: str, headers: dict | None = None, ua: str = UA_PC,
               timeout: int = 15, tries: int = 3):
    """URL을 읽어 JSON으로 돌려준다. 실패하면 잠시 쉬었다가 몇 번 더 시도한다."""
    hdrs = {
        "User-Agent": ua,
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
                body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body)
        except Exception as err:  # noqa: BLE001 - 어떤 네트워크 오류든 같은 방식으로 재시도
            last_err = err
            if attempt < tries - 1:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"요청 실패 {url} ({last_err})")


# ── 숫자·문장 도우미 ────────────────────────────────────────────────────
def to_num(value) -> float | None:
    """'49,574.63' / '-0.06' / '▲' 같은 문자열을 숫자로. 값이 없으면 None."""
    if value is None:
        return None
    text = str(value).replace(",", "").replace("%", "").replace("+", "").strip()
    if text in ("", "-", "—", "N/A", "null", "None"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def sign_dir(x: float | None) -> str:
    if x is None or abs(x) < 1e-12:
        return "flat"
    return "up" if x > 0 else "down"


def signed(x: float, nd: int = 2) -> str:
    """+1.23 / -0.06 형태(부호를 항상 붙임)."""
    if abs(x) < 0.5 * (10 ** -nd):
        x = 0.0
    return f"{x:+.{nd}f}"


def chg_text(change: float | None, ratio: float | None, nd: int = 2,
             space_after_arrow: bool = True) -> str:
    """'▲ 600.84 (+1.23%)' 형태의 등락 문구."""
    if change is None:
        return "—"
    ratio = 0.0 if ratio is None else ratio
    if abs(change) < 0.5 * (10 ** -nd):
        return f"{0:.{nd}f} (0.00%)"
    arrow = "▲" if change > 0 else "▼"
    gap = " " if space_after_arrow else ""
    return f"{arrow}{gap}{abs(change):,.{nd}f} ({signed(ratio, 2)}%)"


def ratio_of(item: dict) -> str:
    """chg 문구 '(…%)' 안의 등락률만 뽑는다. 없으면 '—'."""
    m = re.search(r"\(([+-]?\d+(?:\.\d+)?)%\)", str(item.get("chg", "")))
    return f"{m.group(1)}%" if m else "—"


# ── 미국증시 ────────────────────────────────────────────────────────────
def build_us_indices():
    data = fetch_json(URL_US_INDEX)
    by_code = {x.get("reutersCode"): x for x in data.get("datas", []) if x.get("reutersCode")}
    items, latest_dt = [], None

    for code, name in US_INDEX_NAMES:
        x = by_code.get(code)
        if not x:
            raise RuntimeError(f"미국 지수 응답에 {code} 없음")
        close = to_num(x.get("closePrice"))
        change = to_num(x.get("compareToPreviousClosePrice"))
        ratio = to_num(x.get("fluctuationsRatio"))
        if close is None or change is None:
            raise RuntimeError(f"{name} 값이 비어 있음")
        prev = close - change
        items.append({
            "name": name,
            "val": f"{close:,.2f}",
            "prev": f"{prev:,.2f}",
            "chg": chg_text(change, ratio, 2),
            "dir": sign_dir(change),
        })
        dt = _parse_iso(x.get("localTradedAt"))
        if dt and (latest_dt is None or dt > latest_dt):
            latest_dt = dt

    updated = _us_updated_text(latest_dt) if latest_dt else ""
    return items, updated


def _parse_iso(text) -> datetime.datetime | None:
    if not text:
        return None
    try:
        dt = datetime.datetime.fromisoformat(str(text).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=KST)
        return dt
    except ValueError:
        return None


def _us_updated_text(dt: datetime.datetime) -> str:
    """미국 정규장 16:00(현지) 마감을 한국시간(KST)으로 바꿔 표기.
    겨울(EST, UTC-5)이면 다음 날 06:00, 서머타임(EDT, UTC-4)이면 05:00.
    크리스마스 이브·추수감사절 다음 날처럼 13:00(현지) 조기 마감이면
    마지막 체결 시각이 16:00보다 이르므로 조기 마감으로 판별해 03:00/02:00 조기 마감 기준으로 쓴다."""
    off = dt.utcoffset()
    is_us_tz = off is not None and datetime.timedelta(hours=-5) <= off <= datetime.timedelta(hours=-4)
    early = is_us_tz and dt.hour < 16
    local_close = dt.replace(hour=13 if early else 16, minute=0, second=0, microsecond=0)
    kst_close = local_close.astimezone(KST)
    label = "조기 마감 기준" if early else "정규장 마감 기준"
    return (f"{kst_close:%Y.%m.%d} ({WEEKDAY_KR[kst_close.weekday()]}) "
            f"KST {kst_close.hour:02d}:00 {label}")


def _old_indicator(old_items, name: str):
    for it in old_items or []:
        if it.get("name") == name:
            return it
    return None


def _indicator(name, val, prev, chg, direction):
    return {"name": name, "val": val, "prev": prev, "chg": chg, "dir": direction}


def _yahoo_quotes(symbols):
    """Yahoo Finance v7 quote로 여러 종목의 시세·시가총액을 한 번에 읽는다.
    v7 API는 쿠키와 crumb이 있어야 응답하므로 쿠키를 받아 함께 보낸다."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    opener.addheaders = [
        ("User-Agent", UA_PC),
        ("Accept", "application/json, text/plain, */*"),
        ("Accept-Language", "ko-KR,ko;q=0.9,en;q=0.8"),
    ]
    try:
        opener.open(URL_YAHOO_COOKIE, timeout=15)  # 404여도 쿠키가 먼저 내려온다
    except Exception:  # noqa: BLE001
        pass
    with opener.open(URL_YAHOO_CRUMB, timeout=15) as resp:
        crumb = resp.read().decode("utf-8", "replace").strip()
    if not crumb:
        raise RuntimeError("Yahoo crumb 없음")
    query = urllib.parse.quote(",".join(symbols), safe=",")
    url = f"{URL_YAHOO_QUOTE}?symbols={query}&crumb={urllib.parse.quote(crumb)}"
    with opener.open(url, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    return (data.get("quoteResponse") or {}).get("result") or []


def build_us_top_stocks():
    """미국 시가총액 상위 20개 종목(시총 내림차순)."""
    quotes = _yahoo_quotes([sym for sym, _ in US_TOP_POOL])
    name_by_symbol = dict(US_TOP_POOL)
    rows = []
    for q in quotes:
        sym = q.get("symbol")
        cap = to_num(q.get("marketCap"))
        price = to_num(q.get("regularMarketPrice"))
        change = to_num(q.get("regularMarketChange"))
        ratio = to_num(q.get("regularMarketChangePercent"))
        if not sym or cap is None or price is None or change is None:
            continue
        rows.append((sym, cap, price, change, ratio or 0.0))
    if len(rows) < 20:
        raise RuntimeError(f"미국 시총 상위 후보가 20개 미만 ({len(rows)}개)")
    rows.sort(key=lambda r: r[1], reverse=True)

    items = []
    for i, (sym, cap, price, change, ratio) in enumerate(rows[:20]):
        if cap >= 1e12:
            cap_text = f"${cap / 1e12:.2f}T"
        else:
            cap_text = f"${cap / 1e9:,.0f}B"
        if abs(change) < 0.005:
            chg = "$0.00 (0.00%)"
        else:
            arrow = "▲" if change > 0 else "▼"
            chg = f"{arrow}${abs(change):,.2f} ({signed(ratio, 2)}%)"
        items.append({
            "rank": f"시총{i + 1}위",
            "name": name_by_symbol.get(sym, sym),
            "cap": cap_text,
            "val": f"${price:,.2f}",
            "chg": chg,
            "dir": sign_dir(change),
        })
    return items


def build_us_indicators(old_items=None):
    """미국 지표 6종. 항목 하나가 실패하면 그 항목만 기존 값을 유지한다."""
    old_items = old_items or []
    result: dict[str, dict] = {}

    # 1) VIX
    try:
        d = fetch_json(URL_VIX)
        x = (d.get("datas") or [{}])[0]
        close = to_num(x.get("closePrice"))
        change = to_num(x.get("compareToPreviousClosePrice"))
        ratio = to_num(x.get("fluctuationsRatio"))
        if close is None or change is None:
            raise RuntimeError("VIX 응답 비어 있음")
        result["VIX"] = _indicator(
            "VIX", f"{close:,.2f}({vix_rating_ko(close)})", f"{close - change:,.2f}",
            chg_text(change, ratio, 2), sign_dir(change))
    except Exception as err:  # noqa: BLE001
        log(f"VIX 수집 실패 → 기존 값 유지: {err}")
        if _old_indicator(old_items, "VIX"):
            result["VIX"] = _old_indicator(old_items, "VIX")

    # 2) CNN Fear & Greed
    try:
        d = fetch_json(URL_CNN_FEAR_GREED, headers={
            "Referer": "https://edition.cnn.com/markets/fear-and-greed",
            "Origin": "https://edition.cnn.com",
        })
        fg = d.get("fear_and_greed") or {}
        score = round(float(fg["score"]))
        prev_score = round(float(fg.get("previous_close", score)))
        rating_raw = str(fg.get("rating", "")).strip()
        rating = FG_RATING_KO.get(rating_raw.lower(), rating_raw or "—")
        diff = score - prev_score
        ratio = (diff / prev_score * 100.0) if prev_score else 0.0
        result["Fear & Greed"] = _indicator(
            "Fear & Greed", f"{score}({rating})", str(prev_score),
            chg_text(diff, ratio, 0), sign_dir(diff))
    except Exception as err:  # noqa: BLE001
        log(f"Fear & Greed 수집 실패 → 기존 값 유지: {err}")
        if _old_indicator(old_items, "Fear & Greed"):
            result["Fear & Greed"] = _old_indicator(old_items, "Fear & Greed")

    # 3) 미국채 10년 · 30년
    try:
        bonds = fetch_json(URL_BOND_USA)
        by_code = {b.get("reutersCode"): b for b in bonds if isinstance(b, dict)}
        for code, label in (("US10YT=RR", "미국채 10년"), ("US30YT=RR", "미국채 30년")):
            b = by_code.get(code)
            if not b:
                raise RuntimeError(f"{code} 없음")
            close = to_num(b.get("closePrice"))
            change = to_num(b.get("fluctuations"))
            ratio = to_num(b.get("fluctuationsRatio"))
            if close is None:
                raise RuntimeError(f"{label} 값이 비어 있음")
            change = 0.0 if change is None else change
            result[label] = _indicator(
                label, f"{close:.3f}%", f"{close - change:.3f}%",
                chg_text(change, ratio, 3), sign_dir(change))
    except Exception as err:  # noqa: BLE001
        log(f"미국채 금리 수집 실패 → 기존 값 유지: {err}")
        for label in ("미국채 10년", "미국채 30년"):
            if label not in result and _old_indicator(old_items, label):
                result[label] = _old_indicator(old_items, label)

    # 4) 원/달러 환율 (하나은행 고시 기준)
    try:
        d = fetch_json(URL_FX_USDKRW)
        info = d.get("exchangeInfo") or {}
        close = to_num(info.get("closePrice"))
        change = to_num(info.get("fluctuations"))
        ratio = to_num(info.get("fluctuationsRatio"))
        if close is None:
            raise RuntimeError("환율 응답 비어 있음")
        change = 0.0 if change is None else change
        result["원/달러 환율"] = _indicator(
            "원/달러 환율", f"{close:,.1f}원", f"{close - change:,.1f}",
            chg_text(change, ratio, 1), sign_dir(change))
    except Exception as err:  # noqa: BLE001
        log(f"환율 수집 실패 → 기존 값 유지: {err}")
        if _old_indicator(old_items, "원/달러 환율"):
            result["원/달러 환율"] = _old_indicator(old_items, "원/달러 환율")

    # 5) WTI 유가 — 네이버가 전일 대비를 안 줄 때("-")는 종가만 표시한다.
    try:
        close = change = ratio = None
        try:
            poll = fetch_json(URL_WTI_POLL)
            for x in poll.get("datas", []):
                if x.get("reutersCode") == "CLcv1":
                    close = to_num(x.get("closePrice"))
                    change = to_num(x.get("fluctuations"))
                    ratio = to_num(x.get("fluctuationsRatio"))
                    break
        except Exception:  # noqa: BLE001 - 실패해도 상세 API로 다시 시도
            pass
        if close is None:
            d = fetch_json(URL_WTI_DETAIL)
            close = to_num(d.get("closePrice"))
            change = to_num(d.get("fluctuations"))
            ratio = to_num(d.get("fluctuationsRatio"))
        if close is None:
            raise RuntimeError("WTI 응답 비어 있음")
        if change is None:
            result["WTI 유가"] = _indicator(
                "WTI 유가", f"${close:,.2f}", "", "전일 대비 —", "flat")
        else:
            result["WTI 유가"] = _indicator(
                "WTI 유가", f"${close:,.2f}", f"${close - change:,.2f}",
                chg_text(change, ratio, 2), sign_dir(change))
    except Exception as err:  # noqa: BLE001
        log(f"WTI 수집 실패 → 기존 값 유지: {err}")
        if _old_indicator(old_items, "WTI 유가"):
            result["WTI 유가"] = _old_indicator(old_items, "WTI 유가")

    # 피클 미국증시 탭 3열×2행 순서와 동일: VIX · F&G / WTI · 10년 / 30년 · 환율
    order = ["VIX", "Fear & Greed", "WTI 유가", "미국채 10년", "미국채 30년", "원/달러 환율"]
    return [result[k] for k in order if k in result]


# ── 국내증시 ────────────────────────────────────────────────────────────
def build_kr_indices():
    data = fetch_json(URL_KR_INDEX)
    by_code = {x.get("itemCode"): x for x in data.get("datas", []) if x.get("itemCode")}
    items, latest_dt = [], None

    for code, name in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        x = by_code.get(code)
        if not x:
            raise RuntimeError(f"국내 지수 응답에 {code} 없음")
        close = to_num(x.get("closePrice"))
        change = to_num(x.get("compareToPreviousClosePrice"))
        ratio = to_num(x.get("fluctuationsRatio"))
        if close is None or change is None:
            raise RuntimeError(f"{name} 값이 비어 있음")
        items.append({
            "name": name,
            "val": f"{close:,.2f}",
            "prev": f"{close - change:,.2f}",
            "chg": chg_text(change, ratio, 2),
            "dir": sign_dir(change),
        })
        dt = _parse_iso(x.get("localTradedAt"))
        if dt and (latest_dt is None or dt > latest_dt):
            latest_dt = dt

    updated, bizdate = "", ""
    if latest_dt:
        kst_dt = latest_dt.astimezone(KST)
        updated = (f"{kst_dt:%Y.%m.%d} ({WEEKDAY_KR[kst_dt.weekday()]}) "
                   f"15:30 정규장 마감 기준")
        bizdate = f"{kst_dt:%Y%m%d}"
    return items, updated, bizdate


def _flow_item(name: str, won: float, chg: str) -> dict:
    """원 단위 순매수 금액을 피클 국내증시 카드와 같은 '▲ 15,424억' / '▼ 11,799억' 표기로."""
    eok = abs(won) / 1e8
    if eok < 1:
        val = "0억"
    else:
        val = f"{'▲' if won > 0 else '▼'} {eok:,.0f}억"
    return {"name": name, "val": val, "prev": "", "chg": chg, "dir": sign_dir(won)}


def build_kr_flows(bizdate: str):
    """코스피 투자자별 매매동향(개인·외국인·기관)과 외국인 연속 매수/매도 일수."""
    data = fetch_json(URL_KR_TREND.format(bizdate=bizdate))
    content = data.get("content") if isinstance(data, dict) else data
    if not content:
        raise RuntimeError("투자자별 매매동향 응답이 비어 있음")

    def split_amounts(day):
        amounts = {}
        for row in day.get("netAmounts") or []:
            code = str(row.get("investorGubun"))
            amounts[code] = to_num(row.get("diffValue")) or 0.0
        individual = amounts.get("8000", 0.0)
        foreign = amounts.get("9000", 0.0) + amounts.get("9001", 0.0)
        institution = sum(amounts.get(k, 0.0) for k in
                          ("1000", "2000", "3000", "3100", "4000", "5000", "6000", "7000"))
        return individual, foreign, institution

    individual, foreign, institution = split_amounts(content[0])

    # 외국인 연속 순매도/순매수 일수 계산 (최신일부터 이어지는 동안)
    streak = 0
    foreign_vals = [split_amounts(day)[1] for day in content]
    if foreign_vals:
        sign = 1 if foreign_vals[0] >= 0 else -1
        for v in foreign_vals:
            if (v >= 0 and sign > 0) or (v < 0 and sign < 0):
                streak += 1
            else:
                break
        if abs(foreign_vals[0]) < 1:
            streak = 0

    def conn(cnt: int, positive: bool) -> str:
        word = "순매수" if positive else "순매도"
        return f"{cnt}일째 {word}" if cnt >= 2 else word

    return [
        _flow_item("코스피 개인", individual, "순매수" if individual > 0 else "순매도" if individual < 0 else "보합"),
        _flow_item("코스피 외국인", foreign, conn(streak, foreign >= 0)),
        _flow_item("코스피 기관", institution, "순매수" if institution > 0 else "순매도" if institution < 0 else "보합"),
    ]


PREFERRED_NAME_RE = re.compile(r"(?:\d*우B?|우선주)$")


def build_kr_top_stocks():
    """코스피 보통주 시가총액 1~20위."""
    data = fetch_json(
        URL_KR_TOP,
        headers={"Referer": "https://m.stock.naver.com/"},
        ua=UA_MOBILE,
    )
    stocks = data.get("stocks") or []
    picked = []
    for s in stocks:
        name = str(s.get("stockName") or "")
        code = str(s.get("itemCode") or "")
        if not name or not code:
            continue
        # 우선주 제외: 이름이 '우/우B/우선주'로 끝나거나 종목코드가 0으로 끝나지 않는 종목
        if PREFERRED_NAME_RE.search(name) or not code.endswith("0"):
            continue
        picked.append(s)
        if len(picked) == 20:
            break
    if len(picked) < 20:
        raise RuntimeError("시가총액 상위 종목이 20개 미만")

    items = []
    for i, s in enumerate(picked):
        close = to_num(s.get("closePrice"))
        change = to_num(s.get("compareToPreviousClosePrice"))
        ratio = to_num(s.get("fluctuationsRatio"))
        raw_cap = to_num(s.get("marketValueRaw"))
        if close is None or change is None or raw_cap is None:
            raise RuntimeError(f"{s.get('stockName')} 값이 비어 있음")
        cap_jo = raw_cap / 1e12
        cap_text = f"{cap_jo:,.1f}조" if cap_jo < 100 else f"{cap_jo:,.0f}조"
        items.append({
            "rank": f"시총{i + 1}위",
            "name": s.get("stockName"),
            "cap": cap_text,
            "price": f"{close:,.0f}",
            "chg": chg_text(change, ratio, 0, space_after_arrow=False),
            "dir": sign_dir(change),
        })
    return items


# ── 경제지표 캘린더 · 미국 실적 ─────────────────────────────────────────
def _month_span(today: datetime.date) -> tuple[datetime.date, datetime.date]:
    """오늘이 속한 달의 1일과 다음 달의 마지막 날."""
    first = today.replace(day=1)
    if first.month == 12:
        after = datetime.date(first.year + 1, 2, 1)
    else:
        after = datetime.date(first.year, first.month + 2, 1)
    return first, after - datetime.timedelta(days=1)


def _when_text(start: datetime.date, end: datetime.date | None, time_text: str) -> str:
    if end and end != start:
        return f"{start:%m/%d}~{end:%d}"
    return f"{start:%m/%d} {time_text}".strip()


def _load_event_list(path: pathlib.Path, label: str) -> list:
    if not path.exists():
        raise FileNotFoundError(f"scripts/{label} 없음")
    events = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(events, list):
        raise ValueError(f"scripts/{label} 형식이 목록이 아님")
    return events


def _dday_status(start: datetime.date, today: datetime.date) -> tuple[str, bool]:
    days = (start - today).days
    if days > 0:
        return f"D-{days}", False
    return "D-DAY", True


def build_macro_calendar(today: datetime.date | None = None):
    """경제지표 일정을 '당월·다음달 예정'(upcoming)과 '지난 발표 기록'(past)으로 나눈다."""
    today = today or datetime.datetime.now(KST).date()
    events = _load_event_list(EVENTS_PATH, "events.json")
    _, month_end = _month_span(today)
    past_floor = today - datetime.timedelta(days=62)

    upcoming_rows, past_rows = [], []
    for ev in events:
        try:
            start = datetime.date.fromisoformat(ev["date"])
        except Exception:  # noqa: BLE001 - 날짜가 없는 줄은 건너뛴다
            continue
        name = str(ev.get("name") or "").strip()
        if not name:
            continue
        try:
            end = datetime.date.fromisoformat(ev["end"]) if ev.get("end") else None
        except ValueError:
            end = None
        last_day = end or start
        time_text = str(ev.get("time") or "").strip()
        when = _when_text(start, end, time_text)

        if last_day < today:
            # 지난 일정은 결과·상태와 함께 hub_macro_past로 (최근 2개월분만)
            if start >= past_floor:
                result = str(ev.get("result") or "").strip() or "발표 완료"
                past_rows.append((start, {
                    "date": f"{start:%Y-%m-%d}",
                    "when": when,
                    "name": name,
                    "result": result,
                }))
            continue

        # 예정 표에는 당월·다음달 일정만 올린다.
        if start > month_end:
            continue
        status, is_today = _dday_status(start, today)
        upcoming_rows.append((start, {
            "month": f"{start.year}년 {start.month}월",
            "date": f"{start:%Y-%m-%d}",
            "when": when,
            "name": name,
            "status": status,
            "today": is_today,
        }))

    upcoming_rows.sort(key=lambda r: r[0])
    past_rows.sort(key=lambda r: r[0], reverse=True)
    return [r[1] for r in upcoming_rows], [r[1] for r in past_rows]


def build_us_earnings(today: datetime.date | None = None) -> dict:
    """미국 주요 기업 실적 일정(예정)과 최근 발표 결과."""
    today = today or datetime.datetime.now(KST).date()
    events = _load_event_list(US_EARNINGS_PATH, "us_earnings.json")
    horizon = today + datetime.timedelta(days=92)
    recent_floor = today - datetime.timedelta(days=45)

    upcoming_rows, recent_rows = [], []
    for ev in events:
        try:
            start = datetime.date.fromisoformat(ev["date"])
        except Exception:  # noqa: BLE001
            continue
        name = str(ev.get("name") or "").strip()
        if not name:
            continue
        time_text = str(ev.get("time") or "").strip()
        when = _when_text(start, None, time_text)

        if start < today:
            if start >= recent_floor:
                result = str(ev.get("result") or "").strip() or "발표 완료"
                recent_rows.append((start, {"when": when, "name": name, "result": result}))
            continue

        if start > horizon:
            continue
        status, is_today = _dday_status(start, today)
        upcoming_rows.append((start, {
            "when": when,
            "name": name,
            "status": status,
            "today": is_today,
        }))

    upcoming_rows.sort(key=lambda r: r[0])
    recent_rows.sort(key=lambda r: r[0], reverse=True)
    return {
        "updated_at": datetime.datetime.now(KST).isoformat(timespec="seconds"),
        "upcoming": [r[1] for r in upcoming_rows],
        "recent": [r[1] for r in recent_rows],
    }


# ── 자동 요약 문구 (숫자만 보고 만드는 사실 문장) ───────────────────────
def _find(items, name):
    for it in items or []:
        if it.get("name") == name:
            return it
    return None


def make_us_summary(indices, indicators):
    dirs = [x.get("dir") for x in indices]
    if dirs and all(d == "up" for d in dirs):
        mood, mdir, banner = "일제히 상승", "up", "3대 지수 동반 상승 마감"
    elif dirs and all(d == "down" for d in dirs):
        mood, mdir, banner = "일제히 하락", "down", "3대 지수 동반 하락 마감"
    else:
        mood, mdir, banner = "혼조", "flat", "3대 지수 혼조 마감"

    by_name = {x["name"]: x for x in indices}
    dow, nas = by_name.get("다우존스"), (by_name.get("나스닥 종합") or by_name.get("나스닥"))
    sub_bits = []
    if dow:
        sub_bits.append(f"다우 {ratio_of(dow)}")
    if nas:
        sub_bits.append(f"나스닥 {ratio_of(nas)}")
    headline = {"sub": " · ".join(sub_bits), "mood": mood, "dir": mdir}

    idx_line = " · ".join(f"{x['name']} {ratio_of(x)}" for x in indices)
    vix, fg = _find(indicators, "VIX"), _find(indicators, "Fear & Greed")
    y10, y30 = _find(indicators, "미국채 10년"), _find(indicators, "미국채 30년")
    fx, wti = _find(indicators, "원/달러 환율"), _find(indicators, "WTI 유가")

    points = []
    if idx_line:
        points.append(idx_line)
    if vix:
        points.append(f"VIX {vix['val']} ({ratio_of(vix)})")
    if fx or wti:
        points.append(" · ".join(
            part for part in (
                f"원/달러 {fx['val']}" if fx else "",
                f"WTI {wti['val']}" if wti else "",
            ) if part
        ))

    issues = []
    if vix:
        issues.append(f"VIX {vix['val']} ({ratio_of(vix)})")
    if y10 or y30:
        issues.append(" · ".join(
            part for part in (
                f"미 10년물 {y10['val']}" if y10 else "",
                f"30년 {y30['val']}" if y30 else "",
            ) if part
        ))
    if fx or wti:
        issues.append(" · ".join(
            part for part in (
                f"원/달러 {fx['val']}" if fx else "",
                f"WTI {wti['val']}" if wti else "",
            ) if part
        ))

    conclusion = {"banner": banner, "points": points}
    return headline, conclusion, issues


def make_kr_summary(indices, flows, top_stocks):
    by_name = {x["name"]: x for x in indices}
    kospi, kosdaq = by_name.get("코스피"), by_name.get("코스닥")
    k_dir = (kospi or {}).get("dir", "flat")
    q_dir = (kosdaq or {}).get("dir", "flat")
    word = {"up": "상승", "down": "하락", "flat": "보합"}
    if k_dir == q_dir:
        mood = "동반 " + word[k_dir] if k_dir in ("up", "down") else "보합"
    else:
        mood = f"코스피 {word[k_dir]}\n코스닥 {word[q_dir]}"
    sub = " · ".join(x for x in (
        f"코스피 {ratio_of(kospi)}" if kospi else "",
        f"코스닥 {ratio_of(kosdaq)}" if kosdaq else "",
    ) if x)
    headline = {"sub": sub, "mood": mood, "dir": k_dir}

    if k_dir == q_dir and k_dir == "up":
        banner = "코스피·코스닥 동반 상승 마감"
    elif k_dir == q_dir and k_dir == "down":
        banner = "코스피·코스닥 동반 하락 마감"
    elif kospi and kosdaq:
        banner = f"코스피 {word[k_dir]} · 코스닥 {word[q_dir]} 마감"
    else:
        banner = ""

    points = []
    if kospi and kosdaq:
        points.append(f"코스피 {kospi['val']} ({ratio_of(kospi)}) · "
                      f"코스닥 {kosdaq['val']} ({ratio_of(kosdaq)})")
    if flows:
        bits = []
        for f in flows:
            short = f["name"].replace("코스피 ", "")
            bits.append(f"{short} {f['val']}")
        points.append(" · ".join(bits))
    if top_stocks:
        points.append("시총 1~3위: " + " · ".join(s["name"] for s in top_stocks[:3]))

    conclusion = {"banner": banner, "points": points}
    return headline, conclusion


# ── 저장 ────────────────────────────────────────────────────────────────
def load_existing() -> dict:
    if not DATA_PATH.exists():
        return {}
    try:
        data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as err:  # noqa: BLE001
        raise SystemExit(f"기존 {DATA_PATH}를 읽지 못했습니다: {err}")


def save_atomic(data: dict) -> None:
    """임시 파일에 먼저 쓰고 바꿔치기 → 도중에 죽어도 원본이 깨지지 않는다."""
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_PATH.with_suffix(".json.tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    json.loads(text)  # 한 번 더 검증
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, DATA_PATH)


VALID_MODES = ("us", "kr", "macro", "all")
MODE_LABELS = {
    "us": "미국증시·미국 실적",
    "kr": "국내증시",
    "macro": "경제지표 캘린더",
    "all": "전체",
}


def parse_mode(argv=None) -> str:
    """--mode 인자 → 환경변수 MARKET_MODE → 기본 'all' 순서로 모드를 정한다."""
    parser = argparse.ArgumentParser(description="3분증시 데이터 수집")
    parser.add_argument(
        "--mode", choices=VALID_MODES, default=None,
        help="갱신 범위: us(미국증시·실적) / kr(국내증시) / macro(경제지표 캘린더) / all(전체). "
             "생략하면 환경변수 MARKET_MODE, 그것도 없으면 all",
    )
    args = parser.parse_args(argv)
    mode = (args.mode or os.environ.get("MARKET_MODE") or "all").strip().lower()
    if mode not in VALID_MODES:
        log(f"알 수 없는 MARKET_MODE '{mode}' → all로 진행")
        mode = "all"
    return mode


def update_us(old: dict, new: dict) -> int:
    """미국증시 3대 지수·지표 + 미국 실적 + 미국 시총 1~20위 + 미국증시 요약."""
    ok = 0

    # 1) 미국 3대 지수
    try:
        items, updated = build_us_indices()
        new["hub_us_indices"] = items
        if updated:
            new["hub_us_updated"] = updated
        ok += 1
        log("미국 3대 지수 갱신: " + ", ".join(f"{x['name']} {x['val']}" for x in items))
    except Exception as err:  # noqa: BLE001
        log(f"미국 3대 지수 실패 → 기존 값 유지: {err}")

    # 2) 미국 지표
    try:
        items = build_us_indicators(old.get("hub_us_indicators"))
        if items:
            new["hub_us_indicators"] = items
            ok += 1
            log("미국 지표 갱신: " + ", ".join(f"{x['name']} {x['val']}" for x in items))
    except Exception as err:  # noqa: BLE001
        log(f"미국 지표 실패 → 기존 값 유지: {err}")

    # 3) 미국 주요 기업 실적 일정·최근 발표 결과
    try:
        earnings = build_us_earnings()
        new["hub_us_earnings"] = earnings
        ok += 1
        log("미국 실적 갱신: 예정 "
            f"{len(earnings.get('upcoming', []))}건 · 최근 발표 {len(earnings.get('recent', []))}건")
    except Exception as err:  # noqa: BLE001
        log(f"미국 실적 실패 → 기존 값 유지: {err}")

    # 4) 미국 시가총액 상위 20개 종목
    try:
        tops = build_us_top_stocks()
        new["hub_us_top_stocks"] = tops
        ok += 1
        log("미국 시총 1~20위 갱신: " + ", ".join(f"{x['name']} {x['cap']}" for x in tops))
    except Exception as err:  # noqa: BLE001
        log(f"미국 시총 1~20위 실패 → 기존 값 유지: {err}")

    # 5) 숫자로 만드는 자동 요약(헤드라인·결론·체크포인트)
    if new.get("hub_us_indices") and new.get("hub_us_indicators"):
        try:
            headline, conclusion, issues = make_us_summary(
                new["hub_us_indices"], new["hub_us_indicators"])
            new["hub_us_headline"] = headline
            new["hub_us_conclusion"] = conclusion
            new["hub_us_issues"] = issues
            log("미국증시 요약 문구 갱신")
        except Exception as err:  # noqa: BLE001
            log(f"미국증시 요약 문구 실패 → 기존 값 유지: {err}")

    return ok


def update_kr(old: dict, new: dict) -> int:
    """국내증시 지수·수급·시총 1~20위 + 국내증시 요약."""
    ok = 0
    bizdate = ""

    # 1) 국내 지수
    try:
        items, updated, bizdate = build_kr_indices()
        new["hub_kr_indices"] = items
        if updated:
            new["hub_kr_updated"] = updated
        ok += 1
        log("국내 지수 갱신: " + ", ".join(f"{x['name']} {x['val']}" for x in items))
    except Exception as err:  # noqa: BLE001
        log(f"국내 지수 실패 → 기존 값 유지: {err}")

    # 2) 투자자별 수급
    if bizdate:
        try:
            flows = build_kr_flows(bizdate)
            new["hub_kr_indicators"] = flows
            ok += 1
            log("수급 갱신: " + ", ".join(f"{x['name']} {x['val']}({x['chg']})" for x in flows))
        except Exception as err:  # noqa: BLE001
            log(f"수급 실패 → 기존 값 유지: {err}")

    # 3) 시총 1~20위
    try:
        tops = build_kr_top_stocks()
        new["hub_kr_top_stocks"] = tops
        ok += 1
        log("시총 1~20위 갱신: " + ", ".join(f"{x['name']} {x.get('price', x.get('val'))}" for x in tops))
    except Exception as err:  # noqa: BLE001
        log(f"시총 1~20위 실패 → 기존 값 유지: {err}")

    # 4) 숫자로 만드는 자동 요약
    if new.get("hub_kr_indices"):
        try:
            headline, conclusion = make_kr_summary(
                new["hub_kr_indices"], new.get("hub_kr_indicators"), new.get("hub_kr_top_stocks"))
            new["hub_kr_headline"] = headline
            new["hub_kr_conclusion"] = conclusion
            log("국내증시 요약 문구 갱신")
        except Exception as err:  # noqa: BLE001
            log(f"국내증시 요약 문구 실패 → 기존 값 유지: {err}")

    return ok


def link_macro_briefings(upcoming: list, past: list, briefings) -> tuple[list, list]:
    """지난 발표 항목에 시트별 브리핑(hub_macro_briefings) 링크 여부를 표시한다."""
    keys = set()
    for b in briefings or []:
        if isinstance(b, dict) and b.get("date") and b.get("name"):
            keys.add((str(b["date"]), str(b["name"])))
    for row in past:
        if (str(row.get("date", "")), str(row.get("name", ""))) in keys:
            row["has_briefing"] = True
    return upcoming, past


def update_macro(old: dict, new: dict) -> int:
    """경제지표 캘린더만 갱신한다. 미국·국내 증시 수치는 건드리지 않는다."""
    ok = 0
    try:
        upcoming, past = build_macro_calendar()
        upcoming, past = link_macro_briefings(upcoming, past, new.get("hub_macro_briefings"))
        new["hub_macro_upcoming"] = upcoming
        new["hub_macro_past"] = past
        ok += 1
        log(f"경제지표 캘린더 갱신: 예정 {len(upcoming)}건 · 지난 기록 {len(past)}건")
    except Exception as err:  # noqa: BLE001
        log(f"경제지표 캘린더 실패 → 기존 값 유지: {err}")
    return ok


def main(argv=None) -> int:
    # 2026-12-21: GitHub Actions의 push/schedule 자동 실행은 피클 브리핑이 동기화한
    # market.json(해외ETF·정리 요약 포함)을 덮어쓰지 않도록 건너뛴다.
    # 2026-12-26: 수동 workflow_dispatch(run_etf=true 테스트 등)도 fetch_market.py가 mode=all로
    # 돌아 피클 확정값(Top20·조기 마감·수급 억 단위·정리 문구)을 덮어썼던 사고가 있어 함께 건너뛴다.
    # (자동 수집이 꼭 필요할 때만 workflow에서 MARKET_ALLOW_AUTO=1 또는 --mode <us|kr|macro>로 실행 · 로컬 실행은 그대로 갱신)
    args_for_check = sys.argv[1:] if argv is None else list(argv)
    if (os.environ.get("GITHUB_EVENT_NAME") in ("push", "schedule", "workflow_dispatch")
            and os.environ.get("MARKET_ALLOW_AUTO") != "1"
            and not any(str(a) == "--mode" or str(a).startswith("--mode=") for a in args_for_check)):
        log("GitHub Actions 자동 갱신은 건너뜁니다 — 피클이 동기화한 market.json을 보존합니다.")
        return 0
    mode = parse_mode(argv)
    log(f"갱신 모드: {mode} ({MODE_LABELS[mode]})")
    old = load_existing()
    new = dict(old)
    now = datetime.datetime.now(KST).isoformat(timespec="seconds")
    ok = 0

    if mode in ("us", "all"):
        n = update_us(old, new)
        if n:
            new["hub_us_updated_at"] = now
        ok += n

    if mode in ("kr", "all"):
        n = update_kr(old, new)
        if n:
            new["hub_kr_updated_at"] = now
        ok += n

    if mode in ("macro", "all"):
        n = update_macro(old, new)
        if n:
            new["hub_macro_updated_at"] = now
        ok += n

    if ok == 0:
        log(f"[{mode}] 모든 수집에 실패했습니다. 기존 market.json을 그대로 둡니다.")
        return 1

    new["schema"] = new.get("schema", 1)
    new["updated_at"] = now
    save_atomic(new)
    log(f"저장 완료: {DATA_PATH} · 모드 {mode} · 성공 {ok}개 항목")
    return 0


if __name__ == "__main__":
    sys.exit(main())
