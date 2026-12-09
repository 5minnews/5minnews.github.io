#!/usr/bin/env python3
"""오분뉴스 인스타 카드 만들기: 신문 JSON → 카드 9장(JPEG, 1080×1350): 표지(목차) · 1면 · 코너 5장(기사 4개씩) · 증시·좋은 소식·한 단어 · 매일 받아 보기 안내.
사용: python3 tools/sns_cards.py editions/2026-12-10.json sns/2026-12-10
- 화면 틀은 tools/sns/cards.html(사이트 'A 조간' 모양). 크롬 헤드리스로 한 장씩 찍는다.
- 크롬 위치: 환경변수 CHROME, 없으면 google-chrome / chromium / 맥 크롬 순서로 찾는다.
- 인스타 API는 JPEG만 받으므로 Pillow로 JPEG로 바꾼다(pip install pillow).
"""
import json, os, re, shutil, subprocess, sys, tempfile
from datetime import date
from pathlib import Path

TPL = Path(__file__).resolve().parent / "sns"
SKY = {"sun": "☀️", "partly": "⛅", "cloud": "☁️", "rain": "🌧️", "snow": "❄️"}
WD = "월화수목금토일"


def chrome():
    for c in [os.environ.get("CHROME"), shutil.which("google-chrome"), shutil.which("google-chrome-stable"),
              shutil.which("chromium"), shutil.which("chromium-browser"),
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]:
        if c and Path(c).exists():
            return c
    sys.exit("크롬을 찾지 못했어요(CHROME 환경변수로 위치를 알려 주세요)")


def cards(ed):
    d = date.fromisoformat(ed["date"])
    w = ed["weather"]
    L, secs = ed["lead"], ed["sections"]
    g = ed["good"]
    return {
        "dateLong": f"{d.year}년 {d.month}월 {d.day}일 {WD[d.weekday()]}요일",
        "weather": f"{SKY.get(w['sky'], '')} {w['city']} {w['label']} {w['lo']}° / {w['hi']}°",
        # 인스타에도 전체 내용(2026-12-09 사용자 결정: 공익 목적, 매일 받아 볼 사람은 프로필 링크로)
        "card": [{"kind": "cover", "t": L["t"], "toc": [{"name": s["name"], "t": s["items"][0]["t"]} for s in secs]},
                 {"kind": "lead", "t": L["t"], "s": L["s"], "why": L.get("why", "")}]
                + [{"kind": "sec", "name": s["name"], "note": s.get("note", ""), "items": s["items"][:4]} for s in secs]
                + [{"kind": "extra", "market": ed.get("market"), "good": g, "word": ed["word"]}, {"kind": "out", "sub": True}],
        "short": [],
    }


def main():
    try:
        from PIL import Image
    except ImportError:  # 이 Mac 시험용: Pillow가 없으면 맥 기본 sips로 바꾼다(빈 화면 검사는 건너뜀)
        Image = None
    ed = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
    data = cards(ed)
    exe = chrome()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for f in TPL.iterdir():
            shutil.copy(f, work / f.name)
        (work / "data.js").write_text("window.DATA = " + json.dumps(data, ensure_ascii=False) + ";\n", encoding="utf-8")
        for n in range(len(data["card"])):
            png = work / f"c{n}.png"
            url = (work / "cards.html").as_uri() + f"?mode=card&n={n}"
            subprocess.run([exe, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                            "--force-device-scale-factor=1", "--window-size=1080,1350", "--virtual-time-budget=8000",
                            "--allow-file-access-from-files", f"--screenshot={png}", url],
                           check=True, capture_output=True, timeout=120)
            dst = out / f"card_{n + 1:02d}.jpg"
            if Image is None:
                subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "90", str(png), "--out", str(dst)],
                               check=True, capture_output=True)
            else:
                im = Image.open(png).convert("RGB")
                if im.size != (1080, 1350):
                    sys.exit(f"카드 크기가 이상해요: {im.size}")
                if len(set(im.resize((54, 68)).getdata())) < 8:  # 빈 화면(스크립트 오류) 막기
                    sys.exit(f"{n + 1}번 카드가 비어 있어요(화면 틀 오류)")
                im.save(dst, "JPEG", quality=90, optimize=True, progressive=True)
            # 글이 길어 글씨를 줄였는지·그래도 넘치는지(cards.html 의 fit, 2026-12-10 추가)
            dom = subprocess.run([exe, "--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1080,1350",
                                  "--force-device-scale-factor=1", "--virtual-time-budget=8000",
                                  "--allow-file-access-from-files", "--dump-dom", url],
                                 capture_output=True, text=True, timeout=120).stdout
            k = re.search(r'data-fit="([\d.]+)"', dom)
            note = f" (글씨 {float(k.group(1)) * 100:.0f}%)" if k and float(k.group(1)) < 1 else ""
            if 'data-over="1"' in dom:
                print(f"::warning::{n + 1}번 카드: 글씨를 70%까지 줄여도 틀을 넘어요 — 글을 줄여 주세요")
            print(f"{dst}{note}")


if __name__ == "__main__":
    main()
