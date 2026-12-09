#!/usr/bin/env python3
"""오분뉴스 릴스 시안: 신문 JSON → 1분 안쪽(45~50초) 세로 영상(out/reel.mp4).
구성: 첫 장면(출근 전 1분) → 1면 → 경제 → 세계 → 국내 → 핫이슈 → 끝 장면.
- 화면: reel.html 을 크롬 헤드리스로 단계마다 찍는다(읽는 문장까지 보이는 자막 방식).
- 음성: GEMINI_API_KEY 가 있으면 구글 AI 스튜디오 음성(gemini_tts.py, 기본 목소리 Charon), 없으면 임시로 맥 'say' 유나.
- 말투: 화면 글은 구어체(~해요), 읽는 대본은 아나운서 말투(~입니다)로 announcer.py 가 바꾼다. 대본은 out/script.txt.
  장면마다 따로 읽힌다(선불 요금, 2026-12-10부터 — 장면 경계가 정확). 장면 안 문장 경계는 글자 수 비율로 짐작한 뒤 실제 쉼에 맞춰 자른다.
- 배경음악: bgm.py 로 직접 만든 곡을 작게 깐다.
- 영상: ffmpeg 와 Pillow 가 있으면 video.py(GitHub Actions·리눅스), 없으면 video.swift(이 Mac).
- 음악 변환: ffmpeg 가 있으면 ffmpeg, 없으면 맥 afconvert.
사용: python3 reel.py 신문.json            (결과: out/reel.mp4, 출력 폴더는 환경변수 REEL_OUT 로 바꿀 수 있음)
"""
import array, hashlib, json, os, re, shutil, subprocess, sys, wave
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ["REEL_OUT"]).resolve() if os.environ.get("REEL_OUT") else HERE / "out"


def find_exe(env, names):
    for c in [os.environ.get(env)] + [shutil.which(n) for n in names]:
        if c and Path(c).exists():
            return c
    return None


CHROME = find_exe("CHROME", ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]) or \
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FFMPEG = find_exe("FFMPEG", ["ffmpeg"])
SKY = {"sun": "☀️", "partly": "⛅", "cloud": "☁️", "rain": "🌧️", "snow": "❄️"}
WD = "월화수목금토일"
RATE = 24000
# 1면 다음 순서(2026-12-09): 경제(내 돈 얘기라 계속 보게) → 세계 → 국내 → 핫이슈(가볍게 마무리)
# (신문 코너 이름, 아이콘, 화면에 쓰는 이름, 읽는 말)
# (신문 코너 id, 아이콘, 화면에 쓰는 이름, 읽는 말)
ORDER = [("money", "💰", "경제", "경제"), ("world", "🌍", "세계", "세계"),
         ("korea", "🏠", "국내", "국내"), ("hot", "🔥", "요즘 핫이슈", "핫이슈")]
INTRO_HIT = 2.2   # 오프닝 '쾅' 시각(초). 목소리는 그 직후 시작
OPEN_GAIN = 1.0   # (직접 만든 곡일 때) 오프닝·마무리 크기 상한
OPEN_DB = -2      # 오프닝의 가장 큰 1초가 말소리보다 이만큼(dB) — 릴스 넘기다 깜짝 놀라지 않게(12/9 사용자 요청)
DUCK_DB = -16     # 목소리 밑 배경음악(말소리 대비 dB): 1면까지
DUCK_DB2 = -20    # 1면이 끝난 뒤: 멘트에 더 집중되게(12/9 사용자 요청)


def sents(s, k=None):
    parts = [p for p in re.split(r"(?<=[.!?])\s+", s.strip()) if p]
    return parts[:k] if k else parts


def clean(s):  # 읽기용: 괄호 풀이는 빼고 기호 정리
    s = re.sub(r"\([^)]*\)", "", s)
    for a, b in (("…", ", "), ("·", ", "), ("‘", ""), ("’", ""), ("“", ""), ("”", ""), ("/", " ")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def news(kick, note, it, why=None, prefix=""):
    t = it["t"]
    parts = [{"role": "t", "text": t, "say": f"{prefix}{t}."}]
    ss = sents(it["s"])
    keep = ss[:1] if ss and len(ss[0]) >= 25 else ss[:2]  # 1분 안에: 첫 문장만, 너무 짧으면(25자 미만) 두 문장
    for s in keep:
        parts.append({"role": "s", "text": s, "say": s})
    if why:
        parts.append({"role": "why", "text": why, "say": why, "pre": "왜 중요할까요? "})
    return {"kind": "news", "kick": kick, "note": note, "src": it.get("src", ""), "parts": parts}


def build(ed):
    d = date.fromisoformat(ed["date"])
    w = ed["weather"]
    sec = {s.get("id", s["name"]): s for s in ed["sections"]}
    L = ed["lead"]
    data = {"dateLong": f"{d.month}월 {d.day}일 {WD[d.weekday()]}요일",
            "dateShort": f"{d.month}.{d.day} ({WD[d.weekday()]})",
            "weather": f"{SKY.get(w['sky'], '')} 서울 {w['label']} {w['lo']}° / {w['hi']}°"}
    sc = [{"kind": "hook", "toc": [{"ic": "📰", "name": "오늘의 1면"}] + [{"ic": ic, "name": nm} for _, ic, nm, _ in ORDER],
           "parts": [{"say": f"출근 전 1분, {d.month}월 {d.day}일 뉴스입니다."}]}]
    sc.append(news("📰 오늘의 1면", "", {"t": L["t"], "s": " ".join(sents(L["s"], 1)), "src": L.get("src", "")},
                   why=sents(L.get("why", ""), 1)[0] if L.get("why") else None, prefix="오늘의 1면. "))
    for key, ic, nm, say in ORDER:  # 코너마다 편집자가 맨 위에 둔 기사 1개
        s_ = sec[key]
        sc.append(news(f"{ic} {nm}", s_.get("note", ""), s_["items"][0], prefix=f"{say}. "))
    sc.append({"kind": "out", "parts": [{"say": "나머지 기사는 프로필 링크에서 확인하실 수 있습니다. 내일 아침 7시에 뵙겠습니다."}]})
    data["scenes"] = sc
    return data


# ---------- 음성 ----------
def read_pcm(path):
    with wave.open(str(path)) as wf:
        assert wf.getsampwidth() == 2, "16비트 음성만"
        r, ch, raw = wf.getframerate(), wf.getnchannels(), wf.readframes(wf.getnframes())
    a = array.array("h", raw)
    if ch == 2:
        a = array.array("h", a[0::2])
    if r != RATE:  # 간단한 다시 맞추기(선형)
        out = array.array("h", [0] * int(len(a) * RATE / r))
        for i in range(len(out)):
            x = i * r / RATE
            j = int(x)
            out[i] = a[min(j, len(a) - 1)]
        a = out
    return a


def tts(text, path):
    """글을 구글 AI 스튜디오 음성으로 읽힌다(2026-12-10부터 장면마다 한 번씩, 하루 7번쯤 — 선불 요금이라 횟수 한도 걱정 적음).
    같은 글·목소리·말투면 저장해 둔 음성을 다시 쓴다(out/tts_cache/)."""
    sys.path.insert(0, str(HERE))
    import gemini_tts
    h = hashlib.sha1("|".join([gemini_tts.MODEL, gemini_tts.VOICE, gemini_tts.STYLE, text]).encode()).hexdigest()[:16]
    cache = OUT / "tts_cache" / f"{h}.wav"
    if cache.exists() or os.environ.get("GEMINI_API_KEY"):
        if cache.exists():
            print("목소리: 구글 AI 스튜디오(저장본 다시 사용)", cache.name)
        else:
            print("목소리: 구글 AI 스튜디오(새로 만듦)")
            cache.parent.mkdir(exist_ok=True)
            gemini_tts.speak(text, str(cache))
        shutil.copyfile(cache, path)
    else:
        if not shutil.which("say"):
            sys.exit("GEMINI_API_KEY 가 없어 목소리를 만들 수 없어요(GitHub Secrets 에 넣어 주세요)")
        print("목소리: 임시(맥 유나) — 키가 없고 저장본도 없어요")
        subprocess.run(["say", "-v", "Yuna", "-r", "230", "-o", str(path), f"--data-format=LEI16@{RATE}", text], check=True)
    return read_pcm(path)


def trim(a, th=300):  # 앞뒤 무음 자르기
    i, j = 0, len(a)
    while i < j and abs(a[i]) < th:
        i += 1
    while j > i and abs(a[j - 1]) < th:
        j -= 1
    return a[max(0, i - int(0.03 * RATE)):min(len(a), j + int(0.05 * RATE))]


def speak_len(s):
    """읽는 데 걸리는 상대 길이: 한글 1, 영문 1.5, 숫자 1.7(761 → 칠백육십일), %는 '퍼센트' 3, ~는 '에서' 2,
    문장 끝 쉼 3(0.25 같은 소수점은 빼고), 쉼표 1.2(실제 Charon 음성으로 맞춤, 숫자·기호는 2026-12-10 보완)."""
    n = len(re.findall(r"[가-힣]", s)) + 1.5 * len(re.findall(r"[A-Za-z]", s)) + 1.7 * len(re.findall(r"[0-9]", s))
    n += 3 * s.count("%") + 2 * s.count("~")
    return n + 3 * len(re.findall(r"[.!?…](?=\s|$)", s)) + 1.2 * s.count(",") + 1


def squeeze(a, max_sil=0.35, th=300):
    """긴 쉼을 max_sil 초로 줄인다(릴스 속도감). 말소리는 건드리지 않는다."""
    lim = int(max_sil * RATE)
    out, run = array.array("h"), 0
    for x in a:
        if abs(x) < th:
            run += 1
            if run > lim:
                continue
        else:
            run = 0
        out.append(x)
    return out


def pauses(a, hop_s=0.02, min_len=0.12):
    """쉼(조용한 구간) 목록: [(가운데 샘플, 길이초)]. 기준은 말소리 크기의 상대값."""
    hop = int(hop_s * RATE)
    en = [sum(abs(x) for x in a[i:i + hop:3]) for i in range(0, len(a) - hop, hop)]
    loud = sorted(en)[int(len(en) * 0.9)] if en else 1
    th = loud * 0.06
    out, run = [], None
    for i, e in enumerate(en + [loud]):
        if e < th:
            run = i if run is None else run
        elif run is not None:
            ln = (i - run) * hop_s
            if ln >= min_len and run > 0:
                out.append((int((run + i) / 2 * hop), ln))
            run = None
    return out


def _dp(est, P, bonus):
    """짐작 위치 est 들을 쉼 P 에 순서대로 짝짓기. 비용 = 거리 − 쉼 길이 보너스. 반환: 고른 쉼 번호들."""
    n, m = len(est), len(P)
    INF = float("inf")
    cost = lambda i, j: abs(P[j][0] - est[i]) / RATE - bonus[i] * min(P[j][1], 1.2)
    dp = [[INF] * m for _ in range(n)]
    bk = [[-1] * m for _ in range(n)]
    for j in range(m):
        dp[0][j] = cost(0, j)
    for i in range(1, n):
        best, bj = INF, -1
        for j in range(m):
            if j > 0 and dp[i - 1][j - 1] < best:
                best, bj = dp[i - 1][j - 1], j - 1
            if best < INF:
                dp[i][j] = best + cost(i, j)
                bk[i][j] = bj
    j = min(range(m), key=lambda x: dp[n - 1][x])
    out = []
    for i in range(n - 1, -1, -1):
        out.append(j)
        j = bk[i][j]
    return out[::-1]


def align(a, says, big):
    """부분(화면 한 장) 경계 샘플 위치 목록.
    부분 안의 문장 끝('핫이슈.' 같은 머리말, '…있습니다. 내일…' 같은 두 문장)까지 모두 '문장 끝'으로 보고,
    문장 끝 전부를 실제 쉼에 순서대로 하나씩 짝짓는다(_dp). 문장 끝마다 제 쉼을 가져가니 한 문장씩 밀리지 않는다.
    (2026-12-10: 장면 경계만 따로 맞추던 방식이 핫이슈 제목 뒤 쉼을 장면 끝으로 잘못 골라, 요약을 읽는 중에 끝 화면이 나옴)
    짐작 위치는 글자 비율, 장면이 바뀌는 문장 끝(줄바꿈 — 1초쯤 쉬라고 지시)에는 긴 쉼 보너스를 더 준다."""
    units = []   # (부분 번호, 글)
    for i, s in enumerate(says):
        for u in sents(s) or [s]:
            units.append((i, u))
    w = [speak_len(u) for _, u in units]
    acc = [0]
    for x in w:
        acc.append(acc[-1] + x)
    tot = acc[-1]
    ends = list(range(len(units) - 1))                          # 마지막 문장 끝은 소리 끝
    part_end = [units[j + 1][0] != units[j][0] for j in ends]   # 이 문장 끝이 부분 경계인가
    bonus = [3.0 if part_end[j] and big[units[j][0]] else (1.6 if part_end[j] else 1.2) for j in ends]
    est = [len(a) * acc[j + 1] / tot for j in ends]
    P = pauses(a)
    if len(P) >= len(ends) and ends:
        pick = _dp(est, P, bonus)
        pos = [P[k][0] for k in pick]
    else:
        print(f"::warning::릴스 음성: 쉼({len(P)}개)이 문장 끝({len(ends)}개)보다 적어 글자 비율로만 나눠요")
        pos = [int(e) for e in est]
    cuts = [pos[j] for j in ends if part_end[j]]
    # 확인용: 부분마다 '실제 길이 ÷ 글자로 짐작한 길이'. 0.5 아래나 2 위면 경계가 밀렸을 수 있다.
    bounds = [0] + cuts + [len(a)]
    pw = [sum(w[k] for k, (i, _) in enumerate(units) if i == pi) for pi in range(len(says))]
    rate = len(a) / tot
    for pi in range(len(says)):
        r = (bounds[pi + 1] - bounds[pi]) / max(1.0, pw[pi] * rate)
        if not 0.5 <= r <= 2.0:
            print(f"::warning::릴스 음성: {pi + 1}번째 문장 길이가 이상해요(짐작의 {r:.1f}배) — 화면과 목소리가 어긋났을 수 있어요: {says[pi][:30]}")
    return cuts


# ---------- 오프닝 음악(Lyria 곡) ----------
MUSIC_RATE = 44100
END_SEC = 5.0     # 곡의 마지막 5초(마무리)는 영상 끝에 맞춰 붙인다


def theme_path():
    """쓸 곡: 환경변수 REEL_MUSIC(파일 경로 또는 후보 글자 A~D) → music/theme.wav → 없으면 None(직접 만든 bgm.py)."""
    v = os.environ.get("REEL_MUSIC", "")
    if len(v) == 1 and (HERE / "music" / "candidates" / f"{v.upper()}.wav").exists():
        return HERE / "music" / "candidates" / f"{v.upper()}.wav"
    if v and Path(v).exists():
        return Path(v)
    t = HERE / "music" / "theme.wav"
    return t if t.exists() else None


def read_raw(path):
    with wave.open(str(path)) as wf:
        assert wf.getnchannels() == 1 and wf.getsampwidth() == 2
        return array.array("h", wf.readframes(wf.getnframes())), wf.getframerate()


def to_mono44(src, dst):  # 44.1kHz 모노 16비트로(품질 좋은 변환): ffmpeg, 없으면 맥 afconvert
    if FFMPEG:
        subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(src), "-ac", "1", "-ar", str(MUSIC_RATE),
                        "-c:a", "pcm_s16le", "-af", "aresample=resampler=soxr" if "soxr" in FFMPEG_FEATURES() else "anull",
                        str(dst)], check=True)
    else:
        subprocess.run(["afconvert", "-f", "WAVE", "-d", f"LEI16@{MUSIC_RATE}", "-c", "1", str(src), str(dst)], check=True)
    return read_raw(dst)[0]


def FFMPEG_FEATURES(_c={}):
    if "v" not in _c:
        r = subprocess.run([FFMPEG, "-hide_banner", "-version"], capture_output=True, text=True)
        _c["v"] = r.stdout
    return _c["v"]


def find_hit(m, R=MUSIC_RATE, lo=0.8, hi=6.0):
    """곡 앞부분에서 가장 세게 '쾅' 하는 순간(초)을 찾는다: 직전 0.3초보다 갑자기 커지는 곳."""
    hop = int(0.01 * R)
    en = [sum(abs(x) for x in m[i:i + hop:4]) for i in range(0, min(len(m), int((hi + 0.5) * R)), hop)]
    best, bi = -1.0, int(3.0 / 0.01)
    for i in range(int(lo / 0.01), min(len(en), int(hi / 0.01))):
        prev = sum(en[i - 30:i]) / 30
        score = en[i] - 1.5 * prev
        if score > best:
            best, bi = score, i
    return bi * 0.01


def xfade(a, b, sec, R=MUSIC_RATE):
    n = min(int(sec * R), len(a), len(b))
    mid = array.array("h", (int(a[len(a) - n + i] * (1 - i / n) + b[i] * (i / n)) for i in range(n)))
    return a[:len(a) - n] + mid + b[n:]


def theme_info(path):
    """music/theme.json(make_theme.py가 적은 '쾅'·반주 구간·마무리 위치)이 있으면 읽는다."""
    j = Path(path).with_suffix(".json")
    return json.loads(j.read_text(encoding="utf-8")) if j.exists() else None


def beat_grid(hit, bed_range, bpm, until):
    """영상 시간 기준 박 위치들. 앞부분은 원곡 박 그대로, 반주를 이어 붙인 뒤로는 반주 구간의 박을 되풀이."""
    beat = 60 / bpm
    b0, b1 = bed_range
    grid = [hit + k * beat for k in range(int((b1 - hit) / beat) + 1) if hit + k * beat < b1 - 0.05]
    bed_beats = [t - b0 for t in grid if t >= b0 - 0.05]
    c = 0
    while grid[-1] < until:
        grid += [b1 + c * (b1 - b0) + x for x in bed_beats]
        c += 1
    return grid


def arrange(m, total, hit, end_at, sting, R=MUSIC_RATE, bed_range=None):
    """곡을 영상 길이에 맞춘다: 앞(오프닝+반주)은 그대로 쓰고 모자라면 반주를 이어 붙인다.
    끝인사가 끝나는 end_at 초에 곡의 마무리 화음(sting 초) 0.3초 앞부분을 붙여, 화음이 끝인사 바로 뒤에 울리게."""
    L = len(m)
    need = int((end_at + 0.3) * R)
    if bed_range:  # 잔잔한 반주 구간만 마디 단위로 이어 붙인다(끝부분의 웅장한 구간은 안 씀)
        b0, b1 = bed_range
        body = m[:int(b1 * R)]
        # 박 맞추기(12/10): 겹치는 0.4초를 반주 시작점 '앞'에서 가져와, 이어 붙인 반주의 첫 박이 정확히 b1 자리에 오게
        bed = m[int((b0 - 0.4) * R):int(b1 * R)]
    else:
        body = m[:max(R, int((sting - 1.0) * R))]
        bed = m[int((hit + 3) * R):max(int((hit + 3) * R) + R, int((sting - 1.0) * R))]
    while len(body) < need:
        body = xfade(body, bed, 0.4)
    s0 = int((sting - 0.3) * R)
    ending = m[s0:s0 + int((total - end_at + 0.3) * R)]
    return xfade(body[:need], ending, 0.3)


# ---------- 화면 ----------
def shoot(n, k):
    out = OUT / f"reel_{n + 1:02d}_{k + 1}.png"
    url = (HERE / "reel.html").as_uri() + f"?n={n}&k={k}"
    subprocess.run([CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    "--window-size=1080,1920", "--virtual-time-budget=8000", "--allow-file-access-from-files",
                    f"--screenshot={out}", url], check=True, capture_output=True, timeout=90)
    return out


def main():
    ed = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("reel_*.png"):  # 지난번 장면 그림 정리(이 시안 폴더 안의 출력물만)
        old.unlink()
    data = build(ed)
    # 읽기 대본만 아나운서 말투로(화면 글은 구어체 그대로). 요약·왜 중요해 문장만 바꾸고 제목은 그대로.
    sys.path.insert(0, str(HERE))
    import announcer
    targets = [p for sc_ in data["scenes"] for p in sc_["parts"] if p.get("role") in ("s", "why")]
    src_lines = [p["say"] for p in targets]
    ck = OUT / "tts_cache" / ("script_v2_" + hashlib.sha1("\n".join(src_lines).encode()).hexdigest()[:16] + ".json")
    if ck.exists():  # 같은 원문이면 지난번에 바꾼 대본을 그대로(음성 저장본과 짝이 맞게)
        conv, how = json.loads(ck.read_text(encoding="utf-8")), "저장해 둔 대본"
    else:
        conv, how = announcer.convert(src_lines, [p["role"] for p in targets])
        if os.environ.get("GEMINI_API_KEY"):
            ck.parent.mkdir(parents=True, exist_ok=True)
            ck.write_text(json.dumps(conv, ensure_ascii=False), encoding="utf-8")
    for p, c in zip(targets, conv):
        p["say"] = p.pop("pre", "") + c
    print("말투 바꾸기:", how)
    (OUT / "script.txt").write_text("\n".join(" / ".join(p["say"] for p in sc_["parts"]) for sc_ in data["scenes"]) + "\n",
                                    encoding="utf-8")
    (HERE / "data.js").write_text("window.DATA = " + json.dumps(data, ensure_ascii=False) + ";\n", encoding="utf-8")

    # 음성: 장면마다 따로 읽힌다(2026-12-10부터). 장면 경계는 짐작할 필요가 없어 화면과 목소리가 장면 단위로 어긋나지 않는다.
    #   (전에는 대본 전체를 한 번에 읽혀 장면 경계를 쉼으로 짐작했는데, 12/10에 핫이슈 요약을 읽는 중에 끝 화면이 나왔다)
    #   장면 안 제목·요약 경계만 그 장면 소리 안에서 쉼으로 맞춘다(align). 음성 값은 글자 길이로 매겨져 비용은 거의 같다.
    flat = [(n, k, clean(p["say"])) for n, s in enumerate(data["scenes"]) for k, p in enumerate(s["parts"])]
    seg = []
    clips = []
    for n in range(len(data["scenes"])):
        texts = [t for n2, _, t in flat if n2 == n]
        clip = trim(tts(" ".join(texts), OUT / f"voice_{n + 1:02d}.wav"))
        clips.append(clip)
        cuts = [0] + (align(clip, texts, [False] * (len(texts) - 1)) if len(texts) > 1 else []) + [len(clip)]
        seg += [clip[cuts[i]:cuts[i + 1]] for i in range(len(texts))]
    # 따로 읽혀 장면마다 목소리 크기가 조금 다를 수 있어, 말소리 크기를 가운데 값에 맞춘다(0.7~1.4배 안에서)
    lv = [(sum(x * x for x in c[::5] if abs(x) > 300) / max(1, sum(1 for x in c[::5] if abs(x) > 300))) ** 0.5 for c in clips]
    mid = sorted(lv)[len(lv) // 2]
    gain = [max(0.7, min(1.4, mid / max(1.0, v))) for v in lv]
    seg = [array.array("h", (max(-32767, min(32767, int(x * gain[flat[i][0]]))) for x in sg)) if abs(gain[flat[i][0]] - 1) > 0.03 else sg
           for i, sg in enumerate(seg)]
    print("장면별 목소리 크기 맞춤:", [round(g, 2) for g in gain])

    theme = theme_path()
    intro = INTRO_HIT
    if theme:
        m44 = to_mono44(theme, OUT / "theme_44k.wav")
        Ls = len(m44) / MUSIC_RATE
        info = theme_info(theme) or {}
        if info:
            intro, sting, bed_range = info["hit"], info["sting"], info["bed"]
        else:
            intro = find_hit(m44)
            sting = find_hit(m44, lo=max(intro + 10, Ls - 14), hi=Ls - 0.5)  # 끝부분의 마무리 화음
            bed_range = None
        end_len = min(Ls - (sting - 0.3), 3.6)
        print(f"오프닝 음악: {theme.name} ('쾅' {intro:.2f}초, 마무리 {sting:.2f}초, 곡 길이 {Ls:.0f}초)")
    else:
        print("오프닝 음악: 직접 만든 곡(bgm.py)")

    voice, steps = array.array("h"), []
    for n, s in enumerate(data["scenes"]):
        idx = [i for i, f in enumerate(flat) if f[0] == n]
        parts = [squeeze(seg[i], 0.3) for i in idx]  # 문장 사이 쉼은 최대 0.3초씩(앞뒤 합쳐 0.6초)
        a = array.array("h")
        for x in parts:
            a += x
        durs = [len(x) / RATE for x in parts]
        a2 = trim(a)  # 장면 앞뒤 쉼은 아래에서 정해진 길이로 맞춘다
        cut_front = 0
        while cut_front < len(a) and abs(a[cut_front]) < 300:
            cut_front += 1
        cut_front = max(0, cut_front - int(0.03 * RATE))
        durs[0] -= cut_front / RATE
        durs[-1] -= (len(a) - cut_front - len(a2)) / RATE
        last = n == len(data["scenes"]) - 1
        head = intro + 0.35 if n == 0 else 0.25   # 첫 장면: 오프닝 음악이 먼저('쾅' 직후 목소리)
        tail = (end_len if theme else 2.6) if last else (0.6 if n == 0 else 0.35)  # 끝 장면: 마무리 화음이 울릴 시간
        if n == 0:
            voice_start = head
        voice += array.array("h", [0] * int(head * RATE)) + a2
        if last:
            voice_end = len(voice) / RATE
            sting_at = voice_end + 0.3   # 마무리 화음이 울릴 영상 시각
            if theme and bed_range:      # 박 맞추기(12/10): 끝인사 0.2초 뒤 이후의 첫 박에 화음을 떨어뜨린다
                grid = beat_grid(intro, bed_range, info.get("bpm", 112), voice_end + 2)
                sting_at = min(t for t in grid if t >= voice_end + 0.2)
                tail += sting_at - (voice_end + 0.3)   # 늦어진 만큼 마지막 장면을 늘린다
        voice += array.array("h", [0] * int(tail * RATE))
        durs[0] += head
        durs[-1] += tail
        for k, dsec in enumerate(durs):
            steps.append({"png": str(shoot(n, k)), "sec": max(0.4, dsec), "group": n})
        print(f"장면 {n + 1}: {sum(durs):.1f}초", [round(x, 1) for x in durs])

    # 배경음악: 오프닝은 크게 → 목소리 나오면 작게(DUCK_DB) → 끝인사 뒤 마무리는 다시 크게
    total = len(voice) / RATE
    if theme:
        R = MUSIC_RATE
        with wave.open(str(OUT / "voice_track24.wav"), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(RATE)
            wf.writeframes(voice.tobytes())
        v = to_mono44(OUT / "voice_track24.wav", OUT / "voice_track44.wav")
        m = arrange(m44, len(v) / R, intro, sting_at - 0.3, sting, bed_range=bed_range)
        end_at = sting_at
    else:
        sys.path.insert(0, str(HERE))
        import bgm
        R = RATE
        v = voice
        end_at = voice_end + 0.25
        bgm.make(total + 0.3, str(OUT / "bgm.wav"), INTRO_HIT, end_at)
        m = read_pcm(OUT / "bgm.wav")
    speech = [x for x in v[::7] if abs(x) > 300]
    v_rms = (sum(x * x for x in speech) / max(1, len(speech))) ** 0.5
    bed = m[int((intro + 3) * R):int((voice_end - 1) * R):7]
    b_rms = (sum(x * x for x in bed) / max(1, len(bed))) ** 0.5
    peak = max(1, max(abs(x) for x in m[:int((intro + 1) * R)]))
    loud1 = max((sum(x * x for x in m[int(t * R):int((t + 1) * R):7]) / max(1, len(m[int(t * R):int((t + 1) * R):7]))) ** 0.5
                for t in [k * 0.5 for k in range(int((intro + 1) * 2))]) or 1
    open_g = min(OPEN_GAIN, 0.9 * 32767 / peak, v_rms * 10 ** (OPEN_DB / 20) / loud1)  # 찢어지지 않게, 말소리보다 크지 않게
    lead_end = sum(st["sec"] for st in steps if st["group"] <= 1)   # 1면 장면이 끝나는 시각
    target = v_rms * 10 ** (DUCK_DB / 20)
    target2 = v_rms * 10 ** (DUCK_DB2 / 20)
    duck = min(open_g, target / max(1.0, b_rms))
    # 곡마다 반주 크기가 들쭉날쭉해서, 0.1초마다 곡의 크기를 재어 목소리 밑에서는 늘 같은 크기로 맞춘다(자동 볼륨)
    hop, win = int(0.1 * R), int(0.5 * R)
    loc = [(sum(x * x for x in m[max(0, i - win // 2):i + win // 2:9]) / max(1, len(m[max(0, i - win // 2):i + win // 2:9]))) ** 0.5
           for i in range(0, len(m), hop)]
    sm = [sum(loc[max(0, k - 5):k + 6]) / len(loc[max(0, k - 5):k + 6]) for k in range(len(loc))]  # 1초 평균
    def duck_at(t):
        k = min(len(sm) - 1, int(t * R / hop))
        tg = target if t < lead_end - 0.5 else (target2 if t > lead_end + 0.5 else
                                                 target + (target2 - target) * (t - lead_end + 0.5))
        return max(0.0, min(open_g, tg / max(1.0, sm[k])))
    t_a, t_b = voice_start - 0.1, voice_start + 0.5        # 오프닝 → 작게
    t_c, t_d = voice_end + 0.05, end_at                    # 작게 → 마무리
    def g(t):
        if t < t_a: return open_g
        if t < t_b: return open_g + (duck_at(t) - open_g) * (t - t_a) / (t_b - t_a)
        if t < t_c: return duck_at(t)
        if t < t_d: return duck_at(t) + (open_g * 0.8 - duck_at(t)) * (t - t_c) / (t_d - t_c)
        return open_g * 0.8
    n = min(len(v), len(m))
    mix = array.array("h", (max(-32767, min(32767, int(v[i] + g(i / R) * m[i]))) for i in range(n)))
    fade = int(0.6 * R)  # 맨 끝 살짝 페이드아웃
    for i in range(min(fade, n)):
        mix[n - 1 - i] = int(mix[n - 1 - i] * i / fade)
    print(f"배경음악: 오프닝 {open_g:.2f}(말소리보다 {OPEN_DB}dB), 목소리 밑 1면까지 {DUCK_DB}dB → 그 뒤 {DUCK_DB2}dB(자동 볼륨)")
    with wave.open(str(OUT / "reel.wav"), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(R)
        wf.writeframes(mix.tobytes())
    plan = OUT / "plan.json"
    plan.write_text(json.dumps({"scenes": steps, "audio": str(OUT / "reel.wav"), "out": str(OUT / "reel.mp4")},
                               ensure_ascii=False), encoding="utf-8")
    print(f"전체 길이: {total:.1f}초, 화면 {len(steps)}장")

    try:
        import PIL  # noqa: F401
        has_pil = True
    except ImportError:
        has_pil = False
    if FFMPEG and has_pil:  # GitHub Actions·리눅스
        import video
        video.make(plan)
    else:  # 이 Mac(시안용)
        exe = HERE / "video"
        if not exe.exists() or exe.stat().st_mtime < (HERE / "video.swift").stat().st_mtime:
            subprocess.run(["swiftc", "-O", "-swift-version", "5", str(HERE / "video.swift"), "-o", str(exe)], check=True)
        subprocess.run([str(exe), str(plan)], check=True)


if __name__ == "__main__":
    main()
