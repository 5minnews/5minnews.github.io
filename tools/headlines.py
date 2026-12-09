#!/usr/bin/env python3
"""오늘의 기사 후보 모으기 (오분뉴스 매일 발행용).

국내 언론사 첫 화면·코너 화면에서 최근 기사 제목과 주소만 뽑아 한 줄씩 보여 준다.
주소에 날짜가 들어 있는 언론사는 최근 며칠(기본: 오늘·어제·그제) 기사만 남긴다.
웹 검색보다 빠르고, 지난해 기사나 영어 기사가 섞이지 않는다.

사용법:
  python3 tools/headlines.py                 # 모든 코너
  python3 tools/headlines.py world money     # 고른 코너만 (lead world korea faith money hot good market)
  python3 tools/headlines.py --days 1 hot    # 오늘·어제 기사만
  python3 tools/headlines.py --max 15 korea  # 언론사마다 최대 15개(기본 20)

출력: '[코너] 언론사 | 제목 | 주소'  (같은 주소는 한 번만)
최근 3일 신문(editions/)에 이미 실린 주소는 빼고 보여 준다(맨 끝에 뺀 개수 표시).
여기서 고른 후보는 반드시 tools/fetch.py 로 원문을 열어 날짜·사실을 확인한 뒤에 쓴다.
"""
import html
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

KST = timezone(timedelta(hours=9))

# 언론사별 기사 주소 모양. {d}는 YYYYMMDD 날짜 자리(주소에 날짜가 있는 곳만).
ART = {
    "연합뉴스": r"https://www\.yna\.co\.kr/view/AKR({d})\d+",
    "뉴시스": r"https://www\.newsis\.com/view/NIS[XI]({d})_\d+",
    "동아일보": r"https://www\.donga\.com/news/[A-Za-z]+/article/all/({d})/\d+/\d+",
    "한국경제": r"https://www\.hankyung\.com/article/({d})\d+[a-z]?",
    "경향신문": r"https://www\.khan\.co\.kr/article/({d})\d+",
    "국민일보": r"https://www\.kmib\.co\.kr/article/({d})\d+",
    "YTN": r"https://www\.ytn\.co\.kr/_ln/\d{4}_({d})\d+",
    "지디넷코리아": r"https://zdnet\.co\.kr/view/\?no=({d})\d+",
    "SBS": r"https://news\.sbs\.co\.kr/news/endPage\.do\?news_id=N\d+",
    "노컷뉴스": r"https://www\.nocutnews\.co\.kr/news/\d{6,}",
    "기독신문": r"https://www\.kidok\.com/news/articleView\.html\?idxno=\d+",
    "고신뉴스 KNC": r"https://www\.kosinnews\.com/news/articleView\.html\?idxno=\d+",
    "코람데오닷컴": r"https://www\.kscoramdeo\.com/news/articleView\.html\?idxno=\d+",
    "크리스천투데이": r"https://www\.christiantoday\.co\.kr/news/\d+",
    "국민일보 미션": r"https://www\.kmib\.co\.kr/article/({d})\d+",
    "CBS 노컷뉴스": r"https://www\.nocutnews\.co\.kr/news/\d{6,}",
    "GOODTV": r"https://news\.goodtv\.co\.kr/news/articleView\.html\?idxno=\d+",
}

# 코너별로 볼 화면. (언론사, 주소)
PAGES = {
    "lead": [("연합뉴스", "https://www.yna.co.kr/"), ("뉴시스", "https://www.newsis.com/"),
             ("동아일보", "https://www.donga.com/"), ("YTN", "https://www.ytn.co.kr/")],
    "world": [("연합뉴스", "https://www.yna.co.kr/international/all"),
              ("뉴시스", "https://www.newsis.com/RSS/international.xml"),
              ("동아일보", "https://www.donga.com/news/Inter")],
    "korea": [("연합뉴스", "https://www.yna.co.kr/politics/all"),
              ("연합뉴스", "https://www.yna.co.kr/society/all"),
              ("동아일보", "https://www.donga.com/news/Society"),
              ("YTN", "https://www.ytn.co.kr/news/list.php?mcd=0103")],
    # 기독교(독자 다수가 개혁주의 목회자): 개혁주의 교단지·매체 3곳(기독신문=예장합동, 고신뉴스=고신, 코람데오닷컴)
    # + 방송사 2곳(CBS 종교, GOODTV) + 일반 기독 언론 2곳. CTS 홈페이지 뉴스는 갱신이 늦고(2026-12 확인 시 11/23이 최신),
    # 극동방송은 뉴스 페이지가 없고, 기독교개혁신보(합신)는 사이트를 못 찾아 웹 검색으로 보충한다.
    "faith": [("기독신문", "https://www.kidok.com/"),
              ("고신뉴스 KNC", "https://www.kosinnews.com/"),
              ("코람데오닷컴", "https://www.kscoramdeo.com/"),
              ("CBS 노컷뉴스", "https://www.nocutnews.co.kr/news/life/list?c2=269"),
              ("GOODTV", "https://news.goodtv.co.kr/"),
              ("국민일보 미션", "https://www.kmib.co.kr/article/listing.asp?sid1=chr"),
              ("크리스천투데이", "https://www.christiantoday.co.kr/")],
    "money": [("연합뉴스", "https://www.yna.co.kr/economy/all"),
              ("한국경제", "https://www.hankyung.com/economy"),
              ("뉴시스", "https://www.newsis.com/RSS/economy.xml"),
              ("동아일보", "https://www.donga.com/news/Economy")],
    "hot": [("연합뉴스", "https://www.yna.co.kr/entertainment/all"),
            ("연합뉴스", "https://www.yna.co.kr/sports/all"),
            ("지디넷코리아", "https://zdnet.co.kr/"),
            ("YTN", "https://www.ytn.co.kr/news/list.php?mcd=0106")],
    # 좋은 소식: 아래 낱말이 든 제목만 남긴다. 없으면 웹 검색('기부', '미담' + 날짜)으로 보충.
    "good": [("연합뉴스", "https://www.yna.co.kr/rss/society.xml"),
             ("연합뉴스", "https://www.yna.co.kr/rss/people.xml"),
             ("뉴시스", "https://www.newsis.com/RSS/society.xml"),
             ("국민일보", "https://www.kmib.co.kr/")],
    # 증시 숫자 줄: 코스피·환율 마감, 뉴욕증시 마감 기사 찾기
    "market": [("연합뉴스", "https://www.yna.co.kr/rss/market.xml"),
               ("뉴시스", "https://www.newsis.com/RSS/economy.xml"),
               ("뉴시스", "https://www.newsis.com/"),
               ("한국경제", "https://www.hankyung.com/feed/finance")],
}
MARKET_WORDS = re.compile(r"(코스피|환율|원·달러|원/달러|뉴욕증시|나스닥|마감)")
GOOD_WORDS = re.compile(r"(기부|나눔|선행|미담|봉사|구조|살렸|감동|훈훈|따뜻|기적|희망|장학|후원|감사|첫\s|최초|되찾|돌려준|귀감|의인)")
FILTER = {"market": MARKET_WORDS, "good": GOOD_WORDS}


def get(url):
    p = subprocess.run(["curl", "-sL", "--compressed", "--max-time", "20", "-A", "Mozilla/5.0", url],
                       capture_output=True)
    raw = p.stdout
    m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4000], re.I)
    cs = (m.group(1).decode("ascii", "ignore").lower() if m else "utf-8")
    if cs in ("euc-kr", "ks_c_5601-1987", "ksc5601"):
        cs = "cp949"
    try:
        return raw.decode(cs, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


A_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S | re.I)
HREF = re.compile(r"href=[\"']([^\"']+)[\"']", re.I)
TITLE_ATTR = re.compile(r"title=[\"']([^\"']{8,})[\"']", re.I)


def clean(s):
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


ITEM = re.compile(r"<item\b.*?</item>", re.S | re.I)
RSS_DATE = re.compile(r"<(?:pubDate|dc:date)>\s*(.*?)\s*</", re.S | re.I)


def tag(block, name):
    m = re.search(rf"<{name}\b[^>]*>(.*?)</{name}>", block, re.S | re.I)
    if not m:
        return ""
    v = m.group(1).strip()
    v = re.sub(r"^<!\[CDATA\[(.*)\]\]>$", r"\1", v, flags=re.S)
    return clean(v)


def rss_day(s):
    """RSS 날짜(예: 'Tue, 08 Dec 2026 23:16:43 +0900', '2026-12-08 ...')를 KST YYYYMMDD로."""
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(s).astimezone(KST).strftime("%Y%m%d")
    except Exception:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
        return "".join(m.groups()) if m else None


def scan_rss(corner, src, text, dates, limit):
    out = []
    for block in ITEM.findall(text):
        t, url = tag(block, "title"), tag(block, "link")
        dm = RSS_DATE.search(block)
        day = rss_day(dm.group(1)) if dm else None
        if day and day not in dates:
            continue
        if not t or not url.startswith("http"):
            continue
        if corner in FILTER and not FILTER[corner].search(t):
            continue
        um = re.search(r"(20\d{6})", url)
        if um and src in ART and "{d}" in ART[src] and um.group(1) not in dates:
            continue
        out.append(f"[{corner}] {src} | {t[:70]} | {url.replace('http://', 'https://')}")
        if len(out) >= limit:
            break
    return out


def scan(corner, src, page, dates, limit):
    try:
        text = get(page)
    except Exception as e:
        return [f"[{corner}] {src} | FAIL {e} | {page}"]
    if not text.strip():
        return [f"[{corner}] {src} | FAIL 빈 응답(막힘?) | {page}"]
    if "<item" in text[:20000] and "<rss" in text[:2000]:
        return scan_rss(corner, src, text, dates, limit) or [
            f"[{corner}] {src} | (최근 기사 0개) | {page}"]
    pat = ART[src]
    rx = re.compile("^" + pat.replace("({d})", "(\\d{8})") + "$")
    out, seen = [], set()
    for attrs, inner in A_RE.findall(text):
        m = HREF.search(attrs)
        if not m:
            continue
        url = urljoin(page, html.unescape(m.group(1))).split("#")[0]
        url = re.sub(r"\?(section|site|ref|from|utm_[a-z]+)=.*$", "", url)
        url = url.replace("http://", "https://")
        mm = rx.match(url)
        if not mm:
            # 주소 끝에 붙은 군더더기(?section=…, &…) 를 떼고 다시
            url2 = re.split(r"[?&](?!no=|idxno=|news_id=|cid=)", url)[0]
            mm = rx.match(url2)
            if not mm:
                continue
            url = url2
        if mm.groups() and mm.group(1) not in dates:
            continue
        t = clean(inner)
        if len(t) < 10:
            tm = TITLE_ATTR.search(attrs)
            t = clean(tm.group(1)) if tm else t
        if len(t) < 10 or url in seen:
            continue
        if corner in FILTER and not FILTER[corner].search(t):
            continue
        seen.add(url)
        out.append(f"[{corner}] {src} | {t[:70]} | {url}")
        if len(out) >= limit:
            break
    if not out:
        out.append(f"[{corner}] {src} | (기사 0개 — 화면 모양이 바뀌었거나 막힘) | {page}")
    return out


RECENT_DAYS = 3


def recent_urls(today):
    """최근 며칠 신문에 실린 기사 주소(오늘 신문 제외)."""
    ed_dir = Path(__file__).resolve().parent.parent / "editions"
    out = set()
    for k in range(1, RECENT_DAYS + 1):
        p = ed_dir / f"{(today - timedelta(days=k)).isoformat()}.json"
        try:
            ed = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        its = [ed.get("lead"), ed.get("good")] + [i for s in ed.get("sections") or [] for i in s.get("items") or []]
        out |= {i.get("url") for i in its if isinstance(i, dict) and i.get("url")}
    return out


def main():
    args = sys.argv[1:]
    days, limit, corners = 2, 20, []
    i = 0
    while i < len(args):
        if args[i] == "--days":
            days = int(args[i + 1]); i += 2
        elif args[i] == "--max":
            limit = int(args[i + 1]); i += 2
        else:
            corners.append(args[i]); i += 1
    corners = corners or list(PAGES)
    bad = [c for c in corners if c not in PAGES]
    if bad:
        print(f"모르는 코너: {bad}. 고를 수 있는 것: {list(PAGES)}")
        sys.exit(2)
    today = datetime.now(KST).date()
    dates = {(today - timedelta(days=k)).strftime("%Y%m%d") for k in range(days + 1)}
    jobs = [(c, s, u) for c in corners for s, u in PAGES[c]]
    seen, used, skipped = set(), recent_urls(today), 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for lines in ex.map(lambda j: scan(*j, dates, limit), jobs):
            for ln in lines:
                url = ln.rsplit(" | ", 1)[-1]
                key = (ln.split("]")[0], url)
                if key in seen:
                    continue
                seen.add(key)
                if url in used:
                    skipped += 1
                    continue
                print(ln)
    if skipped:
        print(f"(최근 {RECENT_DAYS}일 신문에 이미 실린 기사 {skipped}개는 뺐어요)")


if __name__ == "__main__":
    main()
