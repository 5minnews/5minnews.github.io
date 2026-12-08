#!/usr/bin/env python3
"""서울 오늘 날씨 (오분뉴스 매일 발행용) — 기상청 동네예보 RSS(공식, 키 필요 없음).

사용법:
  python3 tools/weather.py            # 오늘(한국 시간) 서울 종로구 예보

출력:
  발표 시각, 오늘 최저/최고 기온, 3시간 간격 하늘·비/눈, 그리고 신문 JSON에 넣을 weather 한 줄.
  예) WEATHER {"city": "서울", "sky": "rain", "label": "흐리고 비", "lo": 5, "hi": 9}
최저/최고가 예보에 없으면(발표 시각에 따라 비는 경우) 시간별 기온의 최저·최고로 대신하고 '(시간별 기온 기준)'이라 적는다.
실패하면 'FAIL 이유' — 그때는 국내 언론의 오늘 날씨 기사로 확인한다.
"""
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
ZONE = "1111061500"  # 서울 종로구 종로1·2·3·4가동 (서울 관측소가 있는 종로구)
URL = f"https://www.weather.go.kr/w/rss/dfs/hr1-forecast.do?zone={ZONE}"
SKY = {"1": "맑음", "3": "구름많음", "4": "흐림"}
# 강수형태: 1 비, 2 비/눈, 3 눈, 4 소나기, 5 빗방울, 6 빗방울눈날림, 7 눈날림
RAIN, SNOW = {"1", "2", "4", "5", "6"}, {"3", "7"}


def main():
    p = subprocess.run(["curl", "-sL", "--max-time", "20", "-A", "Mozilla/5.0", URL], capture_output=True)
    x = p.stdout.decode("utf-8", "replace")
    tm = re.search(r"<tm>(\d{12})</tm>", x)
    if not tm:
        print("FAIL 기상청 예보를 받지 못함")
        sys.exit(1)
    issued = datetime.strptime(tm.group(1), "%Y%m%d%H%M").replace(tzinfo=KST)
    today = datetime.now(KST).date()
    rows = []
    for d in re.findall(r"<data seq=\"\d+\">(.*?)</data>", x, re.S):
        g = dict(re.findall(r"<(\w+)>([^<]*)</\1>", d))
        # day: 발표일 기준 0=당일, 1=내일 … / hour: 그날의 시(24=다음날 0시)
        day = issued.date() + timedelta(days=int(g["day"]))
        hour = int(g["hour"])
        if hour == 24:
            continue
        if day == today:
            rows.append((hour, g))
    if not rows:
        print(f"FAIL 오늘({today}) 예보 줄이 없음 — 발표 {issued:%Y-%m-%d %H:%M}")
        sys.exit(1)
    temps = [float(g["temp"]) for _, g in rows]
    tmn = [float(g["tmn"]) for _, g in rows if g.get("tmn") not in (None, "", "-999.0")]
    tmx = [float(g["tmx"]) for _, g in rows if g.get("tmx") not in (None, "", "-999.0")]
    note = ""
    lo = round(min(tmn)) if tmn else None
    hi = round(max(tmx)) if tmx else None
    if lo is None or hi is None:
        note = " (시간별 기온 기준)"
        lo = round(min(temps)) if lo is None else lo
        hi = round(max(temps)) if hi is None else hi
    day_rows = [g for h, g in rows if 6 <= h <= 21] or [g for _, g in rows]
    rain_h = [h for h, g in rows if g["pty"] in RAIN and 6 <= h <= 23]
    snow_h = [h for h, g in rows if g["pty"] in SNOW and 6 <= h <= 23]
    skies = [g["sky"] for g in day_rows]
    top = max(set(skies), key=skies.count)
    sky = {"1": "sun", "3": "partly", "4": "cloud"}.get(top, "cloud")
    label = {"1": "맑음", "3": "구름 많음", "4": "흐림"}.get(top, "흐림")
    if snow_h:
        sky = "snow"
        label = "눈" if len(snow_h) >= 4 else "한때 눈"
    elif rain_h:
        sky = "rain"
        label = ("흐리고 비" if top == "4" else "비") if len(rain_h) >= 4 else f"{label}, 한때 비"
    print(f"기상청 동네예보 서울 종로구 · 발표 {issued:%Y-%m-%d %H:%M}")
    print(f"오늘 {today} 최저 {lo}도 / 최고 {hi}도{note}")
    line = []
    for h, g in rows:
        if h % 3 == 0:
            w = g["wfKor"]
            line.append(f"{h}시 {g['temp'].rstrip('0').rstrip('.')}도 {w} 강수확률{g['pop']}%")
    print(" · ".join(line))
    if rain_h or snow_h:
        print(f"비/눈 예보 시각: {sorted(set(rain_h + snow_h))}")
    print("WEATHER " + json.dumps({"city": "서울", "sky": sky, "label": label, "lo": lo, "hi": hi},
                                  ensure_ascii=False))


if __name__ == "__main__":
    main()
