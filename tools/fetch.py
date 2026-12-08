#!/usr/bin/env python3
"""기사 원문 읽기 도구 (오분뉴스 매일 발행용).

기사 주소를 주면 제목·기사 날짜·본문 앞부분만 깔끔하게 보여 준다.
메뉴·옆 기사 목록·저작권 문구는 걷어 내므로, 원문 확인에 드는 글자 수가 줄어든다.

사용법:
  python3 tools/fetch.py 주소1 주소2 ...        # 여러 개를 한꺼번에(동시에) 받는다
  python3 tools/fetch.py -n 2500 주소           # 본문을 더 길게(기본 1200자)
  python3 tools/fetch.py --grep 서울 주소       # 본문 중 '서울'이 든 문장만

출력(주소마다):
  ## 주소
  TITLE 제목
  DATE  2026-12-08 17:06 (기사 날짜, 한국 시간)   ← 못 찾으면 '?' — 그때는 본문에서 직접 확인
  SRC   언론사 이름(사이트가 밝힌 것)
  BODY  본문 앞부분
  실패하면 'FAIL 이유' 한 줄. 그 기사는 다른 언론사 기사로 바꾼다.

접속 차단(보안 확인 페이지)을 우회하지 않는다. 막히면 FAIL로 보고만 한다.
"""
import html
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

KST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0"

# 본문을 담는 요소의 id/class/itemprop 이름(언론사들이 흔히 쓰는 것)
BODY_PAT = re.compile(
    r"(^|[\s_-])(articlebody|article_body|article-body|articletxt|article_txt|article_view|"
    r"article-view-content-div|news_body|news_body_area|newsct_article|dic_area|story-news|"
    r"article_content|article-content|articlecontent|view_text|viewcontent|news_view|"
    r"text_area|news-article|article_cont|cont_newstext|art_txt|par|news_cnt_detail_wrap)($|[\s_-])",
    re.I,
)
SKIP_TAGS = {"script", "style", "noscript", "iframe", "svg", "button", "form", "select",
             "nav", "header", "footer", "aside", "figcaption"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr"}
BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "section", "article"}
JUNK = re.compile(r"(무단\s*전재|재배포\s*금지|저작권자|Copyright|ⓒ|©|기자\s*=\s*$|구독|좋아요|"
                  r"댓글|공유하기|글자\s*크기|기사\s*제보|카카오톡\s*@|앱\s*다운)", re.I)


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.title = ""
        self._in_title = False
        self.skip = 0
        self.body_depth = 0          # >0 이면 본문 요소 안
        self.stack = []              # (tag, is_body_root)
        self.body_parts, self.p_parts, self._p = [], [], None
        self.ld = []
        self._ld = None
        self.naver_date = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if k and a.get("content") and k not in self.meta:
                self.meta[k] = a["content"]
            return
        if tag == "title":
            self._in_title = True
        if tag == "script" and "ld+json" in (a.get("type") or ""):
            self._ld = []
        if a.get("data-date-time") and not self.naver_date:
            self.naver_date = a["data-date-time"]
        if tag in VOID:
            if tag == "br":
                self._text("\n")
            return
        is_root = False
        if self.body_depth == 0:
            names = " ".join(filter(None, [a.get("id"), a.get("class"), a.get("itemprop")]))
            if names and BODY_PAT.search(names):
                is_root = True
        self.stack.append((tag, is_root))
        if is_root or self.body_depth:
            self.body_depth += 1
        if tag in SKIP_TAGS:
            self.skip += 1
        if tag == "p" and not self.skip:
            self._p = []
        if tag in BLOCK:
            self._text("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "script" and self._ld is not None:
            self.ld.append("".join(self._ld))
            self._ld = None
        if tag in VOID:
            return
        # 짝이 안 맞는 태그는 가장 가까운 같은 태그까지 닫는다
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for t, _root in self.stack[i:]:
                    if self.body_depth:
                        self.body_depth -= 1
                    if t in SKIP_TAGS and self.skip:
                        self.skip -= 1
                del self.stack[i:]
                break
        if tag == "p" and self._p is not None:
            s = clean("".join(self._p))
            if len(s) >= 25:
                self.p_parts.append(s)
            self._p = None
        if tag in BLOCK:
            self._text("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._ld is not None:
            self._ld.append(data)
            return
        self._text(data)

    def _text(self, s):
        if self.skip:
            return
        if self.body_depth:
            self.body_parts.append(s)
        if self._p is not None:
            self._p.append(s)


def clean(s):
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"[ \t\r\f\v]+", " ", s).strip()


def lines_of(text):
    out = []
    for ln in text.split("\n"):
        ln = clean(ln)
        if len(ln) < 2 or JUNK.search(ln) and len(ln) < 80:
            continue
        if out and out[-1] == ln:
            continue
        out.append(ln)
    return out


def norm_date(s):
    """여러 날짜 표기를 'YYYY-MM-DD HH:MM'(한국 시간)으로."""
    if not s:
        return None
    s = s.strip()
    m = re.search(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?\s*(Z|[+-]\d{2}:?\d{2})?)?", s)
    if not m:
        m2 = re.search(r"(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?", s)
        if not m2:
            return None
        y, mo, d, hh, mi = m2.groups()
        return f"{y}-{mo}-{d}" + (f" {hh}:{mi}" if hh and mi else "")
    y, mo, d, hh, mi, tz = m.groups()
    if hh is None:
        return f"{int(y):04d}-{int(mo):02d}-{int(d):02d}"
    dt = datetime(int(y), int(mo), int(d), int(hh), int(mi))
    if tz:
        if tz == "Z":
            off = timedelta(0)
        else:
            sign = 1 if tz[0] == "+" else -1
            tz = tz[1:].replace(":", "")
            off = sign * timedelta(hours=int(tz[:2]), minutes=int(tz[2:]))
        dt = dt.replace(tzinfo=timezone(off)).astimezone(KST)
    return dt.strftime("%Y-%m-%d %H:%M")


def ld_find(obj, keys):
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and isinstance(obj[k], (str, dict)):
                return obj[k]
        for v in obj.values():
            r = ld_find(v, keys)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = ld_find(v, keys)
            if r:
                return r
    return None


def decode(raw, ctype):
    cs = None
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I)
    if m:
        cs = m.group(1)
    else:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4000], re.I)
        if m:
            cs = m.group(1).decode("ascii", "ignore")
    cs = (cs or "utf-8").lower()
    if cs in ("euc-kr", "ks_c_5601-1987", "ksc5601"):
        cs = "cp949"
    try:
        return raw.decode(cs, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def get(url):
    p = subprocess.run(
        ["curl", "-sL", "--compressed", "--max-time", "20", "-A", UA,
         "-w", "\n%{http_code}\t%{content_type}", url],
        capture_output=True,
    )
    raw = p.stdout
    tail = raw.rsplit(b"\n", 1)
    if len(tail) != 2:
        return None, None, f"curl 오류 {p.returncode}"
    body, info = tail
    code, _, ctype = info.decode("ascii", "ignore").partition("\t")
    return decode(body, ctype), code, None


def read(url, n=1200, grep=None):
    text, code, e = get(url)
    if e:
        return f"## {url}\nFAIL {e}"
    if code != "200":
        return f"## {url}\nFAIL HTTP {code}"
    if re.search(r"(Just a moment|cf-chl|Attention Required|보안\s*확인|captcha)", text[:5000], re.I):
        return f"## {url}\nFAIL 접속 차단(보안 확인 페이지)"
    p = Parser()
    try:
        p.feed(text)
    except Exception:  # 깨진 HTML이어도 지금까지 읽은 만큼은 쓴다
        pass
    lds = []
    for s in p.ld:
        try:
            lds.append(json.loads(s.strip()))
        except Exception:
            pass
    m = p.meta
    title = clean(m.get("og:title") or ld_find(lds, ["headline"]) or p.title)
    raw_date = (m.get("article:published_time") or m.get("og:article:published_time")
                or ld_find(lds, ["datePublished"]) or m.get("datepublished")
                or m.get("pubdate") or m.get("publishdate") or m.get("date")
                or m.get("dable:published_time") or p.naver_date or "")
    date = norm_date(raw_date if isinstance(raw_date, str) else "")
    pub = ld_find(lds, ["publisher"])
    src = clean(m.get("og:site_name") or (pub.get("name") if isinstance(pub, dict) else "") or "")

    body = lines_of("".join(p.body_parts))
    if sum(len(x) for x in body) < 150:      # 본문 요소를 못 찾았으면 <p> 문단으로
        body = [x for x in p.p_parts if not JUNK.search(x)]
    if sum(len(x) for x in body) < 150:      # 그래도 없으면 요약문
        body = [clean(m.get("og:description") or m.get("description") or "")]
    if grep:
        sents = re.split(r"(?<=[.!?])\s+|\n", " \n".join(body))
        body = [s for s in sents if grep in s][:20]
    out = " ".join(body)
    if len(out) > n:
        out = out[:n] + " …"
    if not date:
        md = re.search(r"(?:입력|등록|발행|기사입력|승인)\s*[:：]?\s*(\d{4}[-./]\d{1,2}[-./]\d{1,2}[^<\n]{0,8})", text)
        date = norm_date(md.group(1)) if md else None
    return "\n".join([f"## {url}", f"TITLE {title}", f"DATE  {date or '?'}",
                      f"SRC   {src or '?'}", f"BODY  {out}"])


def main():
    args = sys.argv[1:]
    n, grep, urls = 1200, None, []
    i = 0
    while i < len(args):
        if args[i] == "-n":
            n = int(args[i + 1]); i += 2
        elif args[i] == "--grep":
            grep = args[i + 1]; i += 2
        else:
            urls.append(args[i]); i += 1
    if not urls:
        print(__doc__)
        sys.exit(2)
    with ThreadPoolExecutor(max_workers=6) as ex:
        for r in ex.map(lambda u: read(u, n, grep), urls):
            print(r)
            print()


if __name__ == "__main__":
    main()
