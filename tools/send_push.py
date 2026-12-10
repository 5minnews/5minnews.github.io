#!/usr/bin/env python3
"""오늘 신문이 올라오면 OneSignal로 아침 7시(한국 시간) 알림을 예약한다.

GitHub Actions에서 실행. 필요한 비밀값(GitHub Secrets): ONESIGNAL_APP_ID, ONESIGNAL_API_KEY
- 7시 전이면 오늘 07:00 KST로 예약, 7시가 지났으면 바로 보낸다. (2026-12-10부터 8시→7시, 사용자 결정)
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
SITE = "https://5minnews.github.io/"
ROOT = Path(__file__).resolve().parent.parent
# 2026-12-10 대시보드 확인: 이 앱의 기본 묶음 이름은 "Total Users". 예전 목록(Total Subscriptions 등)은 없는 이름이라
# 매번 "All included players are not subscribed"가 찍혀 구독자 0명처럼 보였음(실제로는 All로 2명에게 전달).
SEGMENTS = ["Total Users", "All"]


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

    base = {
        "app_id": app_id,
        "target_channel": "push",
        "headings": {"en": "오분뉴스", "ko": "오분뉴스"},
        "contents": {"en": text, "ko": text},
        "url": SITE + "?src=push",  # 방문자 통계(GoatCounter)에서 알림으로 들어온 수를 세기 위한 표시
        # 2026-12-10: 기본(Normal)이면 안드로이드가 화면 꺼진 절전 상태에서 알림을 미뤄 "안 온 것"처럼 보임 → 높음(10)
        "priority": 10,
    }
    send_at = now.replace(hour=7, minute=0, second=0, microsecond=0)
    if not test and now < send_at:
        base["send_after"] = send_at.strftime("%Y-%m-%d %H:%M:%S GMT+0900")

    # 앱마다 기본 구독자 묶음(세그먼트) 이름이 달라서 차례로 시도한다.
    for seg in SEGMENTS:
        body = dict(base, included_segments=[seg])
        body["idempotency_key"] = str(uuid.uuid4()) if test else str(uuid.uuid5(uuid.NAMESPACE_URL, f"{SITE}{today}/{seg}"))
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
            print(f"[{seg}] OneSignal 오류 {e.code}: {e.read().decode()[:300]}")
            continue
        errs = res.get("errors")
        if errs or not res.get("id"):
            # 2026-12-10: 'All' 묶음이 오류와 함께 id를 돌려줘 '예약 완료'로 잘못 찍혔음 → 오류가 있으면 실패로 본다
            print(f"[{seg}] 보낼 대상 없음 또는 오류: {errs}")
            continue
        when = base.get("send_after", "지금 바로")
        print(f"알림 예약 완료: {when} / 대상 묶음: {seg} / 문구: {text} / id: {res.get('id')}")
        return 0

    print("::error::어느 구독자 묶음으로도 보내지 못했습니다. 구독자가 0명이거나(주소를 옮기면 예전 구독은 사라짐) "
          "세그먼트 이름이 다릅니다. OneSignal 대시보드 Audience에서 확인해 주세요.")
    return 1  # 빨간 X로 남겨 GitHub이 실패 메일을 보내게 한다(2026-12-10)


if __name__ == "__main__":
    sys.exit(main())
