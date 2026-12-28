#!/usr/bin/env python3
"""
국내 상장 미국/글로벌 해외주식형 ETF 시총 상위 100종(기본값, --limit 로 조정 가능)의
'미국 정규장 마감 기준 이론 예상가' 계산 스크립트

흐름
1) 네이버 증권 ETF 목록 API에서 etfTabCode == 4 (해외주식형) 목록을 가져온다.
2) 레버리지·인버스·합성·선물 및 비미국 단독 국가(차이나·인도·베트남·일본·유럽 등) ETF를 제외하고
   시총(marketSum, 억원) 내림차순 상위 N종(기본 100, `--limit` 으로 조정)을 고른다.
   실행할 때마다 최신 marketSum 기준으로 다시 정렬하고 rank 1..N 을 새로 매긴다.
3) etfin.kr/etf/{code} 의 data-testid="etf-holding-row" 행에서 구성종목·비중(TOP 50)을 파싱한다.
   주당 분배금(배당)은 finance.koreacharts.com/etf/{code}.html 의 한국예탁결제원 ETF 분배금
   공식 데이터에서 분배 기준일·1좌당 분배금·실제 지급일·지급 완료/예정 상태를 파싱한다.
   (etfin.kr 의 etf-distributions 는 날짜가 분배락일이고 금액도 '락 비율로 계산한 추정값'이라
    공시 금액과 1~8원 달라서 분배금에는 쓰지 않는다.)
   오늘(Asia/Seoul) 기준 지급 예정이거나 지급일이 아직 지나지 않은 분배는 div_upcoming,
   지급일이 지난 분배는 지급일 최신순 최근 3건까지 div_history 로 저장한다.
   차트용 1년 일봉 종가는 fchart.stock.naver.com/sise.nhn(symbol={code}, timeframe=day, count=380)을
   병렬 조회해 최근 최대 370거래일 종가를 정수 배열 closes 로 저장한다(앞쪽 120거래일은 120일선
   계산용 버퍼). 미니앱 JS가 MA30/60/120을 계산해 최근 250거래일(약 1년) 구간을 그리고,
   chart_dates(구간 시작·종료일 ISO)와 ret_1y(구간 수익률 %, 상장 1년 미만은 상장 후 수익률),
   month_ticks(구간 안 매월 첫 거래일 [창 인덱스, "M월"] 목록)를 함께 저장한다.
4) 네이버 m.stock integration API 의 etfKeyIndicator(전일 종가 기준 NAV·괴리율·dividendYieldTtm)로
   전일 종가 괴리율 disparate_rate = (전일 종가 - 전일 NAV) / 전일 NAV * 100 을 구한다.
5) 야후 파이낸스 chart API(range=5d, interval=1d)로 각 구성종목의 '직전 미국 정규장(us_date)' 종가
   등락률을 구한다. 티커별 등락률은 메모리 내 dict 캐시로 1번만 조회한다.
   - KRW=X 원/달러 환율은 가장 최근 봉과 직전 봉의 변동률을 사용한다.
6) 구성종목 가중 평균 등락률(반영된 종목 비중 합계로 정규화) × 환율 변동(언헤지형만)으로
   중심 예상 변동률(est_chg)을 산출하고, 전 종목 공통 오차범위(err_pct = ±1.5%p, 총 3%p 폭)를 적용해
   예상가 범위(est_low~est_high)를 계산한다. 괴리율 0 수렴 가정 참고 변동(gap_adj_chg)과
   참고가(gap_low~gap_high), 상위 구성종목 TOP 10 을 함께 JSON 으로 저장한다.

사용 예
  python3 scripts/calc_overseas_etf_50.py                 # tmp/hub_etf_list.json 생성 (기본 100종)
  python3 scripts/calc_overseas_etf_50.py --out downloads/hub_etf_list.json
  python3 scripts/calc_overseas_etf_50.py --push          # 미니앱 state hub_etf_list 로 저장 (100종)
  python3 scripts/calc_overseas_etf_50.py --limit 50 --out tmp/hub_etf_list_50_test.json   # 50종만 계산(푸시 안 함)
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import html as H
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

APP_ID = "37421dca-4e60-4c42-9708-aa51422d18f5"
KST = ZoneInfo("Asia/Seoul")
NAVER_URL = (
    "https://finance.naver.com/api/sise/etfItemList.nhn"
    "?etfType=0&targetColumn=market_sum&sortOrder=desc"
)
INTEGRATION_URL = "https://m.stock.naver.com/api/stock/{code}/integration"
ETFIN_URL = "https://etfin.kr/etf/{code}"
KOREACHARTS_URL = "https://finance.koreacharts.com/etf/{code}.html"
FCHART_URL = (
    "https://fchart.stock.naver.com/sise.nhn"
    "?symbol={code}&timeframe=day&count=380&requestType=0"
)
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=5d&interval=1d"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

# --- 제외 규칙 ---------------------------------------------------------------
EXCLUDE_WORDS = ["레버리지", "인버스", "합성", "선물"]
COUNTRY_WORDS = [
    "차이나", "중국", "인도", "베트남", "일본", "유럽", "독일", "프랑스",
    "라틴", "멕시코", "대만", "인도네시아", "아시아", "한중", "한국",
    "러시아", "사우디", "터키", "브라질", "동남아", "유로스탁스",
]
OTHER_WORDS = [
    "골드", "금선물", "원유", "천연가스", "탄소배출권", "달러", "엔화",
    "채권", "국채", "KOFR", "CD", "TDF", "리츠", "MMF",
]

# --- 티커 보정 ---------------------------------------------------------------
# etfin.kr 이 표시하는 코드가 미국 상장 티커가 아니거나 다른 거래소 코드인 경우 -> 미국 티커로 보정.
# None 이면 상장 시세를 구할 수 없는 종목으로 보고 등락률 계산에서 제외.
# etfin.kr 이 일부 ETF 의 동명/구 티커를 잘못 표기하는 경우 -> ETF 코드/종목명 조건으로만 정밀 교정
# (전역 TICKER_MAP 에 넣으면 다른 ETF 의 진짜 INTU/GOOG 까지 바뀌므로 반드시 여기서만 교정)
ETF_HOLDING_OVERRIDE = {
    "0183J0": {  # TIGER 미국우주테크
        "INTU": ("LUNR", "인튜이티브 머신스"),
        "SATS": ("ECHO", "에코스타"),
    },
    "0180V0": {  # ACE 미국우주테크액티브
        "INTU": ("LUNR", "인튜이티브 머신스"),
    },
    "426030": {  # TIME 미국나스닥100액티브 (타임폴리오 공식 공시: GOOGL US EQUITY)
        "GOOG": ("GOOGL", "알파벳A"),
    },
}

TICKER_MAP = {
    # 국내 ETF 를 담고 있는 경우 -> 같은 지수를 추종하는 미국 ETF 로 대체
    "133690": "QQQ",        # TIGER 미국나스닥100
    # 유럽·아시아 거래소 코드 -> 미국 본주/ADR
    "LLYCL1.SN": "LLY",     # 릴리 (빈)
    "LLYC.VI": "LLY",       # 릴리 (비엔나)
    "1LLY.MI": "LLY",       # 릴리 (밀라노)
    "IBM.DE": "IBM",        # IBM (자트라)
    "SNWF.VI": "SNOW",      # 스노우플레이크 (비엔나)
    "SPOT.VI": "SPOT",      # 스포티파이 (비엔나)
    "TCOM.VI": "TCOM",      # 트립닷컴 (비엔나)
    "AHLA.DE": "BABA",      # 알리바바 (자트라)
    "1BAH.MI": "BAH",       # 부즈앨런해밀턴 (밀라노)
    "0R1W.L": "WMT",        # 월마트 (런던)
    "0B4BNM": "ACN",        # 액센츄어 (런던)
    "1557.T": "SPY",        # SPDR S&P500 ETF (도쿄)
    "QQQ.BA": "QQQ",        # QQQ (부에노스아이레스)
    "ASM.AS": "ASML",       # ASML (암스테르담) -> 미국 ADR
    "SNDK.NE": "SNDK",      # 샌디스크
    "GCP.DE": "GE",         # GE (자트라)
    "HSBA.L": "HSBC",       # HSBC (런던) -> 미국 ADR
    "SHEL.L": "SHEL",       # 셸 (런던) -> 미국 ADR
    "3014.HK": "COPX",      # Global X Copper Miners ETF
    "ROP.SW": "RHHBY",      # 로슈 (스위스) -> 미국 OTC ADR
    "HSMD.SI": "0981.HK",   # SMIC
    "HHZD.SI": "9660.HK",   # 호라이즌로보틱스
    "BRKB": "BRK-B",
    # 나스닥100 선물/지수 -> ^NDX
    "NQH7 INDEX": "^NDX",
    "NQZ6": "^NDX",
    # 상장 시세가 없는 종목(국내 상장 ETF, 지수/채권 코드 등)
    "0043Y0": None,         # TIME 차이나AI테크액티브 (국내 ETF)
    "485690": None,         # RISE 미국AI밸류체인TOP3Plus (국내 ETF)
    "QNBWZ6C26020": None,   # 채권/지수 코드
}

# 커버드콜 ETF 참고 문구
NOTE_COVERD_CALL = "커버드콜 구조라 옵션 프리미엄·시간가치 변동은 반영하지 않음"

# --- 1년 주가 차트(네이버 일봉 종가) -------------------------------------------
# 380거래일을 받아 최근 370거래일 종가만 저장한다. 앞쪽 120거래일은 120일선 계산용 버퍼,
# 미니앱 JS는 MA30/60/120을 계산해 마지막 250거래일(약 1년) 구간을 그린다.
CHART_FETCH_COUNT = 380
CHART_KEEP = 370
CHART_WINDOW = 250

# --- 오차범위(err_pct) 차등 기준 (평소장 / 변동장) -----------------------------
# 변동장 판정: VIX >= 20 또는 전일 S&P500·나스닥 등락폭 >= 1.5%
# - S&P500·배당: ±1.0% / ±1.2%
# - 나스닥100: ±1.0% / ±1.5%
# - 반도체·테마: ±1.5% / ±2.0%
# - 그 외: ±1.5% 유지
ERR_PCT = 1.5
ERR_LABEL = "±1.5%p"


def detect_volatile_market(vix_val=None, gspc_chg=None, ndx_chg=None):
    """VIX >= 20 또는 전일 S&P500·나스닥 등락폭 >= 1.5% 이면 변동장."""
    reasons = []
    if vix_val is not None and vix_val >= 20.0:
        reasons.append(f"VIX {vix_val:.2f}")
    if gspc_chg is not None and abs(gspc_chg) >= 1.5:
        reasons.append(f"S&P500 {gspc_chg:+.2f}%")
    if ndx_chg is not None and abs(ndx_chg) >= 1.5:
        reasons.append(f"나스닥 {ndx_chg:+.2f}%")
    return (len(reasons) > 0), " · ".join(reasons)


def classify_err_pct(name, is_volatile=False):
    """ETF 이름 기반 오차범위(±%p)와 라벨."""
    n = (name or "").upper()
    # 반도체·테마 우선 판별
    if any(k in n for k in ("반도체", "우주", "스페이스", "AI", "테크", "바이오", "로봇", "전력", "원자력", "양자", "방산", "에너지", "클라우드", "데이터센터", "사이버", "조선", "테마", "성장", "빅테크", "M7", "매그니피센트", "필라델피아", "SOX", "TOP10", "TOP7", "TOP5")):
        pct = 2.0 if is_volatile else 1.5
        cat = "반도체·테마"
    elif any(k in n for k in ("나스닥", "NASDAQ")):
        pct = 1.5 if is_volatile else 1.0
        cat = "나스닥100"
    elif any(k in n for k in ("S&P", "배당", "다우존스", "SCHD", "DIVIDEND")):
        pct = 1.2 if is_volatile else 1.0
        cat = "S&P500·배당"
    else:
        pct = 1.5
        cat = "기타"
    mode = "변동장" if is_volatile else "평소장"
    return pct, f"{cat} {mode} (±{pct:.1f}%p)"


def calc_err_pct(coverage=None, is_active=False, is_covered_call=False, name="", is_volatile=False):
    return classify_err_pct(name, is_volatile)


# --- HTTP helpers ------------------------------------------------------------
def http_get(url, timeout=25, retries=2, backoff=1.2):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries:
                time.sleep(backoff * (i + 1))
    raise last


def curl_text(url):
    """EU 외 기타 문자열이면 UTF-8 로 먼저 시도하고 실패하면 euc-kr 로 읽는다."""
    raw = http_get(url)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("euc-kr", errors="replace")


# --- 1) 네이버 ETF 목록 --------------------------------------------------------
def disqualify(name):
    for w in EXCLUDE_WORDS:
        if w in name:
            return "lev/inv/synth:" + w
    for w in COUNTRY_WORDS:
        if w in name:
            return "country:" + w
    for w in OTHER_WORDS:
        if w in name:
            return "other:" + w
    return None


def fetch_etf_universe():
    raw = http_get(NAVER_URL)
    try:
        txt = raw.decode("euc-kr", errors="replace")
    except Exception:  # noqa: BLE001
        txt = raw.decode("utf-8", errors="replace")
    data = json.loads(txt)
    items = data["result"]["etfItemList"]
    return items


_KRX_INTRADAY_CACHE = None


def is_krx_intraday():
    """한국 정규장(KRX) 실제 장중 여부.
    평일 공휴일·임시공휴일 오판을 막기 위해 네이버 KOSPI marketStatus/localTradedAt을 1회 확인해 캐싱한다.
    """
    global _KRX_INTRADAY_CACHE
    if _KRX_INTRADAY_CACHE is not None:
        return _KRX_INTRADAY_CACHE
    now = dt.datetime.now(KST)
    if now.weekday() >= 5:
        _KRX_INTRADAY_CACHE = False
        return False
    hm = now.hour * 60 + now.minute
    if not ((9 * 60) <= hm < (15 * 60 + 30)):
        _KRX_INTRADAY_CACHE = False
        return False
    try:
        raw = http_get("https://m.stock.naver.com/api/index/KOSPI/basic", timeout=10)
        d = json.loads(raw)
        status = str(d.get("marketStatus") or "").upper()
        traded = str(d.get("localTradedAt") or "")[:10]
        _KRX_INTRADAY_CACHE = (status == "OPEN" and traded == now.date().isoformat())
    except Exception:
        _KRX_INTRADAY_CACHE = False
    return _KRX_INTRADAY_CACHE


def prev_close_of(it):
    """직전 완료 정규장 종가를 계산.

    - 평일 09:00~15:30 KST 장중: nowVal 이 실시간가이므로 changeVal/risefall 로 전일 종가 역산.
    - 장 개장 전(06:15·08:40)·장 마감 후·주말: nowVal 자체가 직전 정규장 종가(차트 마지막 봉과 동일).
    """
    now = float(it.get("nowVal") or 0)
    if not is_krx_intraday():
        return now
    chg = float(it.get("changeVal") or 0)
    rf = str(it.get("risefall") or "")
    if rf == "2":      # 상승
        return now - chg
    if rf == "5":      # 하락
        return now + abs(chg)
    return now         # 보합 등


def select_top(items, n=100):
    """해외주식형(etfTabCode=4) 중 제외 규칙을 통과한 종목을 시총 내림차순 상위 n종으로."""
    cands = [
        it for it in items
        if int(it.get("etfTabCode") or 0) == 4 and disqualify(it["itemname"]) is None
    ]
    cands.sort(key=lambda x: int(x.get("marketSum") or 0), reverse=True)
    return cands[:n]


def cap_label(market_sum_eok):
    """시총(억원)을 조/억 단위로 표시."""
    v = float(market_sum_eok or 0)
    if v >= 10000:
        jo = v / 10000.0
        return f"{jo:.2f}조" if jo < 100 else f"{jo:.1f}조"
    return f"{int(round(v)):,}억"


# --- 2) etfin.kr 구성종목 ------------------------------------------------------
def parse_etfin(code):
    html = curl_text(ETFIN_URL.format(code=code))
    parts = html.split('data-testid="etf-holding-row"')[1:]
    rows = []
    for p in parts:
        mc = re.search(r'data-code="([^"]*)"', p)
        mr = re.search(r'data-rank="([^"]*)"', p)
        mn = re.search(r'font-bold truncate[^>]*>([^<]+)<', p)
        mp = re.search(r'font-extrabold font-numeric[^>]*>([^<]+)<', p)
        if not (mc and mp):
            continue
        try:
            pct = float(mp.group(1).replace("%", "").replace(",", ""))
        except ValueError:
            pct = 0.0
        rows.append({
            "rank": int(mr.group(1)) if mr else len(rows) + 1,
            "code": mc.group(1).strip(),
            "name": H.unescape(mn.group(1)).strip() if mn else "",
            "pct": pct,
        })
    mt = re.search(r"총\s*([0-9,]+)개", html)
    total = int(mt.group(1).replace(",", "")) if mt else len(rows)
    rows.sort(key=lambda r: r["rank"])
    return rows, total


# --- 2b) koreacharts(한국예탁결제원 ETF 분배금) 공식 분배 이력 --------------------
def parse_koreacharts_dividends(html):
    """finance.koreacharts.com ETF 페이지에서 한국예탁결제원 공식 분배금 이력을 추출.

    각 event-card: 분배 기준일(rec_date), 1좌당 분배금(amount), 실제 지급일(pay_date),
                   지급 완료(paid=True) / 지급 예정(paid=False) 상태.
    반환: [{"rec_date": "YYYY-MM-DD", "amount": int|None, "pay_date": "YYYY-MM-DD"|None,
            "paid": bool, "status": str}, ...] (기준일 최신순)
    """
    out = []
    seen = set()
    for p in html.split('class="event-card"')[1:]:
        mh = re.search(r'data-types="([^"]*)"\s+data-statuses="([^"]*)"', p[:200])
        types = mh.group(1) if mh else ""
        statuses = mh.group(2) if mh else ""
        if types and "ETF" not in types:
            continue
        md = re.search(r'class="event-date num">\s*(\d{4}-\d{2}-\d{2})\s*<', p)
        if not md:
            continue
        rec = md.group(1)
        if rec in seen:
            continue
        seen.add(rec)
        # 카드 안에 여러 payment-row 가 있으면 ETF 분배금 행을 우선 사용
        blk = p
        for b in p.split('class="payment-row"')[1:]:
            mt = re.search(r'class="pay-type">\s*([^<]*?)\s*<', b)
            if mt and "ETF" in mt.group(1):
                blk = b
                break
        ma = re.search(r'class="pay-amount num">\s*1좌당\s*([\d,]+)\s*원\s*<', blk)
        amt = int(ma.group(1).replace(",", "")) if ma else None
        ms = re.search(r'class="status-pill[^"]*">\s*([^<]*?)\s*<', blk)
        status = ms.group(1).strip() if ms else ""
        pay_date = None
        mpay = re.search(r'class="pay-date num">([^<]*)<', blk)
        if mpay:
            dp = re.search(r'(\d{4}-\d{2}-\d{2})', mpay.group(1))
            if dp:
                pay_date = dp.group(1)
        paid = ("완료" in status) or ("PAID" in statuses.upper())
        out.append({"rec_date": rec, "amount": amt, "pay_date": pay_date,
                    "paid": paid, "status": status})
    out.sort(key=lambda r: r["rec_date"], reverse=True)
    return out


def parse_koreacharts_dividends_code(code):
    return parse_koreacharts_dividends(curl_text(KOREACHARTS_URL.format(code=code)))


def classify_distributions(rows, today):
    """한국예탁결제원 공식 분배금 행을 오늘(Asia/Seoul) 기준 예정/이력으로 나눈다.

    - 완료 이력(div_history): 지급 완료이고 실제 지급일 < 오늘 → 지급일 최신순 최근 3건
      (date = 실제 지급일 YYYY-MM-DD, amount = 1좌당 분배금)
    - 예정 분배금(div_upcoming): 지급 예정(미완료)이거나 실제 지급일 >= 오늘(지급일 당일 포함)인 행 중
      가장 먼저 도래하는 1건 → {amount, date(실제/예정 지급일·모르면 None), label(M/D·모르면 None), rec_date(분배 기준일)}
    """
    today_s = today.isoformat()
    parsed = []
    for r in rows:
        amt = r.get("amount")
        if amt is None:
            continue
        rec = r.get("rec_date")
        pay = r.get("pay_date")
        paid = bool(r.get("paid"))
        is_done = paid and (pay < today_s if pay else (rec or "") < today_s)
        parsed.append({"rec_date": rec, "pay_date": pay, "amount": int(amt), "done": is_done})
    parsed.sort(key=lambda r: r["rec_date"] or "", reverse=True)

    pending = [r for r in parsed if not r["done"]]
    upcoming = None
    if pending:
        r = sorted(pending, key=lambda x: (x["pay_date"] or "9999-99-99", x["rec_date"] or "9999-99-99"))[0]
        up = {"amount": r["amount"], "rec_date": r["rec_date"], "date": None, "label": None}
        if r["pay_date"]:
            pd = dt.date.fromisoformat(r["pay_date"])
            up["date"] = r["pay_date"]
            up["label"] = f"{pd.month}/{pd.day}"
        upcoming = up
    done = [r for r in parsed if r["done"]]
    done.sort(key=lambda r: (r["pay_date"] or r["rec_date"] or ""), reverse=True)
    history = [{"date": (r["pay_date"] or r["rec_date"]), "amount": r["amount"]} for r in done[:3]]
    return upcoming, history


# --- 2c) 1년 주가 차트용 일봉 종가 (네이버 fchart) -----------------------------
def parse_fchart_rows(text):
    """네이버 fchart XML → [(ISO 날짜 'YYYY-MM-DD', 종가 float)] 오래된 날짜순.

    <item data="YYYYMMDD|시가|고가|저가|종가|거래량" /> 형식에서 날짜와 종가만 사용한다.
    """
    rows = []
    for m in re.finditer(r'<item data="([^"]+)"', text):
        parts = m.group(1).split("|")
        if len(parts) < 5:
            continue
        d = parts[0].strip()
        if len(d) != 8 or not d.isdigit():
            continue
        try:
            close = float(parts[4].replace(",", "").strip())
        except ValueError:
            continue
        if close <= 0:
            continue
        iso = f"{d[:4]}-{d[4:6]}-{d[6:8]}"
        if rows and rows[-1][0] == iso:
            rows[-1] = (iso, close)   # 같은 날짜 중복이 오면 뒤의 값으로
        else:
            rows.append((iso, close))
    rows.sort(key=lambda r: r[0])
    return rows


def fetch_etf_chart_rows(code):
    """ETF 일봉(최근 약 380거래일) → [(ISO 날짜, 종가)] 오래된 순."""
    raw = http_get(FCHART_URL.format(code=code), timeout=20, retries=2, backoff=1.0)
    return parse_fchart_rows(raw.decode("euc-kr", errors="replace"))


def build_month_ticks(rows, win_n):
    """일봉 rows(오래된 순)의 최근 1년 창 → 월 경계 [[idx, "M월"], ...].

    idx는 창(최근 min(250, 전체)거래일) 시작 기준 0-based 인덱스다.
    창 안에서 월이 바뀌는 첫 거래일마다 하나씩 담는다 — 창 시작이 월 중간이면 그 달은 넣지 않는다.
    """
    n = len(rows)
    w = min(win_n, n)
    if w < 2:
        return []
    start = n - w
    ticks = []
    prev_ym = rows[start][0][:7]
    for i in range(start + 1, n):
        ym = rows[i][0][:7]
        if ym != prev_ym:
            ticks.append([i - start, f"{int(ym[5:7])}월"])
            prev_ym = ym
    return ticks


def build_chart_fields(rows):
    """일봉 rows → 미니앱 hub_etf_list 저장용 차트 필드.

    closes: 최근 최대 370거래일 종가(정수 원). 120일선 계산 버퍼 120개를 포함한다.
    chart_dates: [구간 시작일, 종료일] ISO — 최근 1년(최대 250거래일) 구간의 첫·마지막 거래일.
    ret_1y: 그 구간 첫 종가 대비 마지막 종가 수익률(%). 상장 1년 미만이면 상장일 이후 수익률.
    month_ticks: 1년 구간 안 월 경계 [[idx, "M월"], ...] — 차트의 세로 월 점선·월 라벨용.
    신규 상장 등으로 일봉이 370개 미만이면 있는 만큼만 저장한다.
    """
    if not rows:
        return None
    closes_int = [int(round(c)) for _, c in rows]
    win_n = min(CHART_WINDOW, len(rows))
    win = closes_int[-win_n:]
    ret = None
    if win_n >= 2 and win[0] > 0:
        ret = round((win[-1] / win[0] - 1.0) * 100.0, 2)
    return {
        "closes": closes_int[-CHART_KEEP:],
        "chart_dates": [rows[-win_n][0], rows[-1][0]],
        "ret_1y": ret,
        "month_ticks": build_month_ticks(rows, win_n),
    }


# --- 3) 괴리율 (전일 종가 vs 전일 NAV) -----------------------------------------
def fetch_disparity(it, prev_close):
    """전일 종가 기준 괴리율(%)=(전일 종가-전일 NAV)/전일 NAV*100.

    네이버 m.stock integration API 의 etfKeyIndicator 는 직전 거래일 종가 기준
    NAV·괴리율(deviationSign/deviationRate)을 제공한다. 장중에는 목록 API 의 nav 가
    실시간 NAV 라서 전일 종가 괴리율로 쓰면 안 되고, 이 integration 값을 우선 사용한다.
    실패 시: 1) integration deviationRate, 2) 장 마감 상태(nowVal==prev_close)일 때만 목록 API nav.
    """
    code = it["itemcode"]
    list_nav_s = str(it.get("nav") or "").replace(",", "").strip()
    try:
        list_nav = float(list_nav_s) if list_nav_s else 0.0
    except ValueError:
        list_nav = 0.0
    try:
        raw = http_get(INTEGRATION_URL.format(code=code), timeout=20, retries=1, backoff=1.0)
        j = json.loads(raw.decode("utf-8", errors="replace"))
        ek = j.get("etfKeyIndicator") or {}
        ti_nav_s = ""
        for _ti in (j.get("totalInfos") or []):
            if _ti.get("code") == "nav":
                ti_nav_s = str(_ti.get("value") or "").replace(",", "").strip()
                break
        # totalInfos.nav 는 직전 마감일(예: 12/21) NAV 를 장 개장 전에도 즉시 반영한다.
        # etfKeyIndicator.nav 는 09:00 KST 전까지 하루 전(예: 12/18) 값이 남아 있을 수 있어 fallback 으로만 쓴다.
        nav_s = ti_nav_s or str(ek.get("nav") or "").replace(",", "").strip()
        nav = 0.0
        try:
            nav = float(nav_s) if nav_s else 0.0
        except ValueError:
            nav = 0.0
        try:
            ttm = float(ek.get("dividendYieldTtm")) if ek.get("dividendYieldTtm") is not None else None
        except (TypeError, ValueError):
            ttm = None
        if nav > 0 and prev_close > 0:
            rate = (prev_close - nav) / nav * 100.0
            src = "integration.totalInfos.nav" if ti_nav_s else "integration.nav"
            return {"disparate_rate": round(rate, 2), "nav_close": round(nav, 2), "src": src, "div_ttm_yield": ttm}
        dr = ek.get("deviationRate")
        if dr is not None:
            sign = -1.0 if str(ek.get("deviationSign") or "").strip() == "-" else 1.0
            return {"disparate_rate": round(sign * float(dr), 2), "nav_close": None, "src": "integration.deviationRate", "div_ttm_yield": ttm}
    except Exception:  # noqa: BLE001
        pass
    # fallback: 목록 API nav 는 장중 실시간 NAV 이므로 nowVal 이 전일 종가와 같을 때(장 마감)만 사용
    now_val = float(it.get("nowVal") or 0)
    if list_nav > 0 and prev_close > 0 and abs(now_val - prev_close) < 0.5:
        rate = (prev_close - list_nav) / list_nav * 100.0
        return {"disparate_rate": round(rate, 2), "nav_close": round(list_nav, 2), "src": "list.nav", "div_ttm_yield": None}
    return {"disparate_rate": None, "nav_close": None, "src": None, "div_ttm_yield": None}


# --- 4) 야후 파이낸스 ---------------------------------------------------------
YAHOO_STATS = {"calls": 0, "ok": 0, "http_429": 0, "errors": []}


def yahoo_fetch(sym):
    """{sym: {"dates": [...], "closes": [...], "tz": str, "exchange": str}} 또는 None"""
    url = YAHOO_URL.format(sym=urllib.parse.quote(sym))
    YAHOO_STATS["calls"] += 1
    try:
        raw = http_get(url, timeout=20, retries=2, backoff=1.0)
        j = json.loads(raw.decode("utf-8", errors="replace"))
        res = j["chart"]["result"][0]
    except urllib.error.HTTPError as e:  # noqa: PERF203
        if e.code == 429:
            YAHOO_STATS["http_429"] += 1
        YAHOO_STATS["errors"].append((sym, f"HTTP {e.code}"))
        return None
    except Exception as e:  # noqa: BLE001
        YAHOO_STATS["errors"].append((sym, repr(e)))
        return None
    YAHOO_STATS["ok"] += 1
    meta = res.get("meta", {})
    tzname = meta.get("exchangeTimezoneName") or "UTC"
    try:
        tz = ZoneInfo(tzname)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo("UTC")
    ts = res.get("timestamp") or []
    closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    dates, vals = [], []
    for t, c in zip(ts, closes):
        if c is None:
            continue
        dates.append(dt.datetime.fromtimestamp(t, dt.UTC).astimezone(tz).date().isoformat())
        vals.append(float(c))
    return {
        "dates": dates,
        "closes": vals,
        "tz": tzname,
        "exchange": meta.get("exchangeName") or "",
        "sym": sym,
    }


def us_session_date(index_data, now_utc):
    """미국 정규장 마지막 '완료된' 세션 날짜 (미국 동부 시간 기준)."""
    if not index_data or not index_data.get("dates"):
        return None
    try:
        et = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        et = ZoneInfo("UTC")
    now_et = now_utc.astimezone(et)
    dates = index_data["dates"]
    last = dates[-1]
    # 미국 정규장 개장 중(09:30~16:00 ET 평일)이면 마지막 봉은 진행 중 -> 직전 봉 사용
    if now_et.weekday() < 5 and last == now_et.date().isoformat():
        mins = now_et.hour * 60 + now_et.minute
        if 9 * 60 + 30 <= mins < 16 * 60:
            return dates[-2] if len(dates) >= 2 else None
    return last


def chg_through_date(data, limit_date):
    """limit_date 이하의 봉 중 마지막 두 종가의 등락률(%)."""
    if not data:
        return None
    pairs = [(d, c) for d, c in zip(data["dates"], data["closes"]) if limit_date is None or d <= limit_date]
    if len(pairs) < 2:
        return None
    prev, last = pairs[-2][1], pairs[-1][1]
    if not prev:
        return None
    return (last / prev - 1.0) * 100.0


def resolve_symbol(code):
    """원본 코드 -> 조회할 야후 심볼 목록(후보). None 이면 조회 제외."""
    if code in TICKER_MAP:
        mapped = TICKER_MAP[code]
        return [] if mapped is None else [mapped]
    if code.isdigit() and len(code) == 6:  # 한국 6자리 종목코드: KOSPI(.KS) -> KOSDAQ(.KQ)
        return [code + ".KS", code + ".KQ"]
    return [code]


def naver_us_candidates(code):
    """야후/원본 US 티커 → 네이버 해외주식 reutersCode 후보 목록."""
    s = code.strip()
    if s in ("BRK-B", "BRK.B"):
        return ["BRKb", "BRK.B"]
    if s in ("BRK-A", "BRK.A"):
        return ["BRKa", "BRK.A"]
    if s.isdigit() or s.startswith("^") or "=" in s or "." in s:
        return []
    return [f"{s}.O", s, f"{s}.K"]


def naver_fetch_return(code, limit_date):
    """네이버 해외주식 basic API에서 직전 미국 정규장 등락률(%)을 조회한다.
    야후 파이낸스가 특정 거래일 봉을 통째로 None으로 누락할 때도 정확한 전일대비를 보장한다.
    """
    for rc in naver_us_candidates(code):
        url = f"https://api.stock.naver.com/stock/{urllib.parse.quote(rc)}/basic"
        try:
            raw = http_get(url, timeout=8, retries=1, backoff=0.3)
            j = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            continue
        ratio_s = j.get("fluctuationsRatio")
        local_t = str(j.get("localTradedAt") or "")
        if ratio_s is None or not local_t:
            continue
        d_str = local_t[:10]
        if limit_date and d_str != limit_date:
            continue
        try:
            ratio = float(str(ratio_s).replace(",", ""))
        except ValueError:
            continue
        ex_name = (j.get("stockExchangeType") or {}).get("name") or "NAVER"
        return {"sym": rc, "chg": ratio, "exchange": ex_name}
    return None


def fetch_ticker_return(code, cache, limit_date):
    """티커별 등락률을 메모리 캐시(dict)로 1번만 조회한다. (TICKER_MAP 적용 → 네이버 해외주식 우선 → 야후 폴백)"""
    if code in cache:
        return cache[code]

    result = {"sym": None, "chg": None, "exchange": None}
    for sym in resolve_symbol(code):
        # 1) US 티커는 네이버 해외주식 API 우선 조회 (정확한 전일 정규장 종가 대비 등락률 보장)
        if not sym.endswith((".KS", ".KQ")):
            nv = naver_fetch_return(sym, limit_date)
            if nv is not None:
                result = nv
                break
        # 2) 폴백: 야후 파이낸스
        data = yahoo_fetch(sym)
        if not data or len(data["closes"]) < 2:
            continue
        if sym.endswith(".KS") and data["exchange"] != "KSC":
            continue  # KOSDAQ 종목을 .KS 로 조회하면 다른 종목이 나오는 경우가 있어 거른다
        if sym.endswith(".KQ") and data["exchange"] != "KOE":
            continue
        chg = chg_through_date(data, limit_date)
        if chg is None:
            continue
        result = {"sym": sym, "chg": chg, "exchange": data["exchange"]}
        break
    cache[code] = result
    return result


URL_FX_USDKRW = "https://stock.naver.com/api/securityService/marketindex/exchange/FX_USDKRW"


def fetch_fx_usdkrw():
    """미국증시 탭(fetch_market.py)과 동일한 네이버·하나은행 매매기준율(FX_USDKRW)을 조회한다.
    실패 시에만 Yahoo KRW=X 로 폴백한다.
    """
    try:
        raw = http_get(URL_FX_USDKRW, timeout=15)
        info = (json.loads(raw).get("exchangeInfo") or {})
        def _num(v):
            if v is None or str(v).strip() in ("", "-", "N/A"):
                return None
            return float(str(v).replace(",", "").strip())
        close = _num(info.get("closePrice"))
        chg_abs = _num(info.get("fluctuations"))
        ratio = _num(info.get("fluctuationsRatio"))
        if close is not None:
            prev = round(close - chg_abs, 2) if chg_abs is not None else None
            if ratio is None and prev:
                ratio = (close / prev - 1.0) * 100.0
            return (float(ratio or 0.0), close, prev, "FX_USDKRW")
    except Exception:
        pass
    fx = yahoo_fetch("KRW=X")
    if fx and len(fx["closes"]) >= 2:
        fx_now, fx_prev = fx["closes"][-1], fx["closes"][-2]
        return ((fx_now / fx_prev - 1.0) * 100.0, fx_now, fx_prev, "KRW=X")
    if fx and len(fx["closes"]) == 1:
        return (0.0, fx["closes"][-1], None, "KRW=X")
    return (0.0, None, None, "none")


# --- 메인 ---------------------------------------------------------------------
def build(out_path=None, workers=6, delay=0.05, verbose=True, limit=100):
    t0 = time.time()
    YAHOO_STATS["calls"] = 0
    YAHOO_STATS["ok"] = 0
    YAHOO_STATS["http_429"] = 0
    YAHOO_STATS["errors"] = []
    now_utc = dt.datetime.now(dt.UTC)
    now_kst = now_utc.astimezone(KST)

    if verbose:
        print("[1/6] 네이버 ETF 목록 조회...")
    universe = fetch_etf_universe()
    # 실행할 때마다 최신 시총(marketSum) 내림차순으로 다시 정렬해 상위 limit 종 선정
    top_items = select_top(universe, limit)
    if verbose:
        print(f"      해외주식형(etfTabCode=4) {sum(1 for x in universe if int(x.get('etfTabCode') or 0)==4)}종 중 "
              f"미국/글로벌 실물 주식형 시총 상위 {len(top_items)}종 선정")

    # 기준 미국 정규장 날짜
    gspc = yahoo_fetch("^GSPC")
    us_date = us_session_date(gspc, now_utc)
    if not us_date:
        us_date = (now_kst.date() - dt.timedelta(days=1)).isoformat()

    # 환율 (미국증시 탭과 동일한 네이버·하나은행 매매기준율 FX_USDKRW 우선, 실패 시 KRW=X 폴백)
    fx_chg, fx_now, fx_prev, fx_src = fetch_fx_usdkrw()
    if verbose:
        print(f"      환율 출처: {fx_src} ({fx_prev} → {fx_now}, {fx_chg:+.2f}%)")

    if verbose:
        print(f"[2/6] etfin.kr 구성종목 + koreacharts(예탁원) 분배금 조회 ({len(top_items)}종, workers={workers})...")
    holdings = {}
    totals = {}
    dists_map = {}
    dist_errs = []
    errors = []

    def job(item):
        code = item["itemcode"]
        rows, total, err = [], 0, None
        try:
            rows, total = parse_etfin(code)
            etf_name = item.get("itemname") or ""
            ov = ETF_HOLDING_OVERRIDE.get(code)
            for r in rows:
                rc = r.get("code")
                rn = r.get("name") or ""
                if ov and rc in ov:
                    r["code"], r["name"] = ov[rc]
                # 범용 안전장치: 우주/항공 ETF 에 세무 SW 인튜이트(INTU)가 잡히면 LUNR 로 교정
                elif rc == "INTU" and any(k in etf_name for k in ("우주", "항공", "스페이스")):
                    r["code"], r["name"] = "LUNR", "인튜이티브 머신스"
                # 범용 안전장치: 구 티커 SATS(에코스타)는 현재 Yahoo 에서 Strive 우선주로 잡히므로 ECHO 로 교정
                elif rc == "SATS" and ("에코스타" in rn or "EchoStar" in rn):
                    r["code"], r["name"] = "ECHO", "에코스타"
        except Exception as e:  # noqa: BLE001
            err = repr(e)
        try:
            dists = parse_koreacharts_dividends_code(code)
        except Exception as e:  # noqa: BLE001
            dists = []
            dist_errs.append((code, repr(e)))
        return code, rows, total, dists, err

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for code, rows, total, dists, err in ex.map(job, top_items):
            holdings[code] = rows
            totals[code] = total
            dists_map[code] = dists
            if err:
                errors.append((code, err))
            if delay:
                time.sleep(delay)
    if verbose:
        ok_etfin = sum(1 for c in holdings if holdings[c])
        empty_etfin = sum(1 for c in holdings if not holdings[c])
        print(f"      구성종목 파싱 성공 {ok_etfin}종 · 실패 {len(errors)}건 · 빈 결과 {empty_etfin}종 · {round(time.time()-t0,1)}s")
        dist_any = sum(1 for c in dists_map if dists_map[c])
        print(f"      분배금 공식 이력(한국예탁결제원) 확보 {dist_any}/{len(top_items)}종"
              f" (무배당·미공시 {len(top_items)-dist_any}종 · 분배금 조회 실패 {len(dist_errs)}건)")

    if verbose:
        print(f"[3/6] 1년 일봉 종가 조회 (네이버 차트 {CHART_FETCH_COUNT}거래일, {len(top_items)}종, workers={workers})...")
    charts_map = {}
    chart_errs = []

    def cjob(it):
        code = it["itemcode"]
        try:
            rows = fetch_etf_chart_rows(code)
            if not rows:
                return code, None, "empty"
            return code, rows, None
        except Exception as e:  # noqa: BLE001
            return code, None, repr(e)

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for code, rows, err in ex.map(cjob, top_items):
            if err or not rows:
                chart_errs.append((code, err or "empty"))
            else:
                charts_map[code] = rows
    if verbose:
        n_new = sum(1 for r in charts_map.values() if len(r) < CHART_WINDOW)
        min_bars = min((len(r) for r in charts_map.values()), default=0)
        print(f"      일봉 확보 {len(charts_map)}/{len(top_items)}종 · 신규상장(250거래일 미만) {n_new}종"
              f" (최소 {min_bars}일) · 실패 {len(chart_errs)}건 · {round(time.time()-t0,1)}s")

    if verbose:
        print(f"[4/6] 전일 괴리율 조회 (네이버 integration, {len(top_items)}종, workers={workers})...")
    disp_map = {}
    disp_fail = []

    def djob(it):
        try:
            return it["itemcode"], fetch_disparity(it, prev_close_of(it)), None
        except Exception as e:  # noqa: BLE001
            return it["itemcode"], None, repr(e)

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for code, d, err in ex.map(djob, top_items):
            disp_map[code] = d or {"disparate_rate": None, "nav_close": None, "src": None, "div_ttm_yield": None}
            if disp_map[code].get("disparate_rate") is None:
                disp_fail.append((code, err or "no-data"))
    if verbose:
        ok_disp = sum(1 for d in disp_map.values() if d.get("disparate_rate") is not None)
        print(f"      괴리율 확보 {ok_disp}/{len(top_items)} · 실패 {len(disp_fail)}건 · {round(time.time()-t0,1)}s")

    if verbose:
        print(f"[5/6] 야후 파이낸스 등락률 조회 (기준 미국장 {us_date}, 티커 캐시)...")
    cache = {}
    unique_codes = []
    seen = set()
    for rows in holdings.values():
        for r in rows:
            if r["code"] not in seen:
                seen.add(r["code"])
                unique_codes.append(r["code"])

    def tjob(code):
        return code, fetch_ticker_return(code, cache, us_date)

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for _ in ex.map(tjob, unique_codes):
            pass
    if verbose:
        ok_cnt = sum(1 for c in unique_codes if cache.get(c, {}).get("chg") is not None)
        none_mapped = sum(1 for c in unique_codes if not resolve_symbol(c))
        failed = len(unique_codes) - ok_cnt - none_mapped
        print(f"      고유 티커 {len(unique_codes)}개 · 등락률 확보 {ok_cnt}개 · 누락 {len(unique_codes)-ok_cnt}개"
              f"(조회제외 {none_mapped} · 조회실패 {failed}) · Yahoo 호출 {YAHOO_STATS['calls']}건"
              f"(HTTP 429: {YAHOO_STATS['http_429']}건) · {round(time.time()-t0,1)}s")

    # ETF별 계산 (최신 시총 내림차순으로 다시 정렬한 뒤 rank 1..N 재부여)
    items_raw = []
    for it in top_items:
        code = it["itemcode"]
        name = it["itemname"]
        rows = holdings.get(code, [])
        prev_close = prev_close_of(it)
        market_sum = int(it.get("marketSum") or 0)
        hedged = "(H)" in name
        is_covered_call = "커버드콜" in name
        is_active = "액티브" in name

        covered_w = 0.0
        weighted_sum = 0.0
        top10 = []
        for r in rows:
            info = cache.get(r["code"], {"chg": None})
            chg = info.get("chg")
            if chg is not None:
                covered_w += r["pct"]
                weighted_sum += r["pct"] * chg
            if len(top10) < 10:
                top10.append({
                    "name": r["name"],
                    "pct": round(r["pct"], 2),
                    "chg": round(chg, 2) if chg is not None else None,
                })

        stock_chg = (weighted_sum / covered_w) if covered_w > 0 else 0.0
        fx_applied = not hedged
        if fx_applied:
            est_chg = ((1.0 + stock_chg / 100.0) * (1.0 + fx_chg / 100.0) - 1.0) * 100.0
        else:
            est_chg = stock_chg
        est_chg_r = round(est_chg, 2)
        est_price = int(round(prev_close * (1.0 + est_chg_r / 100.0)))

        # 오차범위(±%p, ETF 유형·평소장/변동장 차등)와 예상가 범위
        err_pct, err_label = calc_err_pct(covered_w, is_active, is_covered_call, name=name, is_volatile=False)
        est_low = int(round(prev_close * (1.0 + (est_chg_r - err_pct) / 100.0)))
        est_high = int(round(prev_close * (1.0 + (est_chg_r + err_pct) / 100.0)))

        # 주당 분배금: 오늘(Asia/Seoul) 기준 지급예정일이 남은 예정 분배금과 최근 완료 이력
        div_upcoming, div_history = classify_distributions(dists_map.get(code) or [], now_kst.date())

        # 전일 괴리율 및 괴리율 0 수렴 가정 참고 변동·참고가
        disp = disp_map.get(code) or {"disparate_rate": None, "nav_close": None, "src": None}
        disparate_rate = disp.get("disparate_rate")
        if disparate_rate is not None:
            gap_adj_chg = round(-disparate_rate, 2)
            gap_est_chg = round(est_chg_r + gap_adj_chg, 2)
            gap_low = int(round(prev_close * (1.0 + (gap_est_chg - err_pct) / 100.0)))
            gap_high = int(round(prev_close * (1.0 + (gap_est_chg + err_pct) / 100.0)))
        else:
            gap_adj_chg = gap_est_chg = gap_low = gap_high = None

        # 1년 주가 차트(종가 + 이동평균선 계산용): 실패하면 빈 값으로 두고 페이지가 차트 박스를 생략한다
        chart = build_chart_fields(charts_map.get(code)) or {}

        tags = []
        if hedged:
            tags.append("환헤지")
        if is_covered_call:
            tags.append("커버드콜")
        if is_active:
            tags.append("액티브")

        note = ""
        if covered_w < 50.0:
            note = f"구성종목 반영률 {covered_w:.0f}%로 낮음(전체 {totals.get(code, 0):,}종목 중 상위 {len(rows)}종목 기준)"
        elif is_covered_call:
            note = NOTE_COVERD_CALL

        items_raw.append({
            "code": code,
            "name": name,
            "cap": cap_label(market_sum),
            "market_sum": market_sum,
            "prev_close": int(round(prev_close)),
            "est_price": est_price,
            "est_low": est_low,
            "est_high": est_high,
            "est_chg": est_chg_r,
            "err_pct": err_pct,
            "err_label": err_label,
            "stock_chg": round(stock_chg, 2),
            "fx_applied": fx_applied,
            "fx_used": round(fx_chg, 2) if fx_applied else 0.0,
            "disparate_rate": disparate_rate,
            "nav_close": disp.get("nav_close"),
            "gap_adj_chg": gap_adj_chg,
            "gap_est_chg": gap_est_chg,
            "gap_low": gap_low,
            "gap_high": gap_high,
            "coverage": round(covered_w, 1),
            "tags": tags,
            "div_upcoming": div_upcoming,
            "div_history": div_history,
            "div_ttm_yield": disp.get("div_ttm_yield"),
            "note": note,
            "top10": top10,
            "top5": top10[:5],
            "closes": chart.get("closes") or [],
            "chart_dates": chart.get("chart_dates"),
            "ret_1y": chart.get("ret_1y"),
            "month_ticks": chart.get("month_ticks") or [],
        })

    # 업데이트할 때마다 최신 시총(marketSum) 내림차순으로 순위 자동 재정렬
    items_raw.sort(key=lambda x: x["market_sum"], reverse=True)
    items_out = []
    for rank, x in enumerate(items_raw, 1):
        items_out.append({"rank": rank, **x})
    if verbose:
        n_up = sum(1 for x in items_out if x.get("div_upcoming"))
        n_hist = sum(1 for x in items_out if x.get("div_history"))
        print(f"      분배금: 예정(div_upcoming) {n_up}종 · 이력(div_history) {n_hist}종 · 오늘 {now_kst.date().isoformat()}")

    us_d = dt.date.fromisoformat(us_date)
    wd_names = ["월", "화", "수", "목", "금", "토", "일"]
    wd = wd_names[us_d.weekday()]
    updated_label = (
        f"{now_kst.year}.{now_kst.month:02d}.{now_kst.day:02d} "
        f"({wd_names[now_kst.weekday()]}) {now_kst.hour:02d}:{now_kst.minute:02d} 기준"
    )
    payload = {
        "updated": updated_label,
        "us_date": us_date,
        "us_date_label": f"미국 {us_d.month}.{us_d.day} ({wd}) 정규장 마감",
        "fx_chg": round(fx_chg, 2),
        "fx_now": round(fx_now, 2) if fx_now else None,
        "fx_prev": round(fx_prev, 2) if fx_prev else None,
        "count": len(items_out),
        "items": items_out,
    }

    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(text)

    if verbose:
        n_chart = sum(1 for x in items_out if x.get("closes"))
        n_new_out = sum(1 for x in items_out if x.get("closes") and len(x["closes"]) < CHART_WINDOW)
        print(f"[6/6] 완료 · {len(items_out)}종 · {round(time.time()-t0,1)}s · {len(text):,}자 ({len(text)/1024:.1f}KB)")
        print(f"      차트: 1년 일봉 확보 {n_chart}/{len(items_out)}종 · 신규상장(상장 후 모드) {n_new_out}종")
        print(f"      기준 미국장 {us_date} · 환율 변동 {payload['fx_chg']:+.2f}% ({fx_prev} → {fx_now})")
        for code in ("0015B0", "360750", "426030", "0183J0"):
            x = next((i for i in items_out if i["code"] == code), None)
            if x:
                disp_txt = f"{x['disparate_rate']:+.2f}%" if x["disparate_rate"] is not None else "—"
                if x.get("gap_low") is not None:
                    main_txt = f"{x['gap_low']:,}~{x['gap_high']:,} ({x['gap_est_chg']:+.2f}% ±{x['err_pct']})"
                else:
                    main_txt = f"{x['est_low']:,}~{x['est_high']:,} ({x['est_chg']:+.2f}% ±{x['err_pct']})"
                print(f"      #{x['rank']} {x['code']} {x['name']}: 전일 {x['prev_close']:,} → 예상(괴리율 반영) "
                      f"{main_txt} · 미반영 {x['est_low']:,}~{x['est_high']:,} ({x['est_chg']:+.2f}%) · "
                      f"구성 {x['stock_chg']:+.2f}% · 반영률 {x['coverage']}% · 괴리율 {disp_txt}")
    return payload


def push_state(json_path):
    """mini-app state get 으로 최신 seen 마커를 받아 hub_etf_list 로 저장."""
    g = subprocess.run(
        ["mini-app", "state", "get", APP_ID, "hub_etf_list"],
        capture_output=True, text=True, check=True,
    )
    out = g.stdout
    m = re.search(r'"seen"\s*:\s*"([^"]+)"', out)
    if not m:
        m = re.search(r"seen[：:]\s*(\S+)", out)
    if not m:
        raise RuntimeError("seen 마커를 찾지 못했습니다: " + out[:300])
    seen = m.group(1)
    s = subprocess.run(
        ["mini-app", "state", "set", APP_ID, "hub_etf_list", "--file", json_path, "--seen", seen],
        capture_output=True, text=True, check=True,
    )
    print(s.stdout.strip()[:500])


def update_market_json(market_path, payload, skip_same_us_date=False):
    """market.json 의 etf 와 hub_etf_list 를 네이티브 JSON 객체로 1:1 동기화한다."""
    items = payload.get("items") or []
    # 안전장치: 장 마감(비장중) 상태인데 prev_close 가 마지막 일봉(closes[-1])과 크게 어긋나면 덮어쓰기 차단
    if not is_krx_intraday() and items:
        mismatches = []
        checked = 0
        for x in items:
            cs = x.get("closes") or []
            pc = x.get("prev_close")
            if cs and pc:
                checked += 1
                if abs(float(pc) - float(cs[-1])) > max(5.0, float(cs[-1]) * 0.002):
                    mismatches.append((x.get("code"), pc, cs[-1]))
        if checked >= 10 and len(mismatches) / checked > 0.10:
            raise RuntimeError(
                f"prev_close != closes[-1] 이상 감지 ({len(mismatches)}/{checked}종, 예: {mismatches[:3]}) — market.json 갱신 차단"
            )

    with open(market_path, "r", encoding="utf-8") as f:
        market = json.load(f)

    existing_etf = market.get("etf") if isinstance(market.get("etf"), dict) else {}
    if skip_same_us_date and existing_etf.get("us_date") == payload.get("us_date"):
        print(f"[SKIP] us_date({payload.get('us_date')})가 기존 market.json과 동일해 덮어쓰기를 건너뜁니다.")
        return False

    fx_chg = payload.get("fx_chg")
    market["hub_etf_list"] = {
        "updated": payload["updated"],
        "us_date": payload["us_date"],
        "us_date_label": payload["us_date_label"],
        "fx_chg": fx_chg,
        "fx_now": payload.get("fx_now"),
        "fx_prev": payload.get("fx_prev"),
        "count": payload["count"],
        "items": payload["items"],
    }
    market["etf"] = {
        "updated": payload["updated"],
        "us_date": payload["us_date"],
        "us_date_label": payload["us_date_label"],
        "fx_chg": fx_chg,
        "fx_pct": fx_chg,
        "fx_now": payload.get("fx_now"),
        "fx_prev": payload.get("fx_prev"),
        "list": payload["items"],
        "count": payload["count"],
        "is_volatile": bool(payload.get("is_volatile", False)),
        "vol_mode": payload.get("vol_mode", "평소장"),
    }
    market["updated_at"] = dt.datetime.now(KST).isoformat(timespec="seconds")

    tmp_path = market_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(market, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp_path, market_path)
    print(f"[OK] {market_path} 동기화 완료 (etf {len(payload['items'])}종 / hub_etf_list {len(payload['items'])}종)")
    return True


def main():
    ap = argparse.ArgumentParser(description="국내 상장 해외ETF 시총 상위 N종 미국장 마감 기준 예상가 계산")
    ap.add_argument("--out", default="", help="결과 JSON 저장 경로 (비우면 파일 미저장)")
    ap.add_argument("--update-market", default="", help="대상 market.json 경로 (지정 시 etf·hub_etf_list 1:1 동기화)")
    ap.add_argument("--skip-same-us-date", action="store_true", help="us_date가 기존 market.json과 같으면 덮어쓰기 스킵")
    ap.add_argument("--push", action="store_true", help="미니앱 state hub_etf_list 로 저장")
    ap.add_argument("--limit", type=int, default=100, help="시총 상위 몇 종까지 계산할지 (기본 100)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--delay", type=float, default=0.05)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    out_path = args.out or None
    payload = build(out_path=out_path, workers=args.workers, delay=args.delay,
                    verbose=not args.quiet, limit=args.limit)
    if args.update_market:
        if payload.get("count") != args.limit:
            print(f"[WARN] 계산 종목 수({payload.get('count')})가 목표({args.limit})와 달라 market.json 갱신을 건너뜁니다.", file=sys.stderr)
            return 1
        update_market_json(args.update_market, payload, skip_same_us_date=args.skip_same_us_date)
    if args.push:
        if not out_path:
            raise RuntimeError("--push 사용 시 --out 경로를 지정해야 합니다.")
        push_state(out_path)
    return 0 if payload.get("count") == args.limit else 1


if __name__ == "__main__":
    sys.exit(main())
