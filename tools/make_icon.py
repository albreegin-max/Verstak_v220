"""Рисует значок «Верстака» (новый бренд): тёмное стекло, буква «В», оранжевая диагональ.
Запуск: python tools/make_icon.py  → assets/Verstak.png, assets/Verstak.ico, catnesting/gui/icon_data.py"""
import base64
import io
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 1024


def draw() -> Image.Image:
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    m = 40
    r = 210
    # фон: диагональный градиент
    bg = Image.new("RGBA", (S, S))
    px = bg.load()
    for y in range(S):
        for x in range(S):
            t = (x + y) / (2 * S)
            px[x, y] = (int(12 + 20 * t), int(14 + 22 * t), int(18 + 26 * t), 255)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((m, m, S - m, S - m), r, fill=255)
    im.paste(bg, (0, 0), mask)
    d = ImageDraw.Draw(im)
    # блик сверху и тонкая кромка стекла
    glare = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glare)
    for i in range(0, 330):
        a = int(34 * (1 - i / 330) ** 2)
        gd.line((m + 30, m + i, S - m - 30, m + i), fill=(255, 255, 255, a))
    gm = Image.new("L", (S, S), 0)
    ImageDraw.Draw(gm).rounded_rectangle((m, m, S - m, S - m), r, fill=255)
    im.alpha_composite(Image.composite(glare, Image.new("RGBA", (S, S), (0, 0, 0, 0)), gm))
    d.rounded_rectangle((m, m, S - m, S - m), r, outline=(255, 255, 255, 70), width=6)
    # буква «В»
    font = ImageFont.truetype(os.path.join(ROOT, "catnesting", "fonts", "Inter-SemiBold.otf"), 640)
    bb = d.textbbox((0, 0), "В", font=font)
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    d.text(((S - w) / 2 - bb[0] - 60, (S - h) / 2 - bb[1] - 6), "В", font=font, fill=(238, 240, 244, 255))
    # оранжевая диагональ
    p0, p1 = (S * 0.69, S * 0.74), (S * 0.82, S * 0.44)
    d.line((*p0, *p1), fill=(255, 122, 26, 255), width=50)
    for cx, cy in (p0, p1):
        d.ellipse((cx - 25, cy - 25, cx + 25, cy + 25), fill=(255, 122, 26, 255))
    return im


def main():
    big = draw()
    png = big.resize((512, 512), Image.LANCZOS)
    png.save(os.path.join(ROOT, "assets", "Verstak.png"))
    sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    big.save(os.path.join(ROOT, "assets", "Verstak.ico"), sizes=sizes)
    buf = io.BytesIO()
    big.resize((128, 128), Image.LANCZOS).save(buf, "PNG", optimize=True)
    b = base64.b64encode(buf.getvalue()).decode()
    lines = "\n".join(f'    "{b[i:i + 100]}"' for i in range(0, len(b), 100))
    with open(os.path.join(ROOT, "catnesting", "gui", "icon_data.py"), "w", encoding="utf-8") as f:
        f.write('"""Иконка приложения «Верстак» (PNG 128x128, base64). Создаётся tools/make_icon.py."""\nPNG_B64 = (\n' + lines + "\n)\n")


if __name__ == "__main__":
    main()
