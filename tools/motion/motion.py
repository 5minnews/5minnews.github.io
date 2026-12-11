#!/usr/bin/env python3
"""오분뉴스 무음 모션 그래픽 릴스 시안(2026-12-10): 신문 JSON → 목소리 없이 글 상자·움직임으로 전하는 세로 영상.
- 목소리·Gemini 호출 없음. 화면 글만으로 이해되게(소리 끄고 넘기는 사람 기준).
- 구성(2026-12-10 사용자 결정): 오프닝 '출근 전 1분, 오늘 쓸모 있는 5가지' → 기사 5개(1/5~5/5) → 끝 장면.
  5개는 아침 편집자(클로드)가 직장인에게 쓸모 있고 궁금한 기사로 골라 신문 JSON "reel" 에 적는다
  ([{"pick": "lead" | "money.2" ..., "hook": "짧은 머리말(선택)"}]). 없으면 1면·경제·국내·핫이슈·세계 첫 기사.
- 2026-12-11부터: 기사에 "me"(💼 나한테는?)가 있으면 요약 밑에 빨간 '나한테는?' 상자로 늘 한 화면에 함께 보여 준다(자리가 모자라면 글자를 조금씩 줄임, 12/10 사용자).
- 설명은 2~3줄: 기사 요약 전체(1면은 요약 앞 2문장, '왜 중요해?'는 안 넣음 — 12/10 사용자).
- 첫 화면(12/10 사용자 결정, 시안 A): 굵은 고딕 제목 + 차오르는 60초 눈금. '오분뉴스'는 5분짜리로 오해받아 첫 화면엔 안 쓴다.
  영상 시작과 함께 바로 보인다(곡을 첫 강박 0.12초 앞에서 시작). 움직임은 0.6초 안팎으로 느긋하게.
- 길이는 60초 안팎: 61초를 넘으면 읽는 속도를 최대 12글자/초까지 조금씩 올린다.
- 글이 머무는 시간 = 읽는 속도(CPS 글자/초) 기준. 장면 길이는 음악 박자(112BPM)에 맞춰 반올림.
- 기사 문장 속 숫자 낱말은 형광펜으로 그어 준다.
- 음악: ../reel/music/theme_H.wav(H 코퍼릿 팝, 123.7BPM) + theme_H.json(hit·bed·sting). MOTION_THEME=A 면 예전 A곡.
- 도구: Pillow + numpy + ffmpeg(없으면 imageio-ffmpeg 내장본). 리눅스(GitHub Actions)에서도 그대로 돈다.
사용: python3 motion.py 신문.json [출력.mp4]
"""
import gzip, io, json, math, os, re, shutil, subprocess, sys, wave
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
THEME = HERE.parent / "reel" / "music"
_TAG = os.environ.get("MOTION_THEME", "H").upper()
THEME_WAV = THEME / ("theme.wav" if _TAG == "A" else f"theme_{_TAG}.wav")
THEME_JSON = THEME / ("theme.json" if _TAG == "A" else f"theme_{_TAG}.json")
TJ = json.loads(THEME_JSON.read_text())
BEAT = 60 / float(TJ.get("bpm", 112))
W, H, FPS = 1080, 1920, 30
CPS = float(os.environ.get("MOTION_CPS", 10))  # 읽는 속도(공백 뺀 글자/초). 12/10 사용자: 다 읽고 기다리는 느낌 → 9에서 10으로
REST = 0.0  # 다 읽은 뒤 더 머무는 시간(초). 12/11 사용자: 컷마다 다 읽고 1초쯤 기다린다 → 1.0에서 0으로(박자 맞춤으로 0~0.5초는 남음)
MAX_SEC = 61.0  # 영상 길이 목표(첫 화면 '출근 전 1분')
BG = (0xEF, 0xE6, 0xD2)
PAPER = (0xFF, 0xFC, 0xF4)
INK = (0x1B, 0x18, 0x14)
SOFT = (0x5E, 0x55, 0x47)
RED = (0xB0, 0x24, 0x1B)
MARK = (0xF6, 0xD3, 0x4A)
UP, DOWN = (0xC8, 0x2A, 0x1E), (0x1F, 0x5F, 0xC8)  # 국내 관례: 오름 빨강, 내림 파랑
WD = "월화수목금토일"
LABEL = {"lead": "오늘의 1면", "money": "경제", "world": "세계", "korea": "국내", "hot": "요즘 핫이슈", "good": "좋은 소식"}
DEFAULT = ["lead", "money.0", "korea.0", "hot.0", "world.0"]  # "reel" 이 없을 때
X0, MAXW = 72, 936  # 왼쪽 여백·글 너비(오른쪽 인스타 버튼 자리 피해서)


# ---------- 글꼴 ----------
def font_path(cands):
    for c in cands:
        if c and Path(c).exists():
            return str(c)
    sys.exit(f"글꼴을 못 찾았어요: {cands[0]}")


PRET = {w: font_path([HERE / "fonts" / f"Pretendard-{w}.otf"]) for w in ("Medium", "Bold", "ExtraBold", "Black")}
# 제목 글꼴: Noto Serif KR Black(OFL). 맥·리눅스 똑같이 나오게 fonts/ 에 고정 굵기·한글+KS X 1001 한자만 남긴 파일을
# gzip 으로 줄여 둔다(11MB → 3.3MB, 12/10). 읽을 때 메모리에서 풀어 쓴다.
SERIF = font_path([os.environ.get("MOTION_SERIF"), HERE / "fonts" / "NotoSerifKR-Black.ttf.gz",
                   Path.home() / "Library/Fonts/NotoSerifKR-VF.ttf",
                   "/usr/share/fonts/opentype/noto/NotoSerifCJK-Black.ttc"])
_fc = {}
_SERIF_BYTES = None


def F(kind, size):
    k = (kind, size)
    if k not in _fc:
        if kind == "serif":
            if SERIF.endswith(".gz"):
                global _SERIF_BYTES
                if _SERIF_BYTES is None:
                    _SERIF_BYTES = gzip.decompress(Path(SERIF).read_bytes())
                f = ImageFont.truetype(io.BytesIO(_SERIF_BYTES), size)
            else:
                f = ImageFont.truetype(SERIF, size)
            try:
                f.set_variation_by_axes([900])
            except Exception:
                pass
        else:
            f = ImageFont.truetype(PRET[kind], size)
        _fc[k] = f
    return _fc[k]


# 글꼴에 없는 글자(주로 한자: Pretendard 에는 한자가 없어 네모로 나옴)는 보충 글꼴로 한 글자씩 바꿔 그린다(12/10).
# fonts/NotoSansKR-Hanja.ttf.gz = Noto Sans KR(OFL) 굵기 800에서 Pretendard 에 없는 한자·기호만 남긴 것.
_HANJA = gzip.decompress((HERE / "fonts" / "NotoSansKR-Hanja.ttf.gz").read_bytes())
_fb, _has = {}, {}


def has(font, ch):
    """글꼴에 이 글자가 있는지: '없는 글자' 그림과 똑같이 그려지면 없는 것."""
    k = (font.getname(), ch)
    if k not in _has:
        def pic(c):
            m = font.getmask(c)
            return m.size, bytes(m)
        _has[k] = ch.isspace() or pic(ch) != pic("\U0010FFFF")
    return _has[k]


def runs(text, font):
    """[(글자들, 쓸 글꼴)]. 어느 글꼴에도 없는 글자(이모지 등)는 네모 대신 뺀다."""
    size = font.size
    if size not in _fb:
        _fb[size] = [ImageFont.truetype(io.BytesIO(_HANJA), size), F("Bold", size), F("serif", size)]
    out = []
    for ch in text:
        f = next((g for g in [font] + _fb[size] if has(g, ch)), None)
        if f is None:
            if ch not in _warned:
                _warned.add(ch)
                print(f"글꼴에 없는 글자라 뺐어요: {ch!r}", file=sys.stderr)
            continue
        if out and out[-1][1] is f:
            out[-1][0] += ch
        else:
            out.append([ch, f])
    return out


_warned = set()


def tlen(text, font):
    return sum(f.getlength(t) for t, f in runs(text, font))


def dtext(d, x, y, text, font, fill):
    for t, f in runs(text, font):
        d.text((x, y), t, font=f, fill=fill, anchor="ls")
        x += f.getlength(t)


# ---------- 움직임 ----------
def clamp(p):
    return 0.0 if p < 0 else 1.0 if p > 1 else p


def e_out(p):
    return 1 - (1 - p) ** 3


def e_back(p, s=1.6):
    p -= 1
    return 1 + (s + 1) * p ** 3 + s * p ** 2


def fade(im, a):
    if a >= 0.999:
        return im
    o = im.copy()
    o.putalpha(im.getchannel("A").point(lambda v: int(v * a)))
    return o


# ---------- 글 배치 ----------
def wrap(text, font, maxw):
    lines, cur = [], []
    for w in text.split():
        if cur and tlen(" ".join(cur + [w]), font) > maxw:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def wrap_balanced(text, font, maxw):  # 줄 수는 그대로, 줄 길이를 고르게(한 낱말만 남는 줄 방지)
    best = wrap(text, font, maxw)
    lo, hi = maxw * 0.45, maxw
    for _ in range(14):
        mid = (lo + hi) / 2
        if len(wrap(text, font, mid)) <= len(best):
            hi = mid
        else:
            lo = mid
    return wrap(text, font, hi)


NUM = re.compile(r"\d")


def text_img(text, font, maxw, color, lh, balance=True, marks=True):
    """글을 투명 그림으로. 숫자가 든 낱말의 자리(형광펜용)도 돌려준다."""
    lines = (wrap_balanced if balance else wrap)(text, font, maxw)
    sp = font.getlength(" ")
    width = int(max(tlen(" ".join(l), font) for l in lines)) + 4
    im = Image.new("RGBA", (width, lh * len(lines)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    size = font.size
    spans = []
    for i, l in enumerate(lines):
        x, base = 0.0, i * lh + lh * 0.5 + size * 0.36
        run = None
        for w in l:
            wl = tlen(w, font)
            dtext(d, x, base, w, font, color)
            if marks and NUM.search(w):
                run = [run[0], x + wl] if run else [x, x + wl]
            elif run:
                spans.append((run[0] - 6, i * lh + lh * 0.52, run[1] + 6, i * lh + lh * 0.92))
                run = None
            x += wl + sp
        if run:
            spans.append((run[0] - 6, i * lh + lh * 0.52, run[1] + 6, i * lh + lh * 0.92))
    return im, spans, len(lines)


def chars(s):
    return len(re.sub(r"\s", "", s))


# ---------- 화면 요소 ----------
class El:
    """한 장면 요소: 나타나는 방식(anim), 시작(t0), 사라지는 시각(t1)."""

    def __init__(self, img, x, y, t0, anim="pop", dur=0.42, t1=None, base=None, spans=(), mark_t=None, mark_col=MARK):
        self.img, self.x, self.y, self.t0, self.anim, self.dur, self.t1 = img, x, y, t0, anim, dur, t1
        self.base, self.spans, self.mark_t, self.mark_col = base, list(spans), mark_t, mark_col
        self._full = None

    def compose(self, t):
        if self.base is None:
            return self.img
        if self.mark_t is None or t < self.mark_t:
            if self._full is None:
                self._full = self.base.copy()
                self._full.alpha_composite(self.img[0], self.img[1])
            return self._full
        im = self.base.copy()
        d = ImageDraw.Draw(im)
        ox, oy = self.img[1]
        done = True
        for k, (a, b, c, e) in enumerate(self.spans):
            p = e_out(clamp((t - self.mark_t - k * 0.18) / 0.32))
            if p < 1:
                done = False
            if p > 0:
                d.rectangle([ox + a, oy + b, ox + a + (c - a) * p, oy + e], fill=self.mark_col)
        im.alpha_composite(self.img[0], self.img[1])
        if done:
            self.base, self.mark_t, self._full = None, None, None
            self.img = im
        return im

    def draw(self, fr, t, off=(0, 0)):
        if t < self.t0:
            return
        p = clamp((t - self.t0) / self.dur)
        a, dx, dy, sc = 1.0, 0, 0, 1.0
        im = self.compose(t)
        w, h = im.size
        if self.anim == "pop":
            sc, a = 0.72 + 0.28 * e_back(p), clamp(p / 0.35)
        elif self.anim == "slide":
            dx = -(self.x + w) * (1 - e_out(p))
        elif self.anim == "slide_r":
            dx = (W - self.x) * (1 - e_out(p))
        elif self.anim == "up":
            dy, a = 50 * (1 - e_out(p)), e_out(p)
        elif self.anim == "fade":
            a = p
        elif self.anim == "stamp":
            sc, a = 1 + 0.55 * (1 - e_out(p)), clamp(p / 0.25)
        elif self.anim == "wipe":
            cw = int(w * e_out(p))
            if cw <= 0:
                return
            im = im.crop((0, 0, cw, h))
        if self.t1 is not None and t >= self.t1:
            q = clamp((t - self.t1) / 0.28)
            if q >= 1:
                return
            a *= 1 - q
            dy -= 46 * e_out(q)
        if sc != 1.0:
            nw, nh = max(1, int(w * sc)), max(1, int(h * sc))
            im = im.resize((nw, nh), Image.BILINEAR)
            dx += (w - nw) / 2
            dy += (h - nh) / 2
        im = fade(im, a)
        fr.paste(im, (int(self.x + dx + off[0]), int(self.y + dy + off[1])), im)


class Line:  # 그어지는 선
    def __init__(self, x0, x1, y, th, color, t0, dur=0.5, t1=None, center=False):
        self.a = (x0, x1, y, th, color, t0, dur, t1, center)

    def draw(self, fr, t, off=(0, 0)):
        x0, x1, y, th, color, t0, dur, t1, center = self.a
        if t < t0 or (t1 is not None and t >= t1 + 0.28):
            return
        p = e_out(clamp((t - t0) / dur))
        if center:
            m = (x0 + x1) / 2
            a, b = m - (m - x0) * p, m + (x1 - m) * p
        else:
            a, b = x0, x0 + (x1 - x0) * p
        if t1 is not None and t >= t1:
            q = clamp((t - t1) / 0.28)
            a, b = a + (b - a) * q, b
        if b - a > 1:
            ImageDraw.Draw(fr).rectangle([a + off[0], y + off[1], b + off[0], y + th + off[1]], fill=color)


def bump(t, beats, amt=0.05, dur=0.34):  # 박자에 맞춰 살짝 커졌다 돌아오는 배율
    return 1 + sum(amt * math.sin(math.pi * (t - b) / dur) for b in beats if 0 <= t - b < dur)


class Rise:
    """첫 화면 제목: 글자가 하나씩 줄 아래에서 밀려 올라오고(창 밖은 잘림), 끝날 때 위로 빠진다.
    roll=True 면 맨 앞 숫자가 1부터 차례로 굴러 그 수에 멈춘다(1→5가지). beats 에 맞춰 살짝 커진다."""

    def __init__(self, text, size, color, x, base, t0, t1, track=0, roll=False, beats=()):
        f = F("Black", size)
        self.h, self.b = int(size * (1.25 if "," in text else 1.12)), size * 0.97  # 글 창 높이, 창 안 글 밑선
        self.x, self.y, self.t0, self.t1, self.beats, self.roll = x, base - self.b, t0, t1, beats, None
        self.gl, px, pad = [], 6.0, 6

        def glyph(ch):
            im = Image.new("RGBA", (int(f.getlength(ch)) + 2 * pad, self.h), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((pad, self.b), ch, font=f, fill=color, anchor="ls")
            return im

        if roll:
            m = re.match(r"\d+", text)
            n, text = int(m.group()), text[m.end():]
            digs = [glyph(str(k)) for k in range(1, n + 1)]
            wd = max(g.width for g in digs)
            self.roll = (digs, wd, n)
            px += wd - 2 * pad + track
        for ch in text:
            self.gl.append((glyph(ch), px - pad))
            px += f.getlength(ch) + track
        self.w = int(px) + 12

    def draw(self, fr, t, off=(0, 0)):
        if t < self.t0 or t >= self.t1 + 0.28:
            return
        lay = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        n = len(self.gl) + (1 if self.roll else 0)

        def dy(i):  # i번째 글자의 위아래 자리
            d = self.h * (1 - e_out(clamp((t - self.t0 - i * 0.04) / 0.5)))
            if t >= self.t1:
                d -= self.h * clamp((t - self.t1 - 0.08 * i / max(1, n)) / 0.2) ** 2
            return int(d)

        k0 = 0
        if self.roll:
            digs, wd, last = self.roll
            v = 1 + (last - 1) * e_out(clamp((t - 0.05) / 0.85))  # 0.9초에 멈춤(표지는 1초 지점 화면)
            j, q = int(v), v - int(v)
            up = dy(0) if t >= self.t1 else 0
            for g, yy in ((digs[j - 1], -q), (digs[min(j, last - 1)], 1 - q)):
                if abs(yy) < 1 and (yy <= 0 or j < last):
                    lay.alpha_composite(_shift(g, int(yy * self.h) + up), ((wd - g.width) // 2, 0))
            k0 = 1
        for i, (g, gx) in enumerate(self.gl):
            o = dy(i + k0)
            if abs(o) < self.h:
                lay.alpha_composite(_shift(g, o), (max(0, int(gx)), 0))
        sc = bump(t, self.beats)
        x, y = self.x, self.y
        if sc != 1:
            nw, nh = int(self.w * sc), int(self.h * sc)
            lay = lay.resize((nw, nh), Image.BICUBIC)
            x, y = x - (nw - self.w) / 2, y - (nh - self.h) / 2
        fr.paste(lay, (int(x + off[0]), int(y + off[1])), lay)


def _shift(im, dy):  # 같은 크기 창 안에서 위아래로 민 그림
    if dy == 0:
        return im
    o = Image.new("RGBA", im.size, (0, 0, 0, 0))
    o.paste(im, (0, dy))
    return o


class Ruler:  # 첫 화면의 60초 눈금: t0~t2 동안 왼쪽부터 빨갛게 차오르고, 'NN초' 숫자가 끝을 따라간다
    def __init__(self, x0, x1, y, t0, t2, t1):
        self.a = (x0, x1, y, t0, t2, t1)

    def draw(self, fr, t, off=(0, 0)):
        x0, x1, y, t0, t2, t1 = self.a
        if t >= t1 + 0.28:
            return
        q = clamp((t - t1) / 0.28)
        p = clamp((t - t0) / (t2 - t0))
        n, m = x1 - x0, 60  # m: 숫자가 눈금 밖으로 나갈 자리
        lay = Image.new("RGBA", (n + 2 * m, 150), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        d.rectangle([m, 14, m + n, 19], fill=INK)
        if p > 0:
            d.rectangle([m, 14, m + n * p, 19], fill=RED)
        for i in range(61):
            x = m + i * (n - 3) / 60
            near = max(0.0, 1 - abs(i - p * 60) / 2.5) if 0 < p < 1 else 0  # 지나가는 자리의 눈금이 살짝 길어짐
            d.rectangle([x, 14, x + 3, (54 if i % 5 == 0 else 38) + 14 * near], fill=RED if p > 0 and i <= p * 60 else INK)
        f, fb = F("Medium", 34), F("Black", 44)
        lab = f"{round(p * 60)}초"
        hw = fb.getlength(lab) / 2
        lx = min(max(m + n * p, m + hw), m + n - hw)
        if lx - hw > m + 80:
            d.text((m, 104), "0초", font=f, fill=SOFT, anchor="ls")
        if lx + hw < m + n - 90:
            d.text((m + n, 104), "60초", font=f, fill=SOFT, anchor="rs")
        d.text((lx, 108), lab, font=fb, fill=RED, anchor="ms")
        if 0 < p < 1:  # 끝을 따라가는 동그란 점
            hx = m + n * p
            d.ellipse([hx - 13, 3, hx + 13, 29], fill=RED)
        lay = fade(lay, 1 - q)
        fr.paste(lay, (int(x0 - m + off[0]), int(y - 14 - 46 * e_out(q) + off[1])), lay)


class Counter:  # 숫자가 올라가는 칸(어제 증시)
    def __init__(self, x, y, label, frm, to, fmt, chg, up, t0, t1):
        self.a = (x, y, label, frm, to, fmt, chg, up, t0, t1)

    def draw(self, fr, t, off=(0, 0)):
        x, y, label, frm, to, fmt, chg, up, t0, t1 = self.a
        if t < t0 or t >= t1 + 0.28:
            return
        p = e_out(clamp((t - t0) / 1.1))
        alpha = clamp((t - t0) / 0.25) * (1 - clamp((t - t1) / 0.28) if t >= t1 else 1)
        dy = -46 * e_out(clamp((t - t1) / 0.28)) if t >= t1 else 30 * (1 - e_out(clamp((t - t0) / 0.4)))
        lay = Image.new("RGBA", (MAXW, 212), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        d.rectangle([12, 12, MAXW - 1, 211], fill=INK)
        d.rectangle([0, 0, MAXW - 13, 199], fill=PAPER, outline=INK, width=5)
        d.text((36, 64), label, font=F("Bold", 44), fill=SOFT, anchor="ls")
        d.text((36, 168), fmt(frm + (to - frm) * p), font=F("Black", 92), fill=INK, anchor="ls")
        col = UP if up else DOWN
        arrow = "▲" if up else "▼"
        if p > 0.5:
            d.text((MAXW - 48, 166), f"{arrow} {chg}", font=F("Black", 66), fill=col, anchor="rs")
            d.text((MAXW - 48, 64), "올랐어요" if up else "내렸어요", font=F("ExtraBold", 42), fill=col, anchor="rs")
        lay = fade(lay, alpha)
        fr.paste(lay, (int(x + off[0]), int(y + dy + off[1])), lay)


def card(text, font, lh, border=INK, bg=PAPER, shadow=INK, pad=(44, 34), tab=None, maxw=MAXW, marks=True):
    """상자: 테두리 + 뒤로 밀린 그림자(옛 인쇄물 느낌). tab=상자 왼쪽 위 빨간 꼬리표."""
    timg, spans, _ = text_img(text, font, maxw - 2 * pad[0] - 16, INK, lh, marks=marks)
    tw, th = timg.size
    tab_h = 0
    if tab:
        tf = F("Black", 40)
        tab_w, tab_h = int(tf.getlength(tab)) + 48, 70
    bw = max(tw + 2 * pad[0], (tab_w + 40) if tab else 0)
    bh = th + 2 * pad[1] + (tab_h // 2 if tab else 0)
    top = tab_h // 2 if tab else 0
    base = Image.new("RGBA", (bw + 14, bh + top + 14), (0, 0, 0, 0))
    d = ImageDraw.Draw(base)
    d.rectangle([14, top + 14, bw + 13, top + bh + 13], fill=shadow)
    d.rectangle([0, top, bw - 1, top + bh - 1], fill=bg, outline=border, width=5)
    if tab:
        d.rectangle([28, 0, 28 + tab_w, tab_h], fill=border)
        d.text((28 + 24, tab_h / 2 + 14), tab, font=F("Black", 40), fill=PAPER, anchor="ls")
    ty = top + pad[1] + (tab_h // 2 if tab else 0)
    return base, (timg, (pad[0], ty)), spans


# ---------- 장면 만들기 ----------


def sents(s):
    return [p for p in re.split(r"(?<=[.!?])\s+", s.strip()) if p]


def picks(ed):
    """릴스 5개: [(라벨, 기사, 나한테는? 또는 None, 머리말)]. 기독교는 일반 시청자용이 아니라 뺀다.
    세 번째 칸은 예전엔 1면 '왜 중요해?'였지만(12/10 사용자: 릴스에선 뺌), 2026-12-11부터 기사의 'me'(💼 나한테는?)를 싣는다."""
    sec = {s["id"]: s for s in ed["sections"]}
    want = ed.get("reel") or [{"pick": p} for p in DEFAULT]
    out, seen = [], set()
    for w in want:
        p = w.get("pick", "")
        try:
            if p == "lead":
                L = ed["lead"]
                it = {"t": L["t"], "s": " ".join(sents(L["s"])[:2]), "src": L.get("src", "")}
                why = None  # 12/10 사용자: 릴스에선 1면도 '왜 중요해?' 빼기
            elif p == "good":
                it, why = ed["good"], None
            else:
                sid, i = p.split(".")
                if sid == "faith":
                    continue
                it = sec[sid]["items"][int(i)]
                why = (it.get("me") or "").strip() or None  # 💼 나한테는? (12/10 사용자 결정)
        except (KeyError, IndexError, ValueError):
            print(f"릴스 고르기 무시: {p}", file=sys.stderr)
            continue
        if p in seen:
            continue
        seen.add(p)
        out.append((LABEL[p.split(".")[0]], it, why, (w.get("hook") or "").strip()))
    for p in DEFAULT:  # 모자라면 기본 순서로 채움
        if len(out) >= 5:
            break
        if p not in seen:
            seen.add(p)
            if p == "lead":
                L = ed["lead"]
                out.append((LABEL["lead"], {"t": L["t"], "s": " ".join(sents(L["s"])[:2]), "src": L.get("src", "")},
                            None, ""))
            else:
                sid, i = p.split(".")
                it = sec[sid]["items"][int(i)]
                out.append((LABEL[sid], it, (it.get("me") or "").strip() or None, ""))
    return out[:5]


def build(ed, cps=CPS):
    d = date.fromisoformat(ed["date"])
    sel = picks(ed)
    els, groups = [], []  # groups: (시작, 끝) — 진행 막대
    hit = float(TJ["hit"])

    def snap(t):  # 박자에 맞춰 올림
        return hit + math.ceil((t - hit) / BEAT - 0.05) * BEAT

    # ---- 오프닝 ----
    # 12/10 사용자 결정(시안 A): '출근 전 1분, / 오늘 쓸모 있는 5가지'. 종이 바탕·가장 굵은 고딕, 빨강은 '1분'과 '5가지'만.
    # '1분'과 헷갈리지 않게 여기엔 '오분뉴스'를 쓰지 않는다(기사 화면 위쪽·끝 장면에는 나옴). 아래 60초 눈금이 차오른다.
    # 첫 프레임부터 글이 보이고, 1초 안에 다 자리 잡는다(인스타 표지가 1초 지점 화면).
    t_end = hit + 6 * BEAT  # 약 3초
    out_t = t_end - 0.28
    w = ed["weather"]
    cx, cr = 84, 960  # 제목 왼쪽·오른쪽 끝

    def cover(parts, kind, size, track=0):  # [(글, 색)] 한 줄. 돌려주는 그림의 글 밑선은 size*1.05
        f = F(kind, size)
        wide = sum(f.getlength(c) + track for t_, _ in parts for c in t_)
        im = Image.new("RGBA", (int(wide) + 60, int(size * 1.4)), (0, 0, 0, 0))
        d_, x_ = ImageDraw.Draw(im), 10.0
        for t_, col in parts:
            for ch in t_:
                d_.text((x_, size * 1.05), ch, font=f, fill=col, anchor="ls")
                x_ += f.getlength(ch) + track
        bb = im.getbbox()
        return im.crop((bb[0], 0, bb[2], im.height))

    def put(parts, kind, size, base, t0, anim, dur, x=cx, track=0, right=False):
        im = cover(parts, kind, size, track)
        els.append(El(im, x - (im.width if right else 0), int(base - size * 1.05), t0, anim, dur, t1=out_t))

    put([(f"{d.month}월 {d.day}일 {WD[d.weekday()]}요일", INK)], "Bold", 40, 470, -1, "fade", 0.4)
    put([(f"서울 {w['label']} {w['lo']}°/{w['hi']}°", SOFT)], "Medium", 40, 470, -1, "fade", 0.4, x=cr, right=True)
    els.append(Line(cx, cr, 504, 5, INK, -0.3, 0.9, out_t))
    # 제목: 글자가 차례로 올라오고 '1가지→5가지'로 굴러 1초 안에 자리 잡은 뒤, '1분'·'5가지'가 박자에 맞춰 한 번씩 커진다
    els.append(Rise("출근 전", 186, INK, cx - 12, 740, -0.3, out_t, -3))
    els.append(Rise("1분,", 186, RED, cx - 12 + F("Black", 186).getlength("출근 전 ") - 15, 740, -0.18, out_t, -3,
                    beats=(hit + 2 * BEAT,)))
    els.append(Rise("오늘 쓸모 있는", 146, INK, cx - 12, 944, -0.2, out_t, -3))
    els.append(Rise(f"{len(sel)}가지", 300, RED, cx - 18, 1270, -0.15, out_t, -6, roll=True, beats=(hit + 4 * BEAT,)))
    els.append(Ruler(cx, cr, 1336, 0.2, out_t - 0.25, out_t))
    groups.append((0, t_end))

    # ---- 위 머리띠(1면부터 끝 장면 전까지) ----
    head_t0 = t_end
    header = []
    hm = text_img("오분뉴스", F("serif", 54), 600, INK, 70, marks=False)[0]
    hd = text_img(f"{d.month}.{d.day} ({WD[d.weekday()]})", F("Bold", 36), 400, SOFT, 70, marks=False)[0]
    header.append(El(hm, X0, 168, head_t0, "fade", 0.3))
    header.append(El(hd, W - X0 - hd.width, 168, head_t0, "fade", 0.3))
    header.append(Line(X0, W - X0, 246, 6, INK, head_t0, 0.5))
    header.append(Line(X0, W - X0, 258, 2, INK, head_t0, 0.5))

    def news(t0, num, name, note, it, why=None, hook=""):
        """기사 장면 하나(num 예: '1/5'). 돌려주는 값: 끝나는 시각, 요소들."""
        out = []
        a_, b_ = num.split("/")
        ni = text_img(a_, F("serif", 170), 300, RED, 180, marks=False)[0]
        nsi = text_img("/" + b_, F("serif", 70), 200, SOFT, 90, marks=False)[0]
        nmi = text_img(name, F("Black", 64), 700, INK, 80, marks=False)[0]
        out.append(El(ni, X0 - 4, 290, t0, "slide", 0.6))
        out.append(El(nsi, X0 + ni.width + 2, 372, t0 + 0.1, "fade", 0.5))
        xn = X0 + ni.width + nsi.width + 34
        nb = Image.new("RGBA", (nmi.width + 44, 92), INK + (255,))
        nb.alpha_composite(text_img(name, F("Black", 64), 700, PAPER, 80, marks=False)[0], (22, 6))
        out.append(El(nb, xn, 356, t0 + 0.1, "slide_r", 0.6))
        if note:
            noi = text_img(note, F("Bold", 40), 700, SOFT, 52, marks=False)[0]
            out.append(El(noi, xn, 456, t0 + 0.3, "fade", 0.35))
        out.append(Line(X0, W - X0, 490, 6, INK, t0 + 0.15, 0.7))
        y = 530
        # 12/10 사용자 요청: 머리말·제목·설명이 기다림 없이 한꺼번에(1초 안에 차례로, 움직임은 느긋하게) 나온다.
        # 장면 길이 = 글이 나오는 0.7초 + 화면 글 전체 글자 수 / cps + REST, 그다음 박자에 맞춰 올림.
        if hook:  # 머리말(빨간 작은 글씨, 기사 요약에 있는 사실만)
            hki = text_img(hook, F("Black", 56), MAXW, RED, 72, marks=False)[0]
            out.append(El(hki, X0, y, t0 + 0.25, "up", 0.55))
            y += hki.height + 14
        # '나한테는?'이 있으면 제목·요약·나한테는? 이 한 화면에 함께 들어갈 때까지 글자를 조금씩 줄인다(12/10 사용자)
        body = it["s"].strip()
        y0, k = y, 1.0
        while True:
            ts, tlh = int(108 * k), int(146 * k)
            bs, blh = (64, 94) if chars(body) <= 75 else (58, 86)
            hl, _, nl = text_img(it["t"], F("serif", ts), MAXW, INK, tlh, marks=False)
            base, ti, spans = card(body, F("Bold", int(bs * k)), int(blh * k))
            yb = y0 + tlh * nl + int(44 * k)
            yw = yb + base.height + (64 if it.get("src") else 30)
            if not why:
                break
            wk = min(1.0, k + 0.04)
            wbase, wti, _ = card(why, F("Bold", int(60 * wk)), int(88 * wk), border=RED, bg=(0xFF, 0xF4, 0xEE), shadow=RED,
                                 tab="나한테는?", marks=False)
            if yw + wbase.height <= 1580 or k < 0.67:
                break
            k -= 0.03
        for i in range(nl):
            li = hl.crop((0, i * tlh, hl.width, (i + 1) * tlh))
            out.append(El(li, X0, y0 + i * tlh, t0 + 0.35 + i * 0.12, "wipe", 0.6))
        tb = t0 + 0.7
        out.append(El(ti, X0, yb, tb, "pop", 0.6, base=base, spans=spans, mark_t=tb + 0.8))
        src = it.get("src", "")
        if src:
            si = text_img(f"출처 {src}", F("Bold", 34), 600, SOFT, 48, marks=False)[0]
            out.append(El(si, W - X0 - si.width, yb + base.height + 8, tb + 0.4, "fade", 0.5))
        if why:
            out.append(El(wti, X0, yw, tb + 0.25, "pop", 0.6, base=wbase))
        # 읽는 시간 = 화면 글 전체 글자 수 / CPS
        t = tb + (chars(hook) + chars(it["t"]) + chars(body) + chars(why or "")) / cps + REST
        # 기사 부분(제목 아래)을 남는 자리의 30%만큼 내려 화면 가운데 쪽으로
        bottom = 0
        for e in out:
            if isinstance(e, El) and e.y >= 520 and e.t1 is None:
                hh = (e.base.height if e.base is not None else e.img.height)
                bottom = max(bottom, e.y + hh)
        shift = int(max(0, 1560 - bottom) * 0.3)
        for e in out:
            if isinstance(e, El) and e.y >= 520:
                e.y += shift
        return t, out

    def finish(t0, t, out):
        t = snap(t)
        for e in out:
            if isinstance(e, El) and e.t1 is None:
                e.t1 = t - 0.28
            if isinstance(e, Line):
                a = list(e.a)
                a[7] = t - 0.28
                e.a = tuple(a)
        els.extend(out)
        groups.append((t0, t))
        return t

    t = head_t0
    for k, (name, it, why, hook) in enumerate(sel):
        te, out = news(t, f"{k + 1}/{len(sel)}", name, "", it, why, hook)
        t = finish(t, te, out)

    # ---- 끝 장면 ----
    end0 = t
    for e in header:
        if isinstance(e, El):
            e.t1 = end0 - 0.28
        else:
            a = list(e.a)
            a[7] = end0 - 0.28
            e.a = tuple(a)
    els.extend(header)
    total = 1 + sum(len(s["items"]) for s in ed["sections"]) + (1 if ed.get("good") else 0)
    rest = total - len(sel)
    l1 = text_img(f"나머지 {rest}개 소식은", F("Black", 90), MAXW, INK, 118, marks=False)[0]
    l2 = text_img("프로필 링크에서", F("Black", 116), MAXW, INK, 150, marks=False)[0]
    l2b = Image.new("RGBA", (l2.width + 30, l2.height), (0, 0, 0, 0))
    ImageDraw.Draw(l2b).rectangle([0, 76, l2.width + 29, 140], fill=MARK)
    l2b.alpha_composite(l2, (15, 0))
    els.append(El(l1, (W - l1.width) // 2, 470, end0, "up", 0.4))
    els.append(El(l2b, (W - l2b.width) // 2, 590, end0 + 0.25, "pop", 0.45))
    sting = end0 + 2 * BEAT
    e0 = Image.open(HERE.parent / "reel" / "emblem.png").convert("RGBA").resize((280, 280), Image.LANCZOS)
    emb = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
    m = Image.new("L", (280, 280), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, 279, 279], 48, fill=255)
    emb.paste(e0, (10, 10), m)
    ImageDraw.Draw(emb).rounded_rectangle([6, 6, 293, 293], 52, outline=INK, width=6)
    els.append(El(emb, (W - 300) // 2, 830, sting - 0.1, "stamp", 0.2))
    l3 = text_img("매일 아침 7시, 알림으로 받아 보세요", F("ExtraBold", 54), MAXW, SOFT, 76, marks=False)[0]
    els.append(El(l3, (W - l3.width) // 2, 1180, sting + 0.35, "up", 0.45))
    # 아래 왼쪽 계정 이름 쪽을 가리키는 화살표
    arr = Image.new("RGBA", (120, 170), (0, 0, 0, 0))
    ad = ImageDraw.Draw(arr)
    ad.rectangle([48, 0, 72, 120], fill=RED)
    ad.polygon([(10, 110), (110, 110), (60, 168)], fill=RED)
    els.append(El(arr, 130, 1320, sting + 0.7, "up", 0.4))
    with wave.open(str(THEME_WAV)) as wf:  # 곡이 끝나는 곳 + 조금
        tail = wf.getnframes() / wf.getframerate() - float(TJ["sting"])
    end_t = sting + min(5.2, tail + 0.4)
    groups.append((end0, end_t))
    return els, groups, end0, sting, end_t


def market(t0, m):
    """어제 증시: 숫자가 전날 값에서 오늘 값으로 올라간다(쉬운 말, 투자 권유 없음)."""
    out = []
    ni = text_img("02", F("serif", 150), 300, RED, 170, marks=False)[0]
    asof = date.fromisoformat(m["asof"])
    nmi = text_img("어제 증시", F("Black", 80), 700, INK, 96, marks=False)[0]
    noi = text_img(f"{asof.month}월 {asof.day}일 마감", F("Bold", 40), 700, SOFT, 52, marks=False)[0]
    out.append(El(ni, X0 - 4, 300, t0, "slide", 0.4))
    out.append(El(nmi, X0 + ni.width + 28, 314, t0 + 0.08, "slide_r", 0.4))
    out.append(El(noi, X0 + ni.width + 30, 410, t0 + 0.3, "fade", 0.35))
    out.append(Line(X0, W - X0, 490, 6, INK, t0 + 0.15, 0.5))
    rows = []
    for k, it in enumerate(m["items"][:3]):
        v = float(re.sub(r"[^\d.]", "", it["v"]))
        unit = "원" if it["v"].endswith("원") else ""
        dec = len(it["v"].split(".")[1].rstrip("원")) if "." in it["v"] else 0
        cm = re.match(r"([+-])([\d.,]+)(%?)", it["chg"].replace("원", ""))
        sign, mag, pct = cm.group(1), float(cm.group(2).replace(",", "")), cm.group(3)
        prev = v / (1 + (mag if sign == "+" else -mag) / 100) if pct else v - (mag if sign == "+" else -mag)
        fmt = (lambda dec, unit: (lambda x: f"{x:,.{dec}f}{unit}"))(dec, unit)
        chg = it["chg"].lstrip("+-")
        rows.append((it["k"], prev, v, fmt, chg, sign == "+"))
    y = 540
    t = t0 + 0.45
    cs = []
    for k, r in enumerate(rows):
        cs.append([X0, y + k * 236, r, t + k * 0.35])
    t_say = t + len(rows) * 0.35 + 1.4
    say = m.get("say", "")
    base, ti, _ = card(say, F("Bold", 54), 80, marks=False) if say else (None, None, None)
    t_end = t_say + (0.45 + chars(say) / CPS + 0.6 if say else 1.5)
    t_end = from_main_snap(t_end)
    for x, yy, r, tt in cs:
        out.append(Counter(x, yy, r[0], r[1], r[2], r[3], r[4], r[5], tt, t_end - 0.28))
    if say:
        out.append(El(ti, X0, 540 + len(rows) * 236 + 24, t_say, "pop", base=base, t1=t_end - 0.28))
    for e in out:
        if isinstance(e, El) and e.t1 is None:
            e.t1 = t_end - 0.28
        if isinstance(e, Line):
            a = list(e.a)
            a[7] = t_end - 0.28
            e.a = tuple(a)
    _ELS.extend(out)
    _GROUPS.append((t0, t_end))
    return t_end


_ELS, _GROUPS = [], []
_HIT = None


def from_main_snap(t):
    return _HIT + math.ceil((t - _HIT) / BEAT - 0.05) * BEAT


# ---------- 음악 ----------
def load_wav(p):
    with wave.open(str(p)) as wf:
        r, ch, n = wf.getframerate(), wf.getnchannels(), wf.getnframes()
        a = np.frombuffer(wf.readframes(n), dtype=np.int16).astype(np.float32) / 32768
    if ch == 2:
        a = a.reshape(-1, 2).mean(1)
    return a, r


def music(end0, sting_at, end_t, path):
    tj = TJ
    a, r = load_wav(THEME_WAV)
    b0, b1 = tj["bed"]
    S = int(sting_at * r)
    need = int(sting_at * r) + int(0.4 * r)
    out = a[: int(b1 * r)].copy()
    xf = int(0.4 * r)
    while len(out) < need:  # 잔잔한 구간을 박 어긋남 없이 이어 붙임(겹치는 0.4초는 시작점 앞에서)
        chunk = a[int(b0 * r) - xf: int(b1 * r)]
        ramp = np.linspace(0, 1, xf)
        out[-xf:] = out[-xf:] * (1 - ramp) + chunk[:xf] * ramp
        out = np.concatenate([out, chunk[xf:]])
    out = out[:need]
    fo = int(0.35 * r)  # 마무리 화음 앞에서 반주를 빠르게 줄임
    out[S - int(0.05 * r):] *= np.linspace(1, 0, len(out) - S + int(0.05 * r)).clip(0) ** 2
    st = a[int((tj["sting"] - 0.03) * r):]
    total = int(end_t * r)
    res = np.zeros(max(total, S + len(st)), np.float32)
    res[: len(out)] += out
    res[S - int(0.03 * r): S - int(0.03 * r) + len(st)] += st
    res = res[:total]
    # 크기 고르게: 0.1초마다 RMS → 목표(오프닝·마무리 -15dB, 반주 -20dB)에 맞춰 천천히
    hop = int(0.1 * r)
    n = len(res) // hop + 1
    rms = np.array([np.sqrt(np.mean(res[i * hop:(i + 1) * hop] ** 2) + 1e-9) for i in range(n)])
    rms = np.convolve(rms, np.ones(7) / 7, mode="same")
    tt = np.arange(n) * 0.1
    tgt = np.where((tt < b0) | (tt >= sting_at - 0.1), -12.0, -13.0)  # 목소리가 없어 음악이 주인공(크기 고르게)
    g = np.clip(tgt - 20 * np.log10(rms + 1e-9), -14, 8)
    g = np.convolve(g, np.ones(9) / 9, mode="same")
    gain = 10 ** (np.interp(np.arange(len(res)) / r, tt, g) / 20)
    res *= gain
    res[-int(1.2 * r):] *= np.linspace(1, 0, int(1.2 * r))
    pk = np.max(np.abs(res))
    res *= 0.89 / pk  # 꼭대기를 0.89에 맞춤(목소리 없는 릴스라 약 -14 LUFS, 인스타 보통 크기)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(r)
        wf.writeframes((res * 32767).astype(np.int16).tobytes())


# ---------- 영상 ----------
def ffmpeg_exe():
    p = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if p:
        return p
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def paper_bg():
    rng = np.random.default_rng(9)
    base = np.empty((H, W, 3), np.float32)
    base[:] = BG
    noise = rng.normal(0, 5, (H, W, 1)).astype(np.float32)
    yy = np.linspace(-1, 1, H)[:, None, None]
    xx = np.linspace(-1, 1, W)[None, :, None]
    vign = -10 * (xx ** 2 + yy ** 2)
    return Image.fromarray(np.clip(base + noise + vign, 0, 255).astype(np.uint8))


def render(ed, out_mp4):
    global _HIT
    _HIT = float(TJ["hit"])
    cps = CPS  # 첫 화면에 '1분'을 내걸었으니, 글이 많은 날엔 읽는 속도를 조금씩 올려 60초 안팎으로(최대 12글자/초)
    while True:
        els, groups, end0, sting_at, end_t = build(ed, cps)
        if end_t <= MAX_SEC or cps >= max(CPS, 12):
            break
        cps += 0.25
    print(f"읽는 속도 {cps:g}글자/초, 길이 {end_t:.1f}초" + ("" if end_t <= MAX_SEC else f" — {MAX_SEC:g}초를 넘어요"))
    els = els + _ELS
    groups = sorted(groups + _GROUPS)
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    wav = out_mp4.with_suffix(".wav")
    music(end0, sting_at, end_t, wav)
    bg = paper_bg()
    cmd = [ffmpeg_exe(), "-v", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(wav), "-map", "0:v", "-map", "1:a",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M",
           "-profile:v", "high", "-pix_fmt", "yuv420p", "-g", str(FPS * 2), "-r", str(FPS),
           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",  # 인스타 보통 크기(-14 LUFS), 꼭대기 -1.5dB
           "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
           "-shortest", "-movflags", "+faststart", str(out_mp4)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    n = int(end_t * FPS)
    snaps = [float(s) for s in os.environ.get("MOTION_SNAPS", "").split(",") if s]
    gap, bx0 = 8.0, 60.0
    bar_w = (W - 2 * bx0 - gap * (len(groups) - 1)) / len(groups)
    for f in range(n):
        t = f / FPS
        fr = bg.copy()
        off = (0, 0)
        for e in els:
            e.draw(fr, t, off)
        d = ImageDraw.Draw(fr)  # 진행 막대(맨 위)
        for j, (a, b) in enumerate(groups):
            x = bx0 + j * (bar_w + gap)
            d.rectangle([x, 22, x + bar_w, 29], fill=(0xC9, 0xBF, 0xAA))
            pr = clamp((t - a) / (b - a))
            if pr > 0:
                d.rectangle([x, 22, x + bar_w * pr, 29], fill=RED)
        p.stdin.write(fr.tobytes())
        for s in snaps:
            if abs(t - s) < 0.5 / FPS:
                fr.save(out_mp4.parent / f"snap_{s:05.1f}.png")
    p.stdin.close()
    if p.wait() != 0:
        sys.exit("ffmpeg 실패")
    print(f"영상 저장: {out_mp4}  {end_t:.1f}초, 장면 {len(groups)}개")
    for a, b in groups:
        print(f"  {a:5.1f} ~ {b:5.1f}초")


if __name__ == "__main__":
    ed = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    render(ed, sys.argv[2] if len(sys.argv) > 2 else HERE / "out" / f"motion_{ed['date']}.mp4")
