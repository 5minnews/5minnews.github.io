#!/usr/bin/env python3
"""오늘 신문이 올라오면 OneSignal로 아침 8시(한국 시간) 알림을 예약한다.

GitHub Actions에서 실행. 필요한 비밀값(GitHub Secrets): ONESIGNAL_APP_ID, ONESIGNAL_API_KEY
- 8시 전이면 오늘 08:00 KST로 예약, 8시가 지났으면 바로 보낸다.
- 같은 날짜는 한 번만 보낸다(idempotency_key = 날짜로 만든 고정 UUID). 신문을 고쳐 다시 올려도 두 번 가지 않는다.
- TEST=1 이면 날짜와 상관없이 지금 바로 '테스트' 알림을 보낸다(키는 매번 새로).
"""
import json
import os
import sys
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
SITE = "https://jdh0818.github.io/5min-news/"
ROOT = Path(__file__).resolve().parent.parent


def main():
    app_id = os.environ.get("ONESIGNAL_APP_ID", "").strip()
    key = os.environ.get("ONESIGNAL_API_KEY", "").strip()
    if not app_id or not key:
        print("ONESIGNAL_APP_ID / ONESIGNAL_API_KEY 비밀값이 없어 알림을 건너뜁니다.")
        return 0
    test = os.environ.get("TEST") == "1"
    now = datetime.now(KST)
    today = now.date().isoformat()
    ed_path = ROOT / "editions" / f"{today}.json"
    if not ed_path.exists():
        if not test:
            print(f"오늘({today}) 신문이 없어 알림을 건너뜁니다.")
            return 0
        text = "오분뉴스 알림 테스트예요 ☕"
    else:
        ed = json.loads(ed_path.read_text(encoding="utf-8"))
        if ed.get("sample") and not test:
            print("시안(sample) 신문이라 알림을 건너뜁니다.")
            return 0
        text = (ed.get("push") or "").strip() or "☕ 오늘의 오분뉴스가 나왔어요"
        if test:
            text = "[테스트] " + text

    body = {
        "app_id": app_id,
        "target_channel": "push",
        "included_segments": ["Total Subscriptions"],
        "headings": {"en": "오분뉴스", "ko": "오분뉴스"},
        "contents": {"en": text, "ko": text},
        "url": SITE,
        "idempotency_key": str(uuid.uuid4()) if test else str(uuid.uuid5(uuid.NAMESPACE_URL, SITE + today)),
    }
    send_at = now.replace(hour=8, minute=0, second=0, microsecond=0)
    if not test and now < send_at:
        body["send_after"] = send_at.strftime("%Y-%m-%d %H:%M:%S GMT+0900")
    req = urllib.request.Request(
        "https://api.onesignal.com/notifications",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json; charset=utf-8", "Authorization": f"Key {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            res = json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        print(f"OneSignal 오류 {e.code}: {e.read().decode()[:500]}")
        return 1
    if res.get("errors"):
        print(f"OneSignal 오류: {res['errors']}")
        return 1
    when = body.get("send_after", "지금 바로")
    print(f"알림 예약 완료: {when} / 문구: {text} / id: {res.get('id')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
