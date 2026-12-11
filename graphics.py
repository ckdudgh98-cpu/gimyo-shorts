"""해설 그래픽 애니메이션 (가운데 16:9 장면 자리에 들어감)

컷에 "graphic"을 넣으면 사진 대신 움직이는 그래픽이 나옵니다.
  {"type": "counter",  "to": -30, "suffix": "°C", "label": "그날 밤 기온(추정)"}
  {"type": "distance", "from": "텐트", "to": "삼나무", "value": "1.5km"}
  {"type": "timeline", "items": [["2월 1일", "텐트 사건"], ["2월 26일", "텐트 발견"]]}
  {"type": "people",   "total": 10, "highlight": 1, "label": "10명 중 생존 1명"}
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageEnhance, ImageFont

GW, GH, FPS = 1080, 608, 30
RED = (230, 30, 30)
WHITE = (245, 245, 245)
GREY = (120, 125, 135)


def ease(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def _font(path, size):
    return ImageFont.truetype(path, size)


def _base(bg_img):
    if bg_img:
        b = Image.open(bg_img).convert("RGB").resize((GW, GH)).filter(ImageFilter.GaussianBlur(18))
        return ImageEnhance.Brightness(b).enhance(0.28)
    return Image.new("RGB", (GW, GH), (12, 16, 24))


def _center(d, y, text, font, fill, stroke=0):
    w = d.textlength(text, font=font)
    d.text(((GW - w) / 2, y), text, font=font, fill=fill, stroke_width=stroke, stroke_fill="black")


def frame_counter(base, t, g, fb, fs):
    im = base.copy()
    d = ImageDraw.Draw(im)
    p = ease(t / 1.4)
    start, end = float(g.get("from", 0)), float(g["to"])
    val = start + (end - start) * p
    txt = f"{round(val):d}{g.get('suffix', '')}"
    color = RED if end < 0 else WHITE
    _center(d, 60, g.get("label", ""), _font(fs.path, 56), (210, 215, 225))
    size = int(230 + 20 * math.sin(min(1, t / 1.4) * math.pi))  # 숫자가 커졌다 작아짐
    _center(d, 170, txt, _font(fb, size), color, stroke=6)
    return im


def frame_distance(base, t, g, fb, fs):
    im = base.copy()
    d = ImageDraw.Draw(im)
    x1, x2, y = 170, 910, 330
    p = ease((t - 0.2) / 1.6)
    # 출발점 / 도착점 아이콘
    d.ellipse([x1 - 34, y - 34, x1 + 34, y + 34], fill=WHITE)
    d.polygon([(x1, y - 22), (x1 - 22, y + 16), (x1 + 22, y + 16)], fill=(20, 25, 35))  # 텐트 모양
    a = 1 if p >= 1 else 0.35
    d.ellipse([x2 - 34, y - 34, x2 + 34, y + 34], fill=tuple(int(c * a) for c in WHITE))
    d.polygon([(x2, y - 26), (x2 - 18, y + 8), (x2 + 18, y + 8)], fill=(20, 60, 35))  # 나무 모양
    d.rectangle([x2 - 4, y + 8, x2 + 4, y + 20], fill=(60, 40, 25))
    # 점선이 그려지며 이동 + 발자국 점
    cur = x1 + 40 + (x2 - x1 - 80) * p
    x = x1 + 40
    while x < cur:
        d.line([x, y, min(x + 18, cur), y], fill=RED, width=7)
        x += 32
    if 0 < p < 1:
        d.ellipse([cur - 12, y - 12, cur + 12, y + 12], fill=RED)
    lf = _font(fs.path, 58)
    d.text((x1 - d.textlength(g.get("from", ""), font=lf) / 2, y + 50), g.get("from", ""), font=lf, fill=WHITE)
    d.text((x2 - d.textlength(g.get("to", ""), font=lf) / 2, y + 50), g.get("to", ""), font=lf, fill=WHITE)
    if t > 1.6:  # 거리 숫자 팡 하고 등장
        q = ease((t - 1.6) / 0.4)
        f = _font(fb, int(60 + 70 * q))
        _center(d, 150 - 40 * q, g.get("value", ""), f, RED, stroke=5)
    return im


def frame_timeline(base, t, g, fb, fs):
    im = base.copy()
    d = ImageDraw.Draw(im)
    items = g["items"]
    n = len(items)
    x0, x1, y = 150, 930, 270
    p = ease(t / (0.6 * n + 0.3))
    d.line([x0, y, x0 + (x1 - x0) * p, y], fill=GREY, width=6)
    df, tf = _font(fb, 62), _font(fs.path, 46)
    for i, (date, text) in enumerate(items):
        x = x0 + (x1 - x0) * (i / max(1, n - 1))
        appear = ease((t - 0.25 - 0.6 * i) / 0.35)
        if appear <= 0:
            continue
        last = i == n - 1
        col = RED if last else WHITE
        r = int(16 * appear) + 2
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)
        dy = int(20 * (1 - appear))
        w = d.textlength(date, font=df)
        d.text((x - w / 2, y - 110 - dy), date, font=df, fill=col)
        for k, line in enumerate(text.split("\n")):
            w = d.textlength(line, font=tf)
            d.text((x - w / 2, y + 40 + dy + k * 56), line, font=tf, fill=(215, 220, 228))
    return im


def frame_people(base, t, g, fb, fs):
    im = base.copy()
    d = ImageDraw.Draw(im)
    n, hl = int(g.get("total", 9)), int(g.get("highlight", 0))
    gap = min(96, (GW - 120) // n)
    sx = (GW - gap * (n - 1)) / 2
    y = 250
    fade = ease((t - 1.0) / 0.8)  # 1초 뒤 나머지는 회색으로
    for i in range(n):
        appear = ease((t - 0.08 * i) / 0.3)
        if appear <= 0:
            continue
        x = sx + gap * i
        keep = i >= n - hl
        if keep:
            col = WHITE
        else:
            col = tuple(int(WHITE[c] + (60 - WHITE[c]) * fade) for c in range(3))
        s = 0.6 + 0.4 * appear
        d.ellipse([x - 20 * s, y - 70 * s, x + 20 * s, y - 30 * s], fill=col)
        d.rounded_rectangle([x - 30 * s, y - 24 * s, x + 30 * s, y + 60 * s], radius=int(22 * s), fill=col)
        if keep and fade > 0:
            d.ellipse([x - 48, y - 92, x + 48, y + 80], outline=RED, width=int(2 + 4 * fade))
    if t > 1.2:
        q = ease((t - 1.2) / 0.4)
        _center(d, 410 + int(20 * (1 - q)), g.get("label", ""), _font(fb, 76), RED if q > 0.5 else WHITE, stroke=4)
    return im


RENDER = {"counter": frame_counter, "distance": frame_distance, "timeline": frame_timeline, "people": frame_people}


def render_graphic(g, dur, out_dir, font_black, font_bold, bg_img=None):
    """그래픽을 PNG 연속 이미지로 그림. 첫 장(배경 블러용)과 프레임 패턴을 돌려줌."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = _base(bg_img)
    fs = _font(font_bold, 48)
    fn = RENDER[g["type"]]
    frames = int(dur * FPS) + 2
    for k in range(frames):
        fn(base, k / FPS, g, font_black, fs).save(out_dir / f"f_{k:04d}.png")
    return out_dir / "f_%04d.png", out_dir / f"f_{frames - 1:04d}.png"


def render_snow(out_dir, seconds=4, w=GW, h=GH, n=140, seed=7):
    """끝과 처음이 이어지는 눈 내리는 투명 레이어 (반복 재생용)"""
    import random
    random.seed(seed)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = seconds * FPS
    flakes = []
    for _ in range(n):
        loops = random.choice([1, 2, 3])          # 한 바퀴 도는 횟수 -> 낙하 속도
        flakes.append((random.uniform(0, w), random.uniform(0, h), loops,
                       random.uniform(1.5, 4.5), random.uniform(0, 6.28), random.randint(110, 230)))
    for k in range(frames):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        ph = k / frames
        for x, y, loops, r, sp, a in flakes:
            yy = (y + h * loops * ph) % h
            xx = x + 14 * math.sin(2 * math.pi * loops * ph + sp)
            d.ellipse([xx - r, yy - r, xx + r, yy + r], fill=(255, 255, 255, a))
        im.save(out_dir / f"s_{k:04d}.png")
    return out_dir / "s_%04d.png"
