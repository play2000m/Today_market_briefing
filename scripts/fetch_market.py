#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
증시 브리핑 앱 데이터 수집 스크립트 (표준 라이브러리만 사용, API 키 불필요)

네이버 증권 공개 API에서 아래 값을 읽어 web/data/market.json을 갱신한다.

  - 미국 3대 지수 (다우존스 · S&P 500 · 나스닥)
  - VIX, CNN Fear & Greed, 미국채 10년·30년 금리, 원/달러 환율, WTI 유가
  - 코스피 · 코스닥 지수와 투자자별(개인·외국인·기관) 순매수·순매도
  - 코스피 시가총액 1~3위 종목(보통주)
  - scripts/events.json의 경제지표 일정 D-day 계산

원리는 간단하다.
  1) 기존 web/data/market.json을 읽는다.
  2) 항목별로 새 값을 받아온다. 하나라도 실패하면 그 항목은 기존 값을 그대로 둔다.
  3) 모든 항목을 다 합쳐 임시 파일에 쓰고, 문제가 없을 때만 원본 파일과 바꿔치기한다.
     (중간에 끊겨도 JSON이 깨지지 않는다)

실행:
    python3 scripts/fetch_market.py
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "web" / "data" / "market.json"
EVENTS_PATH = ROOT / "scripts" / "events.json"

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
URL_KR_INDEX = "https://polling.finance.naver.com/api/realtime/domestic/index/KOSPI,KOSDAQ"
URL_KR_TREND = (
    "https://stock.naver.com/api/domestic/market/trend/daily"
    "?tradeType=KRX&marketType=KOSPI&bizdate={bizdate}&startIdx=0&pageSize=20"
)
URL_KR_TOP = "https://m.stock.naver.com/api/stocks/marketValue/KOSPI?page=1&pageSize=15"

US_INDEX_NAMES = [(".DJI", "다우존스"), (".INX", "S&P 500"), (".IXIC", "나스닥")]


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
    겨울(EST, UTC-5)이면 다음 날 06:00, 서머타임(EDT, UTC-4)이면 05:00."""
    local_close = dt.replace(hour=16, minute=0, second=0, microsecond=0)
    kst_close = local_close.astimezone(KST)
    return (f"{kst_close:%Y.%m.%d} ({WEEKDAY_KR[kst_close.weekday()]}) "
            f"KST {kst_close.hour:02d}:00 정규장 마감 기준")


def _old_indicator(old_items, name: str):
    for it in old_items or []:
        if it.get("name") == name:
            return it
    return None


def _indicator(name, val, prev, chg, direction):
    return {"name": name, "val": val, "prev": prev, "chg": chg, "dir": direction}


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
            "VIX", f"{close:,.2f}", f"{close - change:,.2f}",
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
        rating = str(fg.get("rating", "")).strip().title() or "—"
        diff = score - prev_score
        ratio = (diff / prev_score * 100.0) if prev_score else 0.0
        result["Fear & Greed"] = _indicator(
            "Fear & Greed", f"{score} · {rating}", str(prev_score),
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

    order = ["VIX", "Fear & Greed", "미국채 10년", "미국채 30년", "원/달러 환율", "WTI 유가"]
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
    """원 단위 순매수 금액을 '-6,043억' / '+2.64조' 표기로."""
    eok = won / 1e8
    if abs(eok) >= 10000:
        val = f"{'+' if eok > 0 else '-'}{abs(eok) / 10000:,.2f}조"
    else:
        val = f"{eok:+,.0f}억" if abs(eok) >= 1 else "0억"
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
    """코스피 보통주 시가총액 1~3위."""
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
        if len(picked) == 3:
            break
    if len(picked) < 3:
        raise RuntimeError("시가총액 상위 종목이 3개 미만")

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
            "val": f"{close:,.0f}",
            "cap": cap_text,
            "chg": chg_text(change, ratio, 0, space_after_arrow=False),
            "dir": sign_dir(change),
        })
    return items


# ── 경제지표 D-day ──────────────────────────────────────────────────────
def build_upcoming(today: datetime.date | None = None):
    today = today or datetime.datetime.now(KST).date()
    if not EVENTS_PATH.exists():
        raise FileNotFoundError("scripts/events.json 없음")
    events = json.loads(EVENTS_PATH.read_text(encoding="utf-8"))
    out = []
    for ev in events:
        start = datetime.date.fromisoformat(ev["date"])
        end = datetime.date.fromisoformat(ev["end"]) if ev.get("end") else None
        last_day = end or start
        if last_day < today:
            continue  # 지난 일정은 뺀다
        time_text = str(ev.get("time") or "").strip()
        if end and end != start:
            when = f"{start:%m/%d}~{end:%d}"
        else:
            when = f"{start:%m/%d} {time_text}".strip()
        days = (start - today).days
        if days > 0:
            status, is_today = f"D-{days}", False
        else:
            status, is_today = "D-DAY", True
        out.append({
            "when": when,
            "name": ev["name"],
            "status": status,
            "today": is_today,
        })
    return out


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
    dow, nas = by_name.get("다우존스"), by_name.get("나스닥")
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
        points.append("시총 1~3위: " + " · ".join(s["name"] for s in top_stocks))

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


def main() -> int:
    old = load_existing()
    new = dict(old)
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

    # 3) 국내 지수 + 수급
    bizdate = ""
    try:
        items, updated, bizdate = build_kr_indices()
        new["hub_kr_indices"] = items
        if updated:
            new["hub_kr_updated"] = updated
        ok += 1
        log("국내 지수 갱신: " + ", ".join(f"{x['name']} {x['val']}" for x in items))
    except Exception as err:  # noqa: BLE001
        log(f"국내 지수 실패 → 기존 값 유지: {err}")

    if bizdate:
        try:
            flows = build_kr_flows(bizdate)
            new["hub_kr_indicators"] = flows
            ok += 1
            log("수급 갱신: " + ", ".join(f"{x['name']} {x['val']}({x['chg']})" for x in flows))
        except Exception as err:  # noqa: BLE001
            log(f"수급 실패 → 기존 값 유지: {err}")

    # 4) 시총 1~3위
    try:
        tops = build_kr_top_stocks()
        new["hub_kr_top_stocks"] = tops
        ok += 1
        log("시총 1~3위 갱신: " + ", ".join(f"{x['name']} {x['val']}" for x in tops))
    except Exception as err:  # noqa: BLE001
        log(f"시총 1~3위 실패 → 기존 값 유지: {err}")

    # 5) 경제지표 D-day
    try:
        upcoming = build_upcoming()
        new["hub_macro_upcoming"] = upcoming
        ok += 1
        log("경제지표 D-day 갱신: " + ", ".join(f"{x['name']}({x['status']})" for x in upcoming))
    except Exception as err:  # noqa: BLE001
        log(f"경제지표 D-day 실패 → 기존 값 유지: {err}")

    # 6) 숫자로 만드는 자동 요약(헤드라인·결론·체크포인트)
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

    if new.get("hub_kr_indices"):
        try:
            headline, conclusion = make_kr_summary(
                new["hub_kr_indices"], new.get("hub_kr_indicators"), new.get("hub_kr_top_stocks"))
            new["hub_kr_headline"] = headline
            new["hub_kr_conclusion"] = conclusion
            log("국내증시 요약 문구 갱신")
        except Exception as err:  # noqa: BLE001
            log(f"국내증시 요약 문구 실패 → 기존 값 유지: {err}")

    if ok == 0:
        log("모든 수집에 실패했습니다. 기존 market.json을 그대로 둡니다.")
        return 1

    new["schema"] = new.get("schema", 1)
    new["updated_at"] = datetime.datetime.now(KST).isoformat(timespec="seconds")
    save_atomic(new)
    log(f"저장 완료: {DATA_PATH} (성공 {ok}개 항목)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
