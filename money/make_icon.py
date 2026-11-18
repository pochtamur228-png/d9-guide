"""Иконка «Кошелёк»: зелёный квадрат со скруглением и знак тенге. Запуск: python make_icon.py"""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def icon(size, rounded):
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    grad = Image.new("RGB", (s, s))
    px = grad.load()
    top, bot = (34, 150, 98), (14, 96, 62)
    for y in range(s):
        t = y / (s - 1)
        col = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        for x in range(s):
            px[x, y] = col
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22) if rounded else 0, fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, int(s * 0.62))
    bb = d.textbbox((0, 0), "₸", font=f)
    w, h = bb[2] - bb[0], bb[3] - bb[1]
    d.text(((s - w) / 2 - bb[0], (s - h) / 2 - bb[1]), "₸", font=f, fill=(255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


for size, name, rounded in [(180, "icon-180.png", False), (192, "icon-192.png", False), (512, "icon-512.png", False), (32, "icon-32.png", True)]:
    icon(size, rounded).save(os.path.join(HERE, name))
print("ok")
