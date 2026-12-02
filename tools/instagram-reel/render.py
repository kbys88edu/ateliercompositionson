"""Instagram reel draft for Atelier Composition Son — Advanced lessons.

Swiss-poster typography over grayscale photographs. Renders 1080x1920 @ 30fps
by drawing frames with Pillow and piping them to ffmpeg.
"""
import random
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageEnhance

W, H, FPS = 1080, 1920, 30
PAPER = (231, 228, 222)
INK = (17, 17, 17)
import os
HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.environ.get("ACS_IMAGES", os.path.join(HERE, "..", "..", "images")) + "/"
FONT_DIR = os.environ.get("ACS_INTER_DIR", "/usr/share/fonts/opentype/inter/")
JP = os.environ.get("ACS_JP_FONT", "/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf")
OUT = sys.argv[1] if len(sys.argv) > 1 else "reel.mp4"
ONLY = float(sys.argv[2]) if len(sys.argv) > 2 else None  # render a single time (s) as PNG


def font(weight, size):
    return ImageFont.truetype(f"{FONT_DIR}InterDisplay-{weight}.otf", size)


def jp(size):
    return ImageFont.truetype(JP, size)


BLACK = {s: font("Black", s) for s in (120, 150, 200, 230, 260, 300, 330)}
MED = {s: font("Medium", s) for s in (22, 26, 30, 34, 40)}
JPF = {s: jp(s) for s in (26, 30, 34, 40, 46, 52)}


def ease(x):
    """Appear-only timing: an element is absent, then fully present (no easing)."""
    return 1.0 if x > 0 else 0.0


def word(d, xy, text, f, fill=INK, track=-0.055):
    """Draw text with tight tracking (Swiss display setting)."""
    x, y = xy
    size = f.size
    for ch in text:
        d.text((x, y), ch, font=f, fill=fill)
        x += f.getlength(ch) + track * size
    return x


def word_width(text, f, track=-0.055):
    return sum(f.getlength(c) for c in text) + track * f.size * (len(text) - 1)


def photo(name, size, focus=(0.5, 0.5), contrast=1.25, bright=1.0):
    im = Image.open(IMG + name).convert("L")
    im = ImageOps.fit(im, size, method=Image.LANCZOS, centering=focus)
    im = ImageEnhance.Contrast(im).enhance(contrast)
    im = ImageEnhance.Brightness(im).enhance(bright)
    return im.convert("RGB")


def zoomed(im, scale):
    """Zoom disabled: images are shown at a fixed size."""
    return im
    w, h = im.size
    nw, nh = int(w * scale), int(h * scale)
    big = im.resize((nw, nh), Image.LANCZOS)
    l, t = (nw - w) // 2, (nh - h) // 2
    return big.crop((l, t, l + w, t + h))


def paper():
    return Image.new("RGB", (W, H), PAPER)


def rules(d, ys, color=(17, 17, 17), width=2):
    for y in ys:
        d.line([(40, y), (W - 40, y)], fill=color, width=width)


def small(d, xy, text, size=26, fill=INK, jpfont=False):
    """Small text removed from the design (display type only)."""
    return


# ---------------------------------------------------------------- assets
P_DESK = photo("home-3.jpg", (1000, 760), focus=(0.55, 0.75))
P_WORK = photo("hero-atelier-documentary.webp", (W, H), focus=(0.6, 0.5))
P_PERF = photo("module5-vr-performance-documentation.jpeg", (W, H), focus=(0.5, 0.55), bright=0.9)
P_LIVE = photo("home-2.jpg", (1000, 760), focus=(0.5, 0.85))
P_STUDIO = photo("hero-atelier-performance.webp", (W, H), focus=(0.45, 0.5))

rng = np.random.default_rng(7)
GRAIN = [rng.normal(0, 11, (H, W, 1)).astype(np.float32) for _ in range(6)]


def grain(im, i):
    a = np.asarray(im, dtype=np.float32) + GRAIN[i % len(GRAIN)]
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


# ---------------------------------------------------------------- scenes
def s_title(t):
    """com / po / si / tion — stacked display type, lines slide in."""
    im = paper()
    d = ImageDraw.Draw(im)
    small(d, (60, 70), "atelier composition son", 30)
    small(d, (60, 106), "advanced lessons — online", 26, fill=(80, 80, 80))
    small(d, (W - 160, 70), "(01)", 30)
    lines = ["com", "po", "si", "tion"]
    xs = [60, 300, 560, 60]
    f = BLACK[330]
    for i, (txt, x) in enumerate(zip(lines, xs)):
        p = ease((t - 0.15 - i * 0.28) / 0.45)
        if p <= 0:
            continue
        y = 190 + i * 272 + int((1 - p) * 60)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        word(ImageDraw.Draw(layer), (x, y), txt, f, fill=INK + (int(255 * p),))
        im.paste(layer, (0, 0), layer)
    if t > 1.5:
        d.rectangle([760, 1255, 815, 1310], fill=INK)  # the dot
    # photo slides up from bottom
    p = ease((t - 1.7) / 0.9)
    if p > 0:
        ph = zoomed(P_LIVE, 1.0 + 0.04 * t)
        y = int(H - p * 500)
        im.paste(ph, (40, y))
        if p > 0.95:
            small(d, (W - 370, 1372), "score · session · sound", 26)
    return im


def s_grid(t):
    """Photo revealed tile by tile; two tiles carry the word 'lis / ten'."""
    im = paper()
    d = ImageDraw.Draw(im)
    cols, rows = 3, 5
    tw, th = W // cols, H // rows
    random.seed(3)
    order = list(range(cols * rows))
    random.shuffle(order)
    letters = {4: "lis", 7: "ten"}
    base = zoomed(P_WORK, 1.03 + 0.02 * t)
    for k, idx in enumerate(order):
        if ease((t - k * 0.07) / 0.25) <= 0:
            continue
        c, r = idx % cols, idx // cols
        box = (c * tw, r * th, (c + 1) * tw, (r + 1) * th)
        if idx in letters:
            d.rectangle(box, fill=(246, 245, 242))
            word(d, (box[0] + 18, box[1] + 60), letters[idx], BLACK[230])
        else:
            im.paste(base.crop(box), box[:2])
    for c in range(1, cols):
        d.line([(c * tw, 0), (c * tw, H)], fill=PAPER, width=3)
    for r in range(1, rows):
        d.line([(0, r * th), (W, r * th)], fill=PAPER, width=3)
    if t > 1.4:
        d.rectangle([0, H - 150, W, H], fill=PAPER)
        small(d, (60, H - 120), "(02)  聴く — 作品の中で起きていることを、聴き分ける。", 34, jpfont=True)
    return im


def s_rules(t):
    """Ruled-paper poster: write / and / rewrite, with a photo below."""
    im = paper()
    d = ImageDraw.Draw(im)
    ys = [330, 560, 790, 1020]
    rules(d, ys, width=2)
    d.line([(40, 120), (40, 1020)], fill=INK, width=2)
    d.line([(W - 40, 120), (W - 40, 1020)], fill=INK, width=2)
    small(d, (60, 140), "before the word", 26)
    small(d, (60, 172), "“rewrite”", 26)
    rows = [("write", 230, "(03)"), ("and", 560, "(04)"), ("rewrite.", 60, "(05)")]
    num_x = [W - 150, 60, W - 150]
    for i, (txt, x, num) in enumerate(rows):
        p = ease((t - 0.1 - i * 0.35) / 0.4)
        if p <= 0:
            continue
        y = ys[i] - 225 + int((1 - p) * 30)
        word(d, (x, y), txt, BLACK[260])
        small(d, (num_x[i], ys[i] - 60), num, 26)
    small(d, (60, 1040), "2026 — today", 26)
    small(d, (W - 330, 1040), "thoughts through scores", 26)
    p = ease((t - 0.9) / 0.8)
    if p > 0:
        ph = zoomed(P_DESK, 1.08 - 0.03 * t).resize((1000, 760))
        mask = Image.new("L", ph.size, int(255 * p))
        im.paste(ph, (40, 1110), mask)
    return im


def s_list(t):
    """advanced — numbered contents on rules, Japanese details."""
    im = paper()
    d = ImageDraw.Draw(im)
    word(d, (50, 150), "advan", BLACK[300])
    word(d, (330, 410), "ced", BLACK[300])
    d.rectangle([900, 640, 950, 690], fill=INK)
    items = [
        ("(01)", "作品添削・ポートフォリオ"),
        ("(02)", "和声・対位法・楽曲分析"),
        ("(03)", "電子音響・Max/MSP"),
        ("(04)", "受験・海外音楽院への準備"),
        ("(05)", "AIと作曲 — 技術との向き合い方"),
    ]
    y0 = 860
    for i, (num, txt) in enumerate(items):
        p = ease((t - 0.3 - i * 0.3) / 0.35)
        y = y0 + i * 170
        if p <= 0:
            continue
        d.line([(40, y), (W - 40, y)], fill=INK, width=2)
        small(d, (60, y + 24), num, 30)
    d.line([(40, y0 + 5 * 170), (W - 40, y0 + 5 * 170)], fill=INK, width=2)
    small(d, (60, H - 130), "上級・専門レベルの個人レッスン", 30, jpfont=True)
    return im


def s_sound(t):
    """Full-bleed performance photo with white 'sou / nd' and credentials."""
    base = zoomed(P_PERF, 1.02 + 0.035 * t)
    im = base.copy()
    d = ImageDraw.Draw(im)
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 70))
    im.paste(shade, (0, 0), shade)
    d = ImageDraw.Draw(im)
    p = ease((t - 0.2) / 0.5)
    white = (245, 244, 240)
    if p > 0:
        word(d, (60, 1050 + int((1 - p) * 40)), "sou", BLACK[330], fill=white)
        word(d, (330, 1330 + int((1 - p) * 40)), "nd", BLACK[330], fill=white)
    if t > 0.9:
        small(d, (60, 1745), "Haute école de musique de Genève", 30, fill=white)
        small(d, (60, 1785), "IRCAM — Cursus de composition", 30, fill=white)
        small(d, (60, 1825), "Le Fresnoy · Klangforum Wien", 30, fill=white)
    small(d, (W - 160, 80), "(06)", 30, fill=white)
    return im


def s_cta(t):
    """start / here. — offer and call to action."""
    im = paper()
    d = ImageDraw.Draw(im)
    p1 = ease((t - 0.1) / 0.45)
    p2 = ease((t - 0.4) / 0.45)
    if p1 > 0:
        word(d, (50, 180 + int((1 - p1) * 50)), "start", BLACK[330])
    if p2 > 0:
        word(d, (330, 470 + int((1 - p2) * 50)), "here.", BLACK[330])
    rules(d, [880, 1040, 1200, 1360])
    rows = [
        ("Advanced 単発", "8,000円 / 60分"),
        ("Advanced 月謝", "月2回から・応相談"),
        ("無料相談", "30分 / オンライン"),
    ]
    small(d, (60, H - 170), "Atelier Composition Son", 34)
    small(d, (60, H - 120), "ateliercompositionson.com", 30, fill=(80, 80, 80))
    small(d, (W - 160, H - 170), "(07)", 30)
    return im


SCENES = [(s_title, 3.6), (s_grid, 4.0), (s_rules, 4.0), (s_list, 4.2), (s_sound, 4.0), (s_cta, 4.6)]
TOTAL = sum(d for _, d in SCENES)


def frame_at(T):
    acc = 0.0
    for fn, dur in SCENES:
        if T < acc + dur:
            return fn(T - acc)
        acc += dur
    return SCENES[-1][0](SCENES[-1][1])


def main():
    if ONLY is not None:
        grain(frame_at(ONLY), 0).save(OUT)
        return
    n = int(TOTAL * FPS)
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-shortest", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", OUT,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n):
        proc.stdin.write(grain(frame_at(i / FPS), i).tobytes())
    proc.stdin.close()
    proc.wait()
    print("frames", n, "duration", TOTAL)


if __name__ == "__main__":
    main()
