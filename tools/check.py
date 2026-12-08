#!/usr/bin/env python3
"""오분뉴스 신문 파일 검사기.

사용법:
  python3 tools/check.py             # editions/ 안의 모든 신문과 index.json 검사
  python3 tools/check.py --cleanup   # 검사 전에 90일 지난 신문을 지우고 index.json을 다시 씀

오류가 하나라도 있으면 종료 코드 1. 경고는 종료 코드에 영향 없음.
"""
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
ED = ROOT / "editions"
KEEP_DAYS = 90
ORDER = ["world", "korea", "faith", "money", "hot"]
MAX_AGE = {"lead": 2, "world": 2, "korea": 2, "faith": 7, "money": 2, "hot": 3, "good": 7}
SKY = {"sun", "partly", "cloud", "rain", "snow"}
HANGUL = re.compile(r"[가-힣]")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# 영어 기사로 가는 주소(한국어판이 따로 있는 곳은 경로로 판단)
EN_HOSTS = {
    "reuters.com", "apnews.com", "bbc.com", "bbc.co.uk", "cnn.com", "nytimes.com",
    "washingtonpost.com", "theguardian.com", "aljazeera.com", "bloomberg.com",
    "wsj.com", "ft.com", "npr.org", "foxnews.com", "nbcnews.com", "cnbc.com",
    "yahoo.com", "en.yna.co.kr", "koreaherald.com", "koreatimes.co.kr",
    "koreajoongangdaily.joins.com", "wikipedia.org",
}
LIST_HINTS = ("/rank", "/ranking", "/list", "/search", "/tag/", "/section")
# 2026-12-09 신문부터: 코너별 기사 4개 + 증시 숫자 줄(market). 그 전 신문은 3개, 증시 없음.
RULES_FROM = date(2026, 12, 9)
MARKET_KEYS = ["코스피", "원/달러 환율", "나스닥"]
CHG_RE = re.compile(r"^[+\-]?\d[\d,]*(\.\d+)?(%|원)$")
MARKET_MAX_AGE = 5  # 주말·연휴를 넘겨도 마지막 거래일 마감이면 됨

errors, warnings = [], []


def err(f, msg):
    errors.append(f"[오류] {f}: {msg}")


def warn(f, msg):
    warnings.append(f"[경고] {f}: {msg}")


def kst_today():
    return datetime.now(timezone(timedelta(hours=9))).date()


def to_date(s):
    return date.fromisoformat(s)


def check_url(f, where, url):
    if not isinstance(url, str) or not url.startswith("https://"):
        err(f, f"{where} 주소는 https:// 로 시작해야 해요: {url!r}")
        return
    p = urlparse(url)
    host = p.hostname or ""
    bare = host[4:] if host.startswith("www.") else host
    if any(bare == h or bare.endswith("." + h) for h in EN_HOSTS):
        err(f, f"{where} 영어 기사 주소예요. 한국어 기사로 바꿔 주세요: {host}")
    if "/en/" in p.path or p.path.startswith("/en"):
        err(f, f"{where} 영어판 경로(/en)예요: {url}")
    if any(h in p.path.lower() for h in LIST_HINTS):
        warn(f, f"{where} 기사 페이지가 아니라 목록·순위 페이지 같아요: {url}")


def check_item(f, where, it, ed_date, kind, strict, need_why=False):
    if not isinstance(it, dict):
        err(f, f"{where} 형식이 잘못됐어요")
        return
    for k in ("t", "s", "src", "url"):
        if not str(it.get(k, "")).strip():
            err(f, f"{where} '{k}'가 비어 있어요")
    t, s = str(it.get("t", "")), str(it.get("s", ""))
    if t and not HANGUL.search(t):
        err(f, f"{where} 제목이 한국어가 아니에요: {t}")
    if kind != "lead":
        if len(t) > 38:
            warn(f, f"{where} 제목이 길어요({len(t)}자, 38자 이하 권장)")
        if len(s) > 60:
            warn(f, f"{where} 요약이 길어요({len(s)}자, 60자 이하 권장)")
    if need_why and not str(it.get("why", "")).strip():
        err(f, f"{where} '왜 중요해?(why)'가 비어 있어요")
    check_url(f, where, it.get("url"))
    d = it.get("d")
    if not d:
        (warn if not strict else err)(f, f"{where} 기사 날짜(d)가 없어요")
        return
    if not DATE_RE.match(str(d)):
        err(f, f"{where} 기사 날짜 형식이 잘못됐어요: {d}")
        return
    age = (ed_date - to_date(d)).days
    if age < 0:
        err(f, f"{where} 기사 날짜가 신문 날짜보다 미래예요: {d}")
    elif age > MAX_AGE[kind]:
        (err if strict else warn)(f, f"{where} 기사가 {age}일 지났어요(한도 {MAX_AGE[kind]}일): {d}")


def check_market(f, m, ed_date, strict):
    if not isinstance(m, dict):
        (err if strict else warn)(f, "증시 숫자 줄(market)이 없어요")
        return
    asof = str(m.get("asof", ""))
    if not DATE_RE.match(asof):
        err(f, f"market.asof(마감 날짜) 형식이 잘못됐어요: {asof!r}")
    else:
        age = (ed_date - to_date(asof)).days
        if age < 1:
            err(f, f"market.asof는 신문 날짜보다 앞선 거래일이어야 해요(새벽 6시 반엔 오늘 장이 안 열림): {asof}")
        elif age > MARKET_MAX_AGE:
            err(f, f"증시 숫자가 {age}일 지났어요(한도 {MARKET_MAX_AGE}일): {asof}")
    items = m.get("items") or []
    keys = [it.get("k") for it in items if isinstance(it, dict)]
    if keys != MARKET_KEYS:
        err(f, f"market.items는 {MARKET_KEYS} 순서여야 해요: {keys}")
    for it in items:
        if not isinstance(it, dict):
            continue
        k = it.get("k", "?")
        v, chg = str(it.get("v", "")), str(it.get("chg", "")).replace(" ", "")
        if not re.search(r"\d", v):
            err(f, f"증시 {k} 값(v)이 숫자가 아니에요: {v!r}")
        if not CHG_RE.match(chg):
            err(f, f"증시 {k} 등락(chg)은 '+0.84%', '-3.2원'처럼 써야 해요: {chg!r}")
        check_url(f, f"증시 {k}", it.get("url"))
    say = str(m.get("say", ""))
    if len(say) > 45:
        warn(f, f"market.say가 길어요({len(say)}자, 45자 이하 권장)")


def check_edition(path):
    f = path.name
    try:
        ed = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        err(f, f"JSON을 읽을 수 없어요: {e}")
        return
    ds = ed.get("date", "")
    if ds != path.stem or not DATE_RE.match(ds):
        err(f, f"date({ds})가 파일 이름과 달라요")
        return
    ed_date = to_date(ds)
    strict = not ed.get("sample", False)

    w = ed.get("weather")
    if not isinstance(w, dict):
        err(f, "weather가 없어요")
    else:
        if w.get("sky") not in SKY:
            err(f, f"weather.sky는 {sorted(SKY)} 중 하나여야 해요: {w.get('sky')}")
        for k in ("city", "label"):
            if not str(w.get(k, "")).strip():
                err(f, f"weather.{k}가 비어 있어요")
        lo, hi = w.get("lo"), w.get("hi")
        if not all(isinstance(x, (int, float)) for x in (lo, hi)):
            err(f, "weather.lo/hi는 숫자여야 해요")
        elif lo > hi:
            err(f, f"최저기온({lo})이 최고기온({hi})보다 높아요")

    check_item(f, "1면", ed.get("lead"), ed_date, "lead", strict, need_why=True)

    secs = ed.get("sections")
    if not isinstance(secs, list):
        err(f, "sections가 없어요")
        secs = []
    ids = [s.get("id") for s in secs if isinstance(s, dict)]
    if ids != ORDER:
        err(f, f"코너 순서는 {ORDER} 여야 해요: {ids}")
    for s in secs:
        if not isinstance(s, dict):
            continue
        sid = s.get("id")
        items = s.get("items") or []
        need = 4 if ed_date >= RULES_FROM else 3
        if len(items) != need:
            err(f, f"{s.get('name', sid)} 코너는 {need}개여야 해요(지금 {len(items)}개)")
        for i, it in enumerate(items, 1):
            check_item(f, f"{s.get('name', sid)} {i}번", it, ed_date, sid if sid in MAX_AGE else "world", strict)

    if ed.get("market") or ed_date >= RULES_FROM:
        check_market(f, ed.get("market"), ed_date, strict)

    if ed.get("good"):
        check_item(f, "좋은 소식", ed["good"], ed_date, "good", strict)
    else:
        (err if strict else warn)(f, "오늘의 좋은 소식(good)이 없어요")

    word = ed.get("word") or {}
    if not str(word.get("w", "")).strip() or not str(word.get("d", "")).strip():
        err(f, "오늘의 한 단어(word.w, word.d)가 비어 있어요")

    push = str(ed.get("push", ""))
    if not push.strip():
        err(f, "push(아침 알림 문구)가 비어 있어요")
    elif len(push) > 40:
        warn(f, f"push 문구가 길어요({len(push)}자, 40자 이하 권장)")

    urls = [it.get("url") for it in [ed.get("lead"), ed.get("good")] if isinstance(it, dict)]
    urls += [it.get("url") for s in secs if isinstance(s, dict) for it in (s.get("items") or []) if isinstance(it, dict)]
    dup = {u for u in urls if u and urls.count(u) > 1}
    for u in dup:
        err(f, f"같은 기사가 두 번 실렸어요: {u}")


def cleanup():
    files = sorted(p for p in ED.glob("*.json") if DATE_RE.match(p.stem))
    if not files:
        return
    cutoff = kst_today() - timedelta(days=KEEP_DAYS)
    for p in files:
        if to_date(p.stem) < cutoff:
            p.unlink()
            print(f"[정리] 90일 지난 신문 삭제: {p.name}")


def check_index(write=False):
    files = sorted((p.stem for p in ED.glob("*.json") if DATE_RE.match(p.stem)), reverse=True)
    idx_path = ED / "index.json"
    if write:
        idx_path.write_text(json.dumps({"dates": files}, ensure_ascii=False) + "\n", encoding="utf-8")
        return
    try:
        idx = json.loads(idx_path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        err("index.json", f"읽을 수 없어요: {e}")
        return
    if idx.get("dates") != files:
        err("index.json", f"dates가 실제 신문 파일과 달라요. 파일 기준(최신순): {files}")


def main():
    do_clean = "--cleanup" in sys.argv
    if do_clean:
        cleanup()
        check_index(write=True)
    for p in sorted(ED.glob("*.json")):
        if p.name == "index.json":
            continue
        if not DATE_RE.match(p.stem):
            err(p.name, "파일 이름은 YYYY-MM-DD.json 이어야 해요")
            continue
        check_edition(p)
    check_index()
    for line in warnings + errors:
        print(line)
    print(f"검사 끝: 오류 {len(errors)}개, 경고 {len(warnings)}개")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
