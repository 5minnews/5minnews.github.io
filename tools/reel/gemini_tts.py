#!/usr/bin/env python3
"""구글 AI 스튜디오(Gemini API) 음성 만들기 — 오분뉴스 릴스용.
- 키는 환경변수 GEMINI_API_KEY 에서만 읽는다(화면·파일·로그에 출력하지 않는다). GitHub에선 Secrets로.
- 2026-12-09 확인한 공식 문서 기준: POST https://generativelanguage.googleapis.com/v1beta/interactions
  모델 gemini-3.8-flash-tts, 응답은 WAV(24kHz·모노·16비트)를 base64로.
- 목소리 30개 중 하나(AI 스튜디오에서 들어 보고 고르기): 예) Sulafat 따뜻함, Achird 친근함, Kore 단단함, Aoede 산뜻함.
사용(시험): GEMINI_API_KEY=... python3 gemini_tts.py "안녕하세요, 오분뉴스입니다." out.wav
"""
import base64, json, os, sys, time, urllib.error, urllib.request

URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = os.environ.get("TTS_MODEL", "gemini-3.8-flash-tts")
VOICE = os.environ.get("TTS_VOICE", "Charon")  # 2026-12-09 사용자 선택
STYLE = os.environ.get("TTS_STYLE", "아침 뉴스 아나운서처럼 차분하고 또렷하게, 신뢰감 있게, 조금 빠른 속도로. "
                       "줄이 바뀌는 곳(다음 소식으로 넘어갈 때)에서는 1초쯤 쉬어 주세요")


def _find_audio(obj):
    """응답 JSON 어디에 있든 audio 데이터(base64)를 찾는다(문서: steps[].content[] 중 type=audio 의 data)."""
    if isinstance(obj, dict):
        if obj.get("type") == "audio" and isinstance(obj.get("data"), str):
            return obj["data"]
        for v in obj.values():
            r = _find_audio(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in reversed(obj):  # 마지막 단계(model_output)부터
            r = _find_audio(v)
            if r:
                return r
    return None


def speak(text, out_path, voice=VOICE, style=STYLE, tries=4):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY 가 없어요(GitHub Secrets 또는 터미널 환경변수로 넣기).")
    body = {
        "model": MODEL,
        "input": [{"type": "user_input", "content": [{"type": "text", "text": text,
                   "annotations": [{"type": "speech_metadata", "style": style}]}]}],
        "response_format": {"type": "audio", "mime_type": "audio/wav", "sample_rate": 24000},
        "generation_config": {"speech_config": [{"voice": voice}]},
    }
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    wait = 20
    for i in range(tries):
        req = urllib.request.Request(URL, data=data, method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                res = json.loads(r.read().decode("utf-8"))
            b64 = _find_audio(res)
            if not b64:
                raise RuntimeError("응답에 음성이 없어요: " + json.dumps(res, ensure_ascii=False)[:300])
            with open(out_path, "wb") as f:
                f.write(base64.b64decode(b64))
            return out_path
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:300]
            if e.code == 402:  # 선불 잔액이 0 → 카드 결제 없이 멈춘 상태
                raise RuntimeError("AI 스튜디오 선불 잔액이 다 떨어졌어요. aistudio.google.com/billing 에서 충전하면 다시 돼요.")
            if e.code == 429 and "per day" in msg:  # 하루 한도는 기다려도 소용없음 → 바로 알림
                raise RuntimeError("오늘 무료 음성 한도(하루 10번)를 다 썼어요. 한국 시간 오후 5시쯤 다시 채워져요. " + msg[:200])
            if e.code in (429, 500, 503) and i < tries - 1:  # 분당 한도·일시 장애 → 기다렸다가 다시
                print(f"  음성 {e.code}, {wait}초 뒤 다시({i + 1}/{tries - 1})", file=sys.stderr)
                time.sleep(wait)
                wait *= 2
                continue
            raise RuntimeError(f"음성 만들기 실패 {e.code}: {msg}")


if __name__ == "__main__":
    print(speak(sys.argv[1], sys.argv[2]))
