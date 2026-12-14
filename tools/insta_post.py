#!/usr/bin/env python3
"""오분뉴스 인스타그램 카드뉴스(캐러셀) 자동 게시.
사용: python3 tools/insta_post.py 2026-12-10            # 실제 게시
      python3 tools/insta_post.py 2026-12-10 --dry-run  # 게시 없이 글·이미지 주소만 확인
      python3 tools/insta_post.py 2026-12-10 --reel 영상.mp4 [--dry-run]   # 릴스 게시(2026-12-09 추가)
- 릴스 영상은 REEL_URL(워크플로가 먼저 올린 릴리스 첨부의 공개 주소)을 video_url로 넘겨 인스타가 가져가게 한다.
  안 되면 예비로 파일을 메타 서버에 직접 올린다(resumable upload: rupload.facebook.com).
  (2026-12-10: 직접 올리기는 0바이트 전송·ProcessingFailedError로 계속 거부되고 video_url은 성공해서 순서를 바꿈)
  기록은 sns/날짜/reel_posted.txt(같은 날 두 번 안 올림).
필요한 비밀값(GitHub Secrets, 사용자가 직접 넣음): IG_USER_ID, IG_ACCESS_TOKEN
- 메타 '통합 로그인(Unified login)' + 시스템 사용자 토큰(만료 없음)이면 graph.facebook.com,
  예전 'Instagram 로그인' 토큰이면 graph.instagram.com 을 쓴다. 어느 쪽인지 시작할 때 자동으로 알아낸다(IG_API_BASE로 고정 가능).
- 이미지는 사이트에 올라간 JPEG 주소(https://5minnews.github.io/sns/날짜/card_01.jpg …)로 넘긴다(API 규칙: 공개 주소의 JPEG).
- 토큰은 화면·로그에 절대 찍지 않는다. 요청 본문/헤더로만 보낸다.
- 2026-12-14: 12/13·12/14 아침 media_publish가 403 'Application request limit reached'(메타 앱 요청 한도)를 돌려줬지만
  실제로는 게시돼 있었다. 그래서 ① 한도 오류는 1분 쉬고 다시(게시 요청만 예외: 먼저 실제로 올라갔는지 확인)
  ② 게시 전에 같은 날짜 글이 이미 인스타에 있으면 기록만 남기고 건너뜀(중복 게시 방지) ③ 상태 확인 간격을 늘려 호출 수를 줄임.
  카드·릴스 워크플로는 같은 concurrency 묶음(instagram)으로 하나씩 돈다.
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import date
from pathlib import Path

SITE = "https://5minnews.github.io/"
VER = (os.environ.get("IG_API_VERSION", "").strip("/") + "/") if os.environ.get("IG_API_VERSION") else ""
HOSTS = [os.environ["IG_API_BASE"].rstrip("/") + "/"] if os.environ.get("IG_API_BASE") else \
        ["https://graph.facebook.com/", "https://graph.instagram.com/"]
API = HOSTS[0] + VER
ROOT = Path(__file__).resolve().parent.parent
WD = "월화수목금토일"
TAGS = "#오분뉴스 #아침뉴스 #뉴스요약 #오늘의뉴스 #5분뉴스"
RATE_WORDS = ("request limit", "too many calls", "rate limit", "limit reached")


def caption(ed):
    d = date.fromisoformat(ed["date"])
    lines = [f"☕ {d.month}월 {d.day}일 {WD[d.weekday()]}요일 오분뉴스", "",
             f"📰 오늘의 1면 — {ed['lead']['t']}", ""]
    icon = {"world": "🌍", "korea": "🇰🇷", "faith": "✝️", "money": "💰", "hot": "🔥"}
    for s in ed["sections"]:
        lines.append(f"{icon.get(s['id'], '•')} {s['name']} — {s['items'][0]['t']}")
    if ed.get("good"):
        lines += ["", f"🌱 좋은 소식 — {ed['good']['t']}"]
    lines += ["", "옆으로 넘기면 오늘 신문 전체를 5분 만에 읽을 수 있어요.",
              "원문 기사 링크와 매일 아침 7시 알림은 프로필 링크(5minnews.github.io)에서!", "", TAGS]
    text = "\n".join(lines)
    return text[:2100]  # 인스타 글자 한도(2,200자) 안


def reel_picks(ed):
    """릴스에 나온 기사 5개의 제목(motion.py 와 같은 규칙: reel 필드, 없으면 1면·경제·국내·핫이슈·세계 첫 기사)."""
    sec = {s.get("id", s["name"]): s for s in ed["sections"]}
    want = [r.get("pick", "") for r in (ed.get("reel") or []) if isinstance(r, dict)]
    out = []
    for p in want + ["lead", "money.0", "korea.0", "hot.0", "world.0"]:
        if len(out) >= 5:
            break
        try:
            if p in ("lead", "good"):
                t = ed[p]["t"]
            else:
                sid, i = p.split(".")
                if sid == "faith":
                    continue
                t = sec[sid]["items"][int(i)]["t"]
        except (KeyError, IndexError, ValueError, TypeError):
            continue
        if t not in out:
            out.append(t)
    return out


def reel_caption(ed):
    # 2026-12-11부터: 목소리 없는 '출근 전 1분, 오늘 쓸모 있는 5가지' 영상에 맞춘 글
    d = date.fromisoformat(ed["date"])
    nums = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣"]
    titles = reel_picks(ed)
    lines = [f"☕ {d.month}월 {d.day}일 {WD[d.weekday()]}요일, 출근 전 1분, 오늘 쓸모 있는 {len(titles)}가지", ""]
    lines += [f"{nums[k]} {t}" for k, t in enumerate(titles)]
    lines += ["", "나머지 기사·원문 링크·매일 아침 7시 알림은 프로필 링크(5minnews.github.io)에서!",
              "", TAGS + " #출근길뉴스"]
    return "\n".join(lines)[:2100]


def post_reel(day, ed, video, dry):
    cap = reel_caption(ed)
    size = Path(video).stat().st_size
    if dry:
        print(f"[시험] 릴스 글:\n{cap}\n\n[시험] 영상: {video} ({size / 1e6:.1f}MB)")
        uid, token = os.environ.get("IG_USER_ID", "").strip(), os.environ.get("IG_ACCESS_TOKEN", "").strip()
        if uid and token:
            pick_api(uid, token)
        else:
            print("[시험] Secrets가 없어 토큰 확인은 건너뜀")
        return
    rec = ROOT / "sns" / day / "reel_posted.txt"
    if rec.exists():
        print(f"{day} 릴스는 이미 올렸어요(reel_posted.txt). 건너뜀.")
        return
    if not 1e5 < size < 300e6:
        sys.exit(f"영상 크기가 이상해요({size} 바이트)")
    uid, token = os.environ.get("IG_USER_ID", "").strip(), os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not uid or not token:
        sys.exit("GitHub Secrets에 IG_USER_ID, IG_ACCESS_TOKEN을 넣어 주세요")
    pick_api(uid, token)
    head = cap.split("\n", 1)[0].strip()
    if already_posted(uid, token, head, rec, "릴스는"):
        return
    # 1) 릴스 상자 만들기 → 2) 영상 넘기기 → 3) 인스타 처리 끝날 때까지 기다리기. 방법마다 1~3을 하고, 실패하면 다음 방법.
    #    ① 공개 주소(video_url): 2026-12-10 실제 게시에서 성공한 방법이라 먼저.
    #    ② 파일 직접 올리기(rupload): 예비. 2026-12-10에는 0바이트 전송으로 계속 거부됨.
    #    AI 정보 레이블(is_ai_generated): 2026-12-11부터 목소리는 없지만 배경음악이 AI(구글 Lyria, SynthID 워터마크)로
    #    만든 곡이라 그대로 켠다(메타가 워터마크로 스스로 감지해 붙일 수도 있어, 먼저 밝히는 편이 안전 — 2026-12-10 판단).
    #    혹시 이 값을 안 받아 주면 레이블 없이 다시 만들고 경고를 남긴다.
    url = os.environ.get("REEL_URL", "").strip()
    tries = ([("공개 주소로 넘기기(video_url)", "video_url")] if url else []) + [("파일 직접 올리기", "bytes")]
    cid = None
    for label, how in tries:
        cid, uri, err = reel_container(uid, token, cap, url if how == "video_url" else None)
        if not err and how == "bytes":
            err = reel_upload(uri, token, video, size)
        if not err:
            print(f"{label}: 영상 넘김, 인스타가 처리하는 중…")
            err = reel_wait(cid, token)
        if not err:
            print(f"{label}: 성공")
            break
        print(f"::warning::{label} 실패 — {err}")
        if cid:
            print(f"  상자 상태: {reel_status(cid, token)}")
        cid = None
        time.sleep(10)
    if not cid:
        sys.exit("릴스 영상을 어떤 방법으로도 넘기지 못했어요(위 경고 참고)")
    mid = publish(uid, token, cid, head)
    print(f"릴스 게시 완료: {record(rec, mid, token)}")


def reel_container(uid, token, cap, video_url=None):
    """릴스 상자를 만든다. 반환: (상자 id, 올릴 주소 uri — video_url 방식이면 None, 오류 글 — 성공하면 None)."""
    # share_to_feed=false: 릴스는 릴스 탭에만, 기본 그리드에는 카드뉴스만(2026-12-10 사용자 결정)
    base = {"media_type": "REELS", "caption": cap, "thumb_offset": "1000", "share_to_feed": "false"}
    if video_url:
        base["video_url"] = video_url
    else:
        base["upload_type"] = "resumable"
    r = call("POST", f"{uid}/media", dict(base, is_ai_generated="true"), token, soft=True)
    if "_error" in r:
        print(f"::warning::AI 레이블을 붙이지 못했어요({r['_error'][:150]}) — 레이블 없이 올립니다. 앱에서 직접 'AI 정보'를 켜 주세요")
        r = call("POST", f"{uid}/media", base, token, soft=True)
        if "_error" in r:
            return None, None, f"상자 만들기 실패: {r['_error'][:300]}"
    if not video_url and not r.get("uri"):
        return r.get("id"), None, "릴스 올릴 주소(uri)를 받지 못했어요"
    return r["id"], r.get("uri"), None


def reel_upload(uri, token, video, size):
    """rupload로 영상 파일을 넘긴다(토큰은 헤더로만). 성공하면 None, 실패하면 오류 글."""
    req = urllib.request.Request(uri, data=Path(video).read_bytes(), method="POST", headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
        "Content-Type": "application/octet-stream"})
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            up = json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return f"{e.code}: {e.read().decode('utf-8', 'replace')[:300]}"
    except (urllib.error.URLError, TimeoutError) as e:
        return f"연결 오류: {e}"
    if not up.get("success", True):
        return str(up)[:300]
    return None


def reel_wait(cid, token):
    """인스타가 영상 처리를 끝낼 때까지(최대 10분) 기다린다. 끝나면 None, 실패하면 오류 글."""
    for _ in range(40):
        st = call("GET", cid, {"fields": "status_code,status"}, token, soft=True)
        if st.get("status_code") == "FINISHED":
            return None
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            return f"처리 실패: {st.get('status_code')} {st.get('status', '')}"
        time.sleep(15)
    return "처리가 10분 안에 끝나지 않았어요"


def reel_status(cid, token):
    """실패 원인을 알기 위한 상자 상태(진단용 기록)."""
    r = call("GET", cid, {"fields": "status_code,status,video_status"}, token, soft=True)
    return str(r)[:400]


def pick_api(uid, token):
    """토큰이 통하는 주소를 고른다(계정 조회가 되는 쪽)."""
    global API
    for h in HOSTS:
        req = urllib.request.Request(h + VER + uid + "?fields=id,username", headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                name = json.loads(r.read()).get("username", "")
            API = h + VER
            print(f"인스타 계정 확인: @{name} ({h})")
            return
        except urllib.error.HTTPError:
            continue
    sys.exit("토큰이나 IG_USER_ID가 맞지 않아요(계정 조회 실패). GitHub Secrets 값을 확인해 주세요")


def is_rate(msg):
    return any(w in (msg or "").lower() for w in RATE_WORDS)


def call(method, path, params, token, soft=False, retry=True):
    """API 호출. 요청 한도 오류면 1분 쉬고 다시(최대 9번). retry=False면 한 번만(게시 요청용)."""
    data = urllib.parse.urlencode(params).encode() if method == "POST" else None
    url = API + path + ("" if method == "POST" else "?" + urllib.parse.urlencode(params))
    for n in range(10):
        req = urllib.request.Request(url, data=data, method=method, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            try:
                msg = json.loads(body).get("error", {}).get("message", body)
            except ValueError:
                msg = body
            # 메타가 알려 주는 사용량(토큰 없음, 진단용)
            usage = {k: e.headers.get(k) for k in ("X-App-Usage", "X-Business-Use-Case-Usage") if e.headers.get(k)}
            if usage:
                print(f"  API 사용량: {usage}")
            if retry and is_rate(msg) and n < 9:
                print(f"::warning::인스타 API 요청 한도({msg[:80]}) — 1분 쉬고 다시 ({n + 1}/9)")
                time.sleep(60)
                continue
            if soft:
                return {"_error": msg}
            sys.exit(f"인스타 API 오류({e.code}) {path}: {msg[:300]}")


def find_posted(uid, token, head):
    """최근 게시물 중 글 첫 줄이 head와 같은 것의 id(없으면 None). 날짜가 첫 줄에 있어 날마다 다르다."""
    r = call("GET", f"{uid}/media", {"fields": "id,caption", "limit": "15"}, token, soft=True)
    for m in r.get("data", []):
        if (m.get("caption") or "").split("\n", 1)[0].strip() == head:
            return m["id"]
    return None


def record(path, mid, token):
    """게시 기록 파일(같은 날 두 번 안 올리게). 반환: 게시물 주소(못 받으면 id)."""
    link = call("GET", mid, {"fields": "permalink"}, token, soft=True).get("permalink", "")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{mid}\n{link}\n", encoding="utf-8")
    return link or mid


def already_posted(uid, token, head, path, what):
    """같은 날짜 글이 이미 인스타에 있으면 기록만 남기고 True."""
    mid = find_posted(uid, token, head)
    if not mid:
        return False
    print(f"오늘 {what} 이미 인스타에 있어요 — 게시하지 않고 기록만 남김: {record(path, mid, token)}")
    return True


def publish(uid, token, cid, head):
    """상자를 게시한다. 오류 응답이어도 실제로 올라갔을 수 있어(2026-12-13·14), 먼저 확인한 뒤에만 다시 시도한다."""
    for n in range(10):
        r = call("POST", f"{uid}/media_publish", {"creation_id": cid}, token, soft=True, retry=False)
        if r.get("id"):
            return r["id"]
        err = r.get("_error", "")
        print(f"::warning::게시 요청 오류: {err[:200]}")
        time.sleep(20)
        mid = find_posted(uid, token, head)
        if mid:
            print("오류 응답이었지만 실제로는 게시됐어요")
            return mid
        if not is_rate(err) or n == 9:
            sys.exit(f"게시 실패: {err[:300]}")
        print(f"  요청 한도라 1분 쉬고 다시 ({n + 1}/9)")
        time.sleep(40)


def wait_ready(cid, token, what):
    # 2026-12-14: 4초마다 → 처음 3초 뒤, 그다음 8초마다(요청 한도 때문에 호출 수를 줄임)
    time.sleep(3)
    for _ in range(15):
        st = call("GET", cid, {"fields": "status_code"}, token).get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            sys.exit(f"{what} 준비 실패: {st}")
        time.sleep(8)
    sys.exit(f"{what} 준비가 2분 안에 끝나지 않았어요")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    day, dry = sys.argv[1], "--dry-run" in sys.argv
    ed = json.loads((ROOT / "editions" / f"{day}.json").read_text(encoding="utf-8"))
    if "--reel" in sys.argv:
        return post_reel(day, ed, sys.argv[sys.argv.index("--reel") + 1], dry)
    imgs = sorted((ROOT / "sns" / day).glob("card_*.jpg"))
    if not 2 <= len(imgs) <= 10:
        sys.exit(f"카드 이미지가 {len(imgs)}장이에요(2~10장이어야 함): sns/{day}/")
    urls = [f"{SITE}sns/{day}/{p.name}" for p in imgs]
    cap = caption(ed)
    if dry:
        print("[시험] 게시 글:\n" + cap + "\n\n[시험] 이미지:\n" + "\n".join(urls))
        uid, token = os.environ.get("IG_USER_ID", "").strip(), os.environ.get("IG_ACCESS_TOKEN", "").strip()
        if uid and token:
            pick_api(uid, token)  # 게시 없이 계정 조회만 해서 토큰이 통하는지 확인
        else:
            print("[시험] Secrets가 없어 토큰 확인은 건너뜀")
        return
    if (ROOT / "sns" / day / "posted.txt").exists():
        print(f"{day} 카드뉴스는 이미 올렸어요(posted.txt). 건너뜀.")
        return
    uid, token = os.environ.get("IG_USER_ID", "").strip(), os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not uid or not token:
        sys.exit("GitHub Secrets에 IG_USER_ID, IG_ACCESS_TOKEN을 넣어 주세요")
    pick_api(uid, token)
    head = cap.split("\n", 1)[0].strip()
    if already_posted(uid, token, head, ROOT / "sns" / day / "posted.txt", "카드뉴스는"):
        return
    # 사이트에 이미지가 실제로 열리는지 먼저 확인(Pages 배포가 늦을 수 있음)
    for u in urls:
        for _ in range(40):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=20) as r:
                    if r.status == 200 and "jpeg" in r.headers.get("Content-Type", ""):
                        break
            except urllib.error.URLError:
                pass
            time.sleep(15)
        else:
            sys.exit(f"사이트에서 이미지가 열리지 않아요(10분 기다림): {u}")
    children = []
    for i, u in enumerate(urls, 1):
        cid = call("POST", f"{uid}/media", {"image_url": u, "is_carousel_item": "true"}, token)["id"]
        wait_ready(cid, token, f"{i}번 카드")
        children.append(cid)
    car = call("POST", f"{uid}/media", {"media_type": "CAROUSEL", "children": ",".join(children), "caption": cap}, token)["id"]
    wait_ready(car, token, "카드뉴스 묶음")
    mid = publish(uid, token, car, head)
    print(f"게시 완료: {record(ROOT / 'sns' / day / 'posted.txt', mid, token)}")


if __name__ == "__main__":
    main()
