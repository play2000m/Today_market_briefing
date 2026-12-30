#!/usr/bin/env python3
"""3분증시 FCM 푸시 발송기.

- 라이브 https://play2000m.github.io/Today_market_briefing/data/market.json 을 HTTP 200으로 직접 재조회해
  실제 반영이 확인된 뒤에만 topic `market_updates`로 발송한다.
- 하루 1번 규칙은 web/data/push_state.json 으로 관리한다.
    · morning : hub_us_updated 와 hub_etf_list.updated 가 모두 오늘(KST) 날짜일 때 하루 1번
    · kr      : hub_kr_updated 가 오늘(KST) 날짜일 때 하루 1번
    · macro   : hub_macro_updated 날짜가 직전 기록과 달라졌을 때 1번
- 서비스 계정 JSON 은 환경변수 FIREBASE_SERVICE_ACCOUNT 에서 읽는다(JSON 원문 또는 base64).
- --dry-run : 실제 발송·상태 저장 없이 라이브 조회·조건 판별·토큰 발급까지만 점검한다.
"""
import argparse
import base64
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

KST = timezone(timedelta(hours=9))
REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = REPO_ROOT / "web" / "data" / "push_state.json"
LOCAL_MARKET = REPO_ROOT / "web" / "data" / "market.json"
LIVE_URL = "https://play2000m.github.io/Today_market_briefing/data/market.json"
TOPIC = "market_updates"
CHANNEL_ID = "market_updates"
DEFAULT_PROJECT_ID = "market-hub-26a67"
FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
TOKEN_URL = "https://oauth2.googleapis.com/token"

MESSAGES = {
    "morning": ("3분증시 아침 브리핑 도착", "미국증시·해외ETF 예상가 업데이트가 완료됐어요."),
    "kr": ("3분증시 국내증시 마감 브리핑", "오늘 국내증시 마감 정리가 완료됐어요."),
    "macro": ("3분증시 주요 경제지표 업데이트", "새로 발표된 경제지표가 반영됐어요."),
}

DATE_RE = re.compile(r"(\d{4})\s*[.\-/]\s*(\d{1,2})\s*[.\-/]\s*(\d{1,2})")


def log(msg):
    print(msg, flush=True)


def date_token(text):
    """'2026.12.24 (목) 06:00 ...' → '2026.12.24'. 없으면 ''."""
    m = DATE_RE.search(str(text or ""))
    if not m:
        return ""
    return "%04d.%02d.%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def load_state():
    data = load_json(STATE_PATH)
    if not isinstance(data, dict):
        data = {}
    return {
        "morning_date": str(data.get("morning_date") or ""),
        "kr_date": str(data.get("kr_date") or ""),
        "macro_updated": str(data.get("macro_updated") or ""),
    }


def save_state(state):
    out = {
        "morning_date": state.get("morning_date", ""),
        "kr_date": state.get("kr_date", ""),
        "macro_updated": state.get("macro_updated", ""),
        "updated_at": datetime.now(KST).strftime("%Y-%m-%dT%H:%M:%S+09:00"),
    }
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_PATH)


def evaluate(data, state, today, hour_kst=None):
    """발송해야 할 항목과 현재 날짜 필드를 돌려준다.

    - 00:00~05:59 KST 야간에는 macro 단독 푸시를 보류한다.
    - morning 푸시가 나갈 때 macro도 새 날짜라면 morning 본문에 합쳐 1번만 발송한다.
    """
    us = date_token(data.get("hub_us_updated"))
    etf = date_token((data.get("hub_etf_list") or {}).get("updated"))
    kr = date_token(data.get("hub_kr_updated"))
    macro = date_token(data.get("hub_macro_updated"))
    due = {}
    if us and etf and us == today and etf == today and state.get("morning_date") != today:
        due["morning"] = today
    if kr and kr == today and state.get("kr_date") != today:
        due["kr"] = today
    if macro and state.get("macro_updated") != macro:
        if "morning" in due:
            due["macro_merged"] = macro
        elif hour_kst is None or hour_kst >= 6:
            due["macro"] = macro
    fields = {"us": us, "etf": etf, "kr": kr, "macro": macro}
    return due, fields


def fetch_live(timeout=20):
    url = LIVE_URL + "?t=" + str(int(time.time()))
    try:
        r = requests.get(
            url,
            timeout=timeout,
            headers={"Cache-Control": "no-cache", "Pragma": "no-cache", "User-Agent": "3min-market-push/1.0"},
        )
    except Exception as e:
        return None, "요청 오류: %s" % e
    if r.status_code != 200:
        return None, "HTTP %s" % r.status_code
    try:
        return r.json(), "HTTP 200"
    except Exception as e:
        return None, "JSON 파싱 오류: %s" % e


def mask_email(email):
    try:
        local, domain = str(email).split("@", 1)
        return (local[:6] + "***@" + domain) if len(local) > 6 else ("***@" + domain)
    except Exception:
        return "***"


def describe_sa(sa):
    """서비스 계정 파싱 결과 점검(비밀값 비노출)."""
    email = str(sa.get("client_email") or "")
    key = str(sa.get("private_key") or "")
    return json.dumps({
        "email": mask_email(email),
        "email_len": len(email),
        "email_format_ok": bool(re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.gserviceaccount\.com", email)),
        "project_id": sa.get("project_id"),
        "has_key_id": bool(sa.get("private_key_id")),
        "key_len": len(key),
        "key_header_ok": key.startswith("-----BEGIN PRIVATE KEY-----"),
        "key_footer_ok": "-----END PRIVATE KEY-----" in key,
        "key_newlines": key.count("\n"),
    }, ensure_ascii=False)


def describe_secret(raw):
    """시크릿 형식 점검용 요약(값 자체는 절대 출력하지 않는다)."""
    d = {
        "len": len(raw),
        "has_newline": "\n" in raw,
        "has_cr": "\r" in raw,
        "starts_brace": raw.lstrip().startswith("{"),
        "ends_brace": raw.rstrip().endswith("}"),
        "has_client_email": "client_email" in raw,
        "has_private_key": "private_key" in raw,
        "has_escaped_newline": "\\n" in raw,
        "looks_base64": bool(re.fullmatch(r"[A-Za-z0-9+/=\s]+", raw)),
    }
    try:
        json.loads(raw)
        d["json"] = "OK"
    except Exception as e:
        d["json"] = "FAIL: %s" % str(e)[:120]
    return json.dumps(d, ensure_ascii=False)


def load_service_account():
    raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
    if not raw:
        return None
    try:
        sa = json.loads(raw)
    except Exception:
        try:
            sa = json.loads(base64.b64decode(raw).decode("utf-8"))
        except Exception:
            sa = None
    if sa is None:
        # private_key 안에 실제 줄바꿈이 그대로 들어가 JSON이 깨진 경우를 살린다.
        m_email = re.search(r'"client_email"\s*:\s*"([^"]+)"', raw)
        m_key = re.search(r'"private_key"\s*:\s*"(-----BEGIN[^"]+?-----END[^"]+?)"\s*(?:,|\})', raw, re.S)
        m_proj = re.search(r'"project_id"\s*:\s*"([^"]+)"', raw)
        if m_email and m_key:
            key = m_key.group(1).replace("\\n", "\n").replace("\r", "")
            sa = {
                "client_email": m_email.group(1),
                "private_key": key,
                "project_id": m_proj.group(1) if m_proj else DEFAULT_PROJECT_ID,
            }
    if not isinstance(sa, dict) or not sa.get("client_email") or not sa.get("private_key"):
        return None
    # 시크릿 붙여넣기 과정에서 긴 줄이 줄바꿈(CR/LF)으로 끊긴 경우를 보정한다.
    sa["client_email"] = re.sub(r"\s+", "", str(sa.get("client_email")))
    sa["private_key"] = str(sa.get("private_key")).replace("\r", "").strip() + "\n"
    if sa.get("project_id"):
        sa["project_id"] = re.sub(r"\s+", "", str(sa.get("project_id")))
    return sa


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def get_access_token(sa):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time())
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {
        "iss": sa["client_email"],
        "scope": FCM_SCOPE,
        "aud": TOKEN_URL,
        "iat": now,
        "exp": now + 3600,
    }
    signing_input = (
        b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
        + "."
        + b64url(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    )
    key = serialization.load_pem_private_key(sa["private_key"].encode("utf-8"), password=None)
    signature = key.sign(signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
    assertion = signing_input + "." + b64url(signature)

    r = requests.post(
        TOKEN_URL,
        data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion},
        timeout=20,
    )
    if r.status_code != 200:
        raise RuntimeError("OAuth 토큰 발급 실패: HTTP %s %s" % (r.status_code, r.text[:300]))
    return r.json()["access_token"]


def send_fcm(access_token, project_id, kind, title, body, stamp, topic=TOPIC):
    url = "https://fcm.googleapis.com/v1/projects/%s/messages:send" % project_id
    payload = {
        "message": {
            "topic": topic,
            "notification": {"title": title, "body": body},
            "data": {"kind": kind, "date": stamp},
            "android": {
                "priority": "high",
                "notification": {"channel_id": CHANNEL_ID, "sound": "default"},
            },
        }
    }
    r = requests.post(
        url,
        headers={"Authorization": "Bearer %s" % access_token, "Content-Type": "application/json"},
        json=payload,
        timeout=20,
    )
    if r.status_code != 200:
        raise RuntimeError("FCM 발송 실패(%s): HTTP %s %s" % (kind, r.status_code, r.text[:300]))
    return r.json()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="발송·상태 저장 없이 조건과 토큰만 점검")
    ap.add_argument("--max-wait", type=int, default=180, help="Pages 반영 지연을 기다리는 최대 초(기본 180)")
    args = ap.parse_args()

    now = datetime.now(KST)
    today = now.strftime("%Y.%m.%d")
    state = load_state()
    local = load_json(LOCAL_MARKET) or {}
    local_fields = evaluate(local, state, today, now.hour)[1] if local else {}

    log("[FCM] 실행 시각(KST): %s / 오늘: %s / dry-run: %s" % (now.strftime("%Y-%m-%d %H:%M:%S"), today, args.dry_run))
    log("[FCM] 현재 상태: %s" % json.dumps(state, ensure_ascii=False))
    log("[FCM] 저장소 market.json: %s" % json.dumps(local_fields, ensure_ascii=False))
    if os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip():
        log("[FCM] 시크릿 점검: %s" % describe_secret(os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()))

    # 발송 대상이 없어도 매 실행마다 서비스 계정 파싱·토큰 발급을 한 번 점검해 로그로 남긴다.
    sa = load_service_account()
    sa_raw = os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip()
    token = None
    if sa_raw and sa is None:
        log("[FCM] ERROR: FIREBASE_SERVICE_ACCOUNT 시크릿을 서비스 계정 JSON으로 해석하지 못했습니다.")
    elif sa is not None:
        log("[FCM] 서비스 계정 점검: %s" % describe_sa(sa))
        try:
            token = get_access_token(sa)
            log("[FCM] 서비스 계정 파싱·토큰 발급 OK (client_email=%s, project_id=%s, 토큰 길이 %d)"
                % (mask_email(sa.get("client_email")), sa.get("project_id") or DEFAULT_PROJECT_ID, len(token)))
        except Exception as e:
            log("[FCM] ERROR: 서비스 계정 토큰 발급 실패 — %s" % e)

    # 운영 점검용 셀프테스트: 저장소에 scripts/fcm_selftest.flag 가 있을 때만 구독자 없는 테스트 토픽으로 1건 보낸다.
    if (not args.dry_run) and (REPO_ROOT / "scripts" / "fcm_selftest.flag").exists():
        if sa is not None and token is not None:
            try:
                resp = send_fcm(token, str(sa.get("project_id") or DEFAULT_PROJECT_ID), "selftest",
                                "3분증시 푸시 점검", "푸시 발송 경로 점검용 테스트입니다.", today,
                                topic="market_updates_selftest")
                log("[FCM] 셀프테스트 발송 성공(테스트 토픽): %s" % json.dumps(resp, ensure_ascii=False)[:200])
            except Exception as e:
                log("[FCM] ERROR: 셀프테스트 발송 실패 — %s" % e)
        else:
            log("[FCM] ERROR: 셀프테스트 불가 — 서비스 계정/토큰 없음")

    deadline = time.time() + max(0, args.max_wait)
    live = None
    info = ""
    due = {}
    fields = {}
    propagated = False
    attempt = 0
    while True:
        attempt += 1
        live, info = fetch_live()
        if live is not None:
            due, fields = evaluate(live, state, today, now.hour)
            # 저장소 market.json(방금 배포한 값)과 라이브가 같아야 '실제 반영 확인'이 된 것으로 본다.
            propagated = True if not local_fields else (fields == local_fields)
            log("[FCM] 라이브 %s 조회 %d회차: us=%s etf=%s kr=%s macro=%s (저장소와 %s) → 발송 대상=%s"
                % (info, attempt, fields["us"], fields["etf"], fields["kr"], fields["macro"],
                   "일치" if propagated else "불일치", ",".join(due.keys()) or "없음"))
            if propagated:
                break
        else:
            log("[FCM] 라이브 조회 실패(%d회차): %s" % (attempt, info))
        if time.time() + 5 > deadline:
            break
        time.sleep(min(10, max(1, int(deadline - time.time()))))

    if not propagated:
        log("[FCM] 라이브 market.json이 저장소 값과 달라(배포 지연) 이번 실행에서는 발송하지 않습니다.")
        sys.exit(0 if args.dry_run else 2)

    if not due:
        if args.dry_run:
            log("[FCM] dry-run: 발송 대상 없음 — 토큰 점검 %s" % ("OK" if token else "실패/시크릿 없음"))
            if sa is not None and token is None:
                sys.exit(1)
        else:
            log("[FCM] 발송 대상 없음 — 종료")
        return

    if sa is None:
        log("[FCM] ERROR: FIREBASE_SERVICE_ACCOUNT 시크릿이 없거나 형식이 잘못되어 발송할 수 없습니다.")
        sys.exit(2)
    project_id = str(sa.get("project_id") or DEFAULT_PROJECT_ID)
    if token is None:
        try:
            token = get_access_token(sa)
            log("[FCM] 토큰 재발급 OK (길이 %d)" % len(token))
        except Exception as e:
            log("[FCM] ERROR: %s" % e)
            sys.exit(2)

    if args.dry_run:
        log("[FCM] dry-run: 토큰 발급 성공(길이 %d) · 발송 대상 %s · 실제 발송과 상태 저장은 생략" % (len(token), ",".join(due.keys())))
        return

    sent = []
    macro_merged = due.get("macro_merged")
    expected_kinds = [k for k in ("morning", "kr", "macro") if k in due]
    for kind in expected_kinds:
        title, body = MESSAGES[kind]
        if kind == "morning" and macro_merged:
            macro_title = str(live.get("hub_macro_title") or "").strip()
            if macro_title:
                body = "미국증시·해외ETF·경제지표(%s) 업데이트가 완료됐어요." % macro_title
            else:
                body = "미국증시·해외ETF·주요 경제지표 업데이트가 완료됐어요."
        stamp = due[kind]
        try:
            resp = send_fcm(token, project_id, kind, title, body, stamp)
            log("[FCM] 발송 성공: %s → %s" % (kind, json.dumps(resp, ensure_ascii=False)[:200]))
            sent.append(kind)
        except Exception as e:
            log("[FCM] ERROR: %s" % e)

    if "morning" in sent:
        state["morning_date"] = due["morning"]
        if macro_merged:
            state["macro_updated"] = macro_merged
    if "kr" in sent:
        state["kr_date"] = due["kr"]
    if "macro" in sent:
        state["macro_updated"] = due["macro"]
    if sent:
        save_state(state)
        log("[FCM] 상태 저장: %s" % json.dumps(state, ensure_ascii=False))
    if len(sent) != len(expected_kinds):
        sys.exit(2)


if __name__ == "__main__":
    main()
