#!/usr/bin/env python3
"""릴스 읽기 대본을 아나운서 말투(합니다체)로 바꾼다. 화면 글(카드 문구)은 구어체 그대로 둔다.
1) GEMINI_API_KEY 가 있으면 Gemini 문장 모델에 한 번에 맡긴다(하루 1회 호출).
   모델은 이 키의 공식 모델 목록에서 고른다(flash-lite → flash 순, 음성·이미지·미리보기 모델 제외). TEXT_MODEL 로 고정 가능.
2) 결과마다 검사: 숫자가 그대로인지, 길이가 크게 바뀌지 않았는지, '다'로 끝나는지. 어긋나면 그 문장만 규칙 변환.
3) 키가 없으면 규칙 변환만 한다(흔한 어미만: ~예요/이에요/있어요/했어요/해요/돼요 …).
"""
import json, os, re, urllib.error, urllib.request

API = "https://generativelanguage.googleapis.com/v1beta"

RULES = [  # (문장 끝 패턴, 바꿀 말) — 위에서부터 먼저 맞는 것 하나만
    (r"거예요$", "것입니다"), (r"(이)?에요$", "입니다"), (r"예요$", "입니다"),
    (r"(았|었|였|했|됐|겠)어요$", r"\1습니다"), (r"있어요$", "있습니다"), (r"없어요$", "없습니다"),
    (r"해요$", "합니다"), (r"돼요$", "됩니다"), (r"봐요$", "봅니다"), (r"와요$", "옵니다"),
    (r"줘요$", "줍니다"), (r"져요$", "집니다"), (r"려요$", "립니다"), (r"나요$", "납니다"),
    (r"가요$", "갑니다"), (r"서요$", "섭니다"), (r"내요$", "냅니다"), (r"래요$", "랍니다"),
    (r"대요$", "답니다"), (r"죠$", "습니다"),
]


def _ss(ch):  # 받침이 ㅆ인 글자인지(뽑혔·했·갔·됐 …)
    o = ord(ch) - 0xAC00
    return 0 <= o < 11172 and o % 28 == 20


def rule(s):
    body, end = re.match(r"^(.*?)([.!?]*)$", s.strip()).groups()
    if end == "?":
        return s
    if body.endswith("어요") and len(body) > 2 and _ss(body[-3]):  # ~ㅆ어요 → ~ㅆ습니다
        return body[:-2] + "습니다" + (end or ".")
    for pat, rep in RULES:
        if re.search(pat, body):
            return re.sub(pat, rep, body) + (end or ".")
    return s


WHY_RULES = [  # '왜 중요할까요?' 다음 문장: ~기 때문입니다
    (r"(있|없)어요$", r"\1기 때문입니다"), (r"거예요$", "것이기 때문입니다"),
    (r"이에요$", "이기 때문입니다"), (r"예요$", "이기 때문입니다"),
    (r"해요$", "하기 때문입니다"), (r"돼요$", "되기 때문입니다"),
    (r"(있|없)습니다$", r"\1기 때문입니다"), (r"입니다$", "이기 때문입니다"),
    (r"합니다$", "하기 때문입니다"), (r"됩니다$", "되기 때문입니다"),
    (r"줘요$", "주기 때문입니다"), (r"봐요$", "보기 때문입니다"), (r"와요$", "오기 때문입니다"),
    (r"져요$", "지기 때문입니다"), (r"려요$", "리기 때문입니다"), (r"([가나서내])요$", r"\1기 때문입니다"),
    (r"[어아]요$", "기 때문입니다"),  # 바뀌어요 → 바뀌기, 좋아요 → 좋기
]


def rule_why(s):
    body, end = re.match(r"^(.*?)([.!?]*)$", s.strip()).groups()
    if body.endswith("때문입니다"):
        return body + "."
    if (body.endswith("어요") or body.endswith("습니다")) and _ss(body[-3 if body.endswith("어요") else -4]):
        return body[:-2 if body.endswith("어요") else -3] + "기 때문입니다."  # 했어요/했습니다 → 했기 때문입니다
    for pat, rep in WHY_RULES:
        if re.search(pat, body):
            return re.sub(pat, rep, body) + "."
    return rule(s)  # 못 바꾸면 보통 합니다체로


def ok(src, out):
    if re.findall(r"\d+", src) != re.findall(r"\d+", out):
        return False
    if not (0.8 <= len(out) / max(1, len(src)) <= 1.4):
        return False
    return bool(re.search(r"(다|까)[.!?]?$", out.strip()))


def _get(url, key):
    req = urllib.request.Request(url, headers={"x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def pick_model(key):
    if os.environ.get("TEXT_MODEL"):
        return os.environ["TEXT_MODEL"]
    names = [m["name"].replace("models/", "") for m in _get(f"{API}/models?pageSize=200", key).get("models", [])
             if "generateContent" in m.get("supportedGenerationMethods", [])]
    bad = ("tts", "image", "live", "audio", "embed", "preview", "exp", "robotics", "computer", "nano", "gemma")
    good = [n for n in names if n.startswith("gemini-") and not any(b in n for b in bad)]
    for want in ("flash-lite", "flash"):
        c = [n for n in good if want in n]
        if c:
            return sorted(c)[-1]  # 같은 종류 중 이름순 마지막(대개 최신)
    return good[0] if good else None


def ask(lines, kinds, key, model):
    items = [{"문장": t, "종류": "이유" if k == "why" else "보통"} for t, k in zip(lines, kinds)]
    prompt = ("아래 JSON 배열의 문장들을 TV 뉴스 아나운서가 읽는 말투(합니다체: ~입니다, ~습니다, ~했습니다)로 바꿔 주세요.\n"
              "규칙: 문장 끝 어미만 바꾸고 내용·숫자·이름·단어·순서는 그대로. 문장 개수도 그대로. 이미 합니다체면 그대로.\n"
              "종류가 '이유'인 문장은 '왜 중요할까요?'라는 질문에 답하는 문장이니 '~기 때문입니다.'로 끝내 주세요"
              "(예: '여야가 맞서고 있어요.' → '여야가 맞서고 있기 때문입니다.').\n"
              "답은 바꾼 문장만 담은, 같은 길이의 JSON 문자열 배열로만.\n\n" + json.dumps(items, ensure_ascii=False))
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    req = urllib.request.Request(f"{API}/models/{model}:generateContent", method="POST",
                                 data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read().decode("utf-8"))
    text = res["candidates"][0]["content"]["parts"][0]["text"]
    out = json.loads(text)
    if not isinstance(out, list) or len(out) != len(lines):
        raise ValueError("문장 개수가 달라요")
    return [str(x) for x in out]


def convert(lines, kinds=None):
    """lines → (바꾼 문장들, 방법 설명). kinds[i] == 'why' 면 '~기 때문입니다'로 끝낸다."""
    kinds = kinds or ["plain"] * len(lines)
    key = os.environ.get("GEMINI_API_KEY")
    how = "규칙 변환"
    out = None
    if key:
        try:
            model = pick_model(key)
            if model:
                out = ask(lines, kinds, key, model)
                how = f"Gemini 문장 모델({model})"
        except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError) as e:
            how = f"규칙 변환(문장 모델 실패: {str(e)[:80]})"
    res = []
    for i, s in enumerate(lines):
        o = out[i].strip() if out else None
        if kinds[i] == "why":
            res.append(o if o and ok(s, o) and re.search(r"때문입니다[.]?$", o) else rule_why(s))
        else:
            res.append(o if o and ok(s, o) else rule(s))
    return res, how


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    why = args and args[0] == "--why"
    r, how = convert(args[1:] if why else args, ["why"] * (len(args) - 1) if why else None)
    print(how)
    print("\n".join(r))
