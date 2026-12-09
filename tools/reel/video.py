#!/usr/bin/env python3
"""오분뉴스 릴스: 단계 이미지 + 음성 → 1080×1920 MP4(H.264 + AAC). video.swift 와 같은 화면을 리눅스에서 만든다.
- Pillow 로 한 장씩 그리고(장면마다 천천히 다가가기 1.0→1.025, 앞 장면과 6프레임 겹치기, 위쪽 진행 막대),
  ffmpeg 로 바로 넘겨 인코딩한다.
- 인스타 릴스 규격: H.264 High·yuv420p·30fps·closed GOP·moov 앞(faststart), AAC 48kHz 스테레오 128kbps.
사용: python3 video.py out/plan.json   (reel.py 가 plan.json 을 만들고 이 파일을 부른다)
"""
import json, subprocess, sys
from pathlib import Path

W, H, FPS, FADE = 1080, 1920, 30, 6
BG = (0xE9, 0xDF, 0xC9)
TRACK = (0x1B, 0x18, 0x14, int(0.18 * 255))
FILL = (0xB0, 0x24, 0x1B, int(0.9 * 255))


def make(plan_path):
    from PIL import Image, ImageDraw
    import reel  # FFMPEG 위치
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    sc = plan["scenes"]
    imgs = []
    for s in sc:
        im = Image.open(s["png"]).convert("RGB")
        if im.size != (W, H):
            im = im.resize((W, H), Image.LANCZOS)
        imgs.append(im)
    groups = [s["group"] for s in sc]
    gcount = max(groups) + 1
    glen, start_in = [0.0] * gcount, []
    for s in sc:
        start_in.append(glen[s["group"]])
        glen[s["group"]] += s["sec"]

    def zoom(im, t):  # 가운데를 1/z 만큼 잘라 원래 크기로 키운다 = swift 의 zoomRect 와 같음
        z = 1 + 0.025 * t
        w, h = W / z, H / z
        x0, y0 = (W - w) / 2, (H - h) / 2
        return im.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + w, y0 + h))

    gap, x0 = 8.0, 60.0
    bar_w = (W - 2 * x0 - gap * (gcount - 1)) / gcount
    bar_y0, bar_y1 = 22, 30  # 맨 위에서 22~30px(swift 는 아래 기준 H-30, 높이 8)

    def bars(frame, gi, gt):
        strip = frame.crop((0, bar_y0, W, bar_y1)).convert("RGBA")
        ov = Image.new("RGBA", strip.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        for j in range(gcount):
            a = x0 + j * (bar_w + gap)
            d.rectangle([round(a), 0, round(a + bar_w) - 1, bar_y1 - bar_y0 - 1], fill=TRACK)
            p = 1.0 if j < gi else (gt if j == gi else 0.0)
            if p > 0:
                d.rectangle([round(a), 0, max(round(a), round(a + bar_w * p) - 1), bar_y1 - bar_y0 - 1], fill=FILL)
        frame.paste(Image.alpha_composite(strip, ov).convert("RGB"), (0, bar_y0))

    out = plan["out"]
    cmd = [reel.FFMPEG, "-v", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", plan["audio"],
           "-map", "0:v", "-map", "1:a",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M",
           "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", str(FPS * 2), "-r", str(FPS),
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
           "-shortest", "-movflags", "+faststart",
           "-use_editlist", "0",  # 인스타 릴스 규격: 편집 목록(edit list) 없이 (2026-12-10 업로드 거부 뒤 추가)
           out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    frames = 0
    prev_last = None
    for i, s in enumerate(sc):
        n = max(1, round(s["sec"] * FPS))
        same = i > 0 and sc[i - 1]["group"] == s["group"]
        for k in range(n):
            gt = (start_in[i] + k / FPS) / glen[s["group"]]
            fr = zoom(imgs[i], gt)
            if i > 0 and k < FADE:  # 앞 장면이 살짝 겹치며 사라짐
                prev = zoom(imgs[i - 1], gt if same else 1.0)
                fr = Image.blend(fr, prev, 1 - k / FADE)
            bars(fr, s["group"], gt)
            p.stdin.write(fr.tobytes())
            frames += 1
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg 영상 만들기 실패")
    print("영상 저장:", out, f"{frames / FPS:.1f}초")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    make(sys.argv[1])
