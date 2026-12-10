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
# 2026-12-10 신문부터: 최근 신문과 같은 기사·같은 소식 반복 금지, 기독교 코너 언론사 고르게.
REPEAT_FROM = date(2026, 12, 10)
# 2026-12-11 신문부터: 인스타 릴스용 5가지(reel). 없으면 경고(영상은 기본 순서로 만들어짐), 형식이 틀리면 오류.
REEL_FROM = date(2026, 12, 11)
REEL_N, HOOK_MAX = 5, 20
REEL_PICK = re.compile(r"^(lead|good|(world|korea|money|hot)\.[0-3])$")
# 2026-12-11 신문부터(선택): '💼 나한테는?' 한 줄(me). 직장인 생활에 닿는 영향이 기사에 있을 때만, 신문 전체 최대 5개.
ME_MAX, ME_LEN = 5, 40
ME_SECS = ("world", "korea", "money", "hot")  # 1면은 '왜 중요해?'가 같은 역할, 기독교는 독자가 목회자라 뺌
REPEAT_DAYS = 3        # 며칠 전 신문까지 비교할지
SIMILAR = 0.33         # 제목(+요약) 글자쌍 겹침 비율. 이 이상이면 '같은 소식'으로 본다
MAX_FOLLOW = 2         # 새 진전이 있는 후속 기사("follow": true)는 하루 최대 2개
SEC_SAME_SRC = 2       # 코너(4개) 안에서 같은 언론사는 최대 2개 (2026-12-10부터 모든 코너, 2026-12-09 사용자 결정)
SAME_SRC_MAX = 6       # 신문 전체(1면+코너 20+좋은 소식=22개)에서 같은 언론사는 최대 6개 (2026-12-10부터, 12/9 연합뉴스 12개 쏠림)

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


def check_reel(f, ed, secs):
    """인스타 릴스 5가지: [{"pick": "lead" | "good" | "코너id.번호(0~3)", "hook": "20자 이내"}] (2026-12-11부터)."""
    reel = ed.get("reel")
    if reel is None:
        warn(f, "인스타 릴스 5가지(reel)가 없어요 — 영상은 1면·경제·국내·핫이슈·세계 첫 기사로 만들어져요")
        return
    if not isinstance(reel, list) or len(reel) != REEL_N:
        err(f, f"reel은 {REEL_N}개짜리 목록이어야 해요(지금 {len(reel) if isinstance(reel, list) else type(reel).__name__})")
        return
    items = {s.get("id"): (s.get("items") or []) for s in secs if isinstance(s, dict)}
    seen, per = set(), {}
    for k, r in enumerate(reel, 1):
        if not isinstance(r, dict):
            err(f, f"reel {k}번은 {{\"pick\": …, \"hook\": …}} 꼴이어야 해요")
            continue
        p = str(r.get("pick", "")).strip()
        if p.startswith("faith"):
            err(f, f"reel {k}번: 기독교 기사는 릴스에 넣지 않아요({p})")
            continue
        if not REEL_PICK.match(p):
            err(f, f"reel {k}번 pick이 이상해요: {p!r} (lead, good, 또는 world/korea/money/hot.0~3)")
            continue
        if p in seen:
            err(f, f"reel {k}번: 같은 기사를 두 번 골랐어요({p})")
        seen.add(p)
        if "." in p:
            sid, i = p.split(".")
            if int(i) >= len(items.get(sid, [])):
                err(f, f"reel {k}번: {p} 기사가 없어요")
            per[sid] = per.get(sid, 0) + 1
        elif not isinstance(ed.get(p), dict):
            err(f, f"reel {k}번: {p} 기사가 없어요")
        hook = str(r.get("hook", "") or "")
        if len(hook.strip()) > HOOK_MAX:
            err(f, f"reel {k}번 hook이 길어요({len(hook.strip())}자, {HOOK_MAX}자 이하): {hook}")
    for sid, n in per.items():
        # 💼 나한테는?(me)가 붙은 기사는 한 코너에 몰려도 릴스에 넣는다(2026-12-11부터)
        plain = [r for r in reel if isinstance(r, dict) and str(r.get("pick", "")).startswith(sid + ".")
                 and not (items.get(sid, [{}] * 4)[int(str(r["pick"]).split(".")[1])] or {}).get("me")]
        if n > 2 and plain:
            warn(f, f"reel에 {sid} 코너 기사가 {n}개예요(최대 2개 권장, 나한테는? 기사는 예외)")


def check_me(f, ed, secs):
    """'💼 나한테는?' 한 줄(me): 코너 기사(세계·국내·경제·핫이슈)에만, 40자 이내, 최대 5개. 붙인 기사는 릴스에도 넣는다."""
    have = []
    for k in ("lead", "good"):
        if isinstance(ed.get(k), dict) and ed[k].get("me"):
            err(f, f"{'1면' if k == 'lead' else '좋은 소식'}에는 me(나한테는?)를 붙이지 않아요" + (" — 1면은 '왜 중요해?'가 같은 역할" if k == "lead" else ""))
    for s in secs:
        if not isinstance(s, dict):
            continue
        sid = s.get("id")
        for i, it in enumerate(s.get("items") or []):
            if not isinstance(it, dict) or "me" not in it:
                continue
            me = it.get("me")
            where = f"{s.get('name', sid)} {i + 1}번"
            if not isinstance(me, str) or not me.strip():
                err(f, f"{where} me(나한테는?)가 비어 있어요. 붙일 말이 없으면 me를 빼 주세요")
                continue
            if sid not in ME_SECS:
                err(f, f"{where}: 기독교 코너에는 me(나한테는?)를 붙이지 않아요")
                continue
            if len(me.strip()) > ME_LEN:
                err(f, f"{where} me(나한테는?)가 길어요({len(me.strip())}자, {ME_LEN}자 이하): {me}")
            have.append(f"{sid}.{i}")
    if len(have) > ME_MAX:
        err(f, f"me(나한테는?)가 {len(have)}개예요. 신문 전체에서 {ME_MAX}개까지만(근거가 가장 분명한 것만 남겨 주세요)")
    reel = ed.get("reel")
    if isinstance(reel, list):
        picked = {str(r.get("pick", "")).strip() for r in reel if isinstance(r, dict)}
        miss = [p for p in have if p not in picked]
        if miss:
            warn(f, f"me(나한테는?)가 붙은 기사 {', '.join(miss)}가 reel에 없어요 — 나한테는? 기사는 릴스에 먼저 넣어 주세요")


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

    if ed.get("reel") is not None or ed_date >= REEL_FROM:
        check_reel(f, ed, secs)
    check_me(f, ed, secs)

    urls = [it.get("url") for it in [ed.get("lead"), ed.get("good")] if isinstance(it, dict)]
    urls += [it.get("url") for s in secs if isinstance(s, dict) for it in (s.get("items") or []) if isinstance(it, dict)]
    dup = {u for u in urls if u and urls.count(u) > 1}
    for u in dup:
        err(f, f"같은 기사가 두 번 실렸어요: {u}")


def _grams(text):
    s = re.sub(r"[^가-힣A-Za-z0-9]", "", text)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _sim(a, b):
    """두 기사(제목, 제목+요약)가 얼마나 겹치는지 0~1. 큰 쪽을 쓴다."""
    def r(x, y):
        X, Y = _grams(x), _grams(y)
        return len(X & Y) / max(1, min(len(X), len(Y)))
    return max(r(a.get("t", ""), b.get("t", "")),
               r(a.get("t", "") + a.get("s", ""), b.get("t", "") + b.get("s", "")))


def _items(ed):
    out = []
    if isinstance(ed.get("lead"), dict):
        out.append(("1면", ed["lead"]))
    for s in ed.get("sections") or []:
        if isinstance(s, dict):
            for i, it in enumerate(s.get("items") or [], 1):
                if isinstance(it, dict):
                    out.append((f"{s.get('name', s.get('id'))} {i}번", it))
    if isinstance(ed.get("good"), dict):
        out.append(("좋은 소식", ed["good"]))
    return out


def check_repeats(eds):
    """최근 신문과 겹치는 기사 검사. eds: {date: edition dict}"""
    for d, ed in sorted(eds.items()):
        if d < REPEAT_FROM or ed.get("sample"):
            continue
        f = f"{d.isoformat()}.json"
        prev = [(pd, pe) for pd, pe in eds.items() if 1 <= (d - pd).days <= REPEAT_DAYS]
        follows = 0
        for where, it in _items(ed):
            if it.get("follow"):
                follows += 1
            for pd, pe in prev:
                hit = None
                for pw, pit in _items(pe):
                    if it.get("url") and it.get("url") == pit.get("url"):
                        err(f, f"{where} '{it.get('t')}'는 {pd.isoformat()} 신문에 실린 기사({pw})와 주소가 같아요. 다른 기사로 바꿔 주세요")
                        hit = "url"
                        break
                    if not it.get("follow") and _sim(it, pit) >= SIMILAR:
                        hit = (pw, pit)
                        break
                if hit == "url":
                    break
                if hit:
                    err(f, f"{where} '{it.get('t')}'는 {pd.isoformat()} 신문 {hit[0]} '{hit[1].get('t')}'와 같은 소식 같아요. "
                           f"새 진전이 있으면 제목에 무엇이 새로운지 쓰고 \"follow\": true 를 붙이고, 아니면 다른 기사로 바꿔 주세요")
                    break
        if follows > MAX_FOLLOW:
            err(f, f"후속 기사(follow)가 {follows}개예요. 하루 {MAX_FOLLOW}개까지만 실어 주세요")
        def norm(src):  # '국민일보 미션' = '국민일보', 'CBS 노컷뉴스' = '노컷뉴스'처럼 같은 언론사로 센다
            k = re.sub(r"\s+", "", str(src))
            k = re.sub(r"(미션|종교|뉴스\s*KNC)$", "", k)
            return k.replace("CBS", "") or k
        allsrc = {}
        for where, it in _items(ed):
            allsrc.setdefault(norm(it.get("src", "")), []).append(where)
        for k, ws in sorted(allsrc.items(), key=lambda x: -len(x[1])):
            if k and len(ws) > SAME_SRC_MAX:
                err(f, f"{k} 기사가 {len(ws)}개예요(신문 전체에서 같은 언론사는 {SAME_SRC_MAX}개까지). "
                       f"같은 사건을 다룬 다른 언론사 기사로 몇 개 바꿔 주세요: {', '.join(ws)}")
        for s in ed.get("sections") or []:
            if not isinstance(s, dict):
                continue
            name = s.get("name", s.get("id"))
            srcs = [norm(it.get("src", "")) for it in s.get("items") or [] if isinstance(it, dict)]
            for src in sorted(set(srcs)):
                if src and srcs.count(src) > SEC_SAME_SRC:
                    tip = " 방송사(CBS·GOODTV·CTS·극동방송)나 다른 교단지 기사도 섞어 주세요." if s.get("id") == "faith" else ""
                    err(f, f"{name} 코너에 {src} 기사가 {srcs.count(src)}개예요. 한 코너에서 같은 언론사는 {SEC_SAME_SRC}개까지예요.{tip}")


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
    eds = {}
    for p in sorted(ED.glob("*.json")):
        if p.name == "index.json":
            continue
        if not DATE_RE.match(p.stem):
            err(p.name, "파일 이름은 YYYY-MM-DD.json 이어야 해요")
            continue
        check_edition(p)
        try:
            eds[to_date(p.stem)] = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001  (읽기 오류는 check_edition이 이미 알림)
            pass
    check_repeats(eds)
    check_index()
    for line in warnings + errors:
        print(line)
    print(f"검사 끝: 오류 {len(errors)}개, 경고 {len(warnings)}개")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
