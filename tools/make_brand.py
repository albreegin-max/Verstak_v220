"""Рисует фирменные картинки «Верстака»: иконка (assets/Verstak.ico/.png) и заставка (assets/splash.png). Запуск: python tools/make_brand.py"""
import math
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(HERE, "assets")
GREEN = (139, 224, 74)
BG = (20, 22, 28)


def font(size, bold=True):
    for p in ("C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def mark(d, x, y, s, color=GREEN):
    """Знак «Верстака»: буква В из двух деталей на листе + красная линия реза. Рисуется в квадрате со стороной s с углом (x, y)."""
    k = s / 106.0
    r = lambda a, b, c, e, rad=5: d.rounded_rectangle([x + a * k, y + b * k, x + c * k, y + e * k], radius=rad * k, fill=color)
    r(14, 8, 34, 92, 6)                      # стойка
    r(24, 8, 78, 46, 12)                     # верхняя «деталь»
    r(24, 52, 86, 92, 12)                    # нижняя «деталь»
    hole = BG + (255,)
    d.rounded_rectangle([x + 40 * k, y + 20 * k, x + 62 * k, y + 34 * k], radius=4 * k, fill=hole)
    d.rounded_rectangle([x + 40 * k, y + 64 * k, x + 68 * k, y + 80 * k], radius=4 * k, fill=hole)
    # линия реза
    for i in range(0, 14):
        d.line([x + (6 + i * 6.2) * k, y + 99 * k, x + (6 + i * 6.2 + 3.4) * k, y + 99 * k], fill=(240, 90, 80, 255), width=max(1, int(2.2 * k)))


def icon(size=512):
    S = size * 4
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([S * 0.03, S * 0.03, S * 0.97, S * 0.97], radius=S * 0.21, fill=BG + (255,))
    mark(d, S * 0.17, S * 0.17, S * 0.66)
    return im.resize((size, size), Image.LANCZOS)


def sparkle(d, cx, cy, r, color):
    """Собственный знак «соавтор»: четырёхлучевая искра (не логотип Anthropic)."""
    pts = []
    for i in range(8):
        a = math.pi / 4 * i - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.28
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=color)


def splash(w=1200, h=680):
    S = 2
    W, H = w * S, h * S
    im = Image.new("RGBA", (W, H), BG + (255,))
    # мягкое зелёное свечение и тёмный градиент
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([-W * 0.15, H * 0.35, W * 0.55, H * 1.35], fill=(60, 140, 40, 120))
    gd.ellipse([W * 0.55, -H * 0.5, W * 1.2, H * 0.5], fill=(50, 60, 150, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(120 * S))
    im = Image.alpha_composite(im, glow)
    d = ImageDraw.Draw(im, "RGBA")
    # лист с вложенными деталями справа
    sx, sy, sw, sh = W * 0.68, H * 0.14, W * 0.27, H * 0.62
    d.rounded_rectangle([sx, sy, sx + sw, sy + sh], radius=14 * S, fill=(236, 233, 224, 255))
    import random
    rnd = random.Random(7)
    x = sx + 18 * S
    rows = [(sy + 18 * S, 110 * S), (sy + 18 * S + 126 * S, 90 * S), (sy + 18 * S + 232 * S, 120 * S)]
    for (ry, rh) in rows:
        x = sx + 18 * S
        while x < sx + sw - 50 * S:
            pw = rnd.choice([55, 70, 85, 48]) * S
            if x + pw > sx + sw - 18 * S:
                break
            ph = rh * rnd.choice([0.7, 0.85, 1.0])
            d.rounded_rectangle([x, ry, x + pw, ry + ph], radius=(14 * S if rnd.random() < 0.35 else 5 * S),
                                fill=(197, 160, 110, 255), outline=(120, 90, 55, 255), width=2 * S)
            x += pw + 12 * S
    for yy in (sy + 18 * S + 118 * S, sy + 18 * S + 224 * S):
        for xx in range(int(sx + 10 * S), int(sx + sw - 10 * S), 16 * S):
            d.line([xx, yy, xx + 9 * S, yy], fill=(225, 80, 70, 255), width=2 * S)
    # знак и название
    mark(d, 70 * S, 100 * S, 150 * S)
    d.text((250 * S, 112 * S), "ВЕРСТАК", font=font(96 * S), fill=(245, 245, 240, 255))
    d.text((254 * S, 238 * S), "Мебель от идеи до станка", font=font(32 * S, False), fill=GREEN + (255,))
    d.line([70 * S, 330 * S, 560 * S, 330 * S], fill=(255, 255, 255, 50), width=2 * S)
    d.text((70 * S, 350 * S), "Раскладка · Распил · Программа ЧПУ", font=font(26 * S, False), fill=(200, 205, 210, 255))
    # подпись про соавтора
    sparkle(d, 92 * S, (h - 82) * S, 22 * S, (255, 170, 90, 255))
    d.text((130 * S, (h - 112) * S), "Придумано и написано вместе", font=font(26 * S, False), fill=(225, 228, 232, 255))
    d.text((130 * S, (h - 78) * S), "с Claude (Anthropic)", font=font(30 * S), fill=(255, 190, 120, 255))
    return im.resize((w, h), Image.LANCZOS).convert("RGB")


if __name__ == "__main__":
    os.makedirs(ASSETS, exist_ok=True)
    ic = icon(512)
    ic.save(os.path.join(ASSETS, "Verstak.png"))
    ic.save(os.path.join(ASSETS, "Verstak.ico"), sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    splash().save(os.path.join(ASSETS, "splash.png"))
    print("brand ok")
