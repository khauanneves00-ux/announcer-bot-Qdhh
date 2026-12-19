"""Gera os emojis do bot (PNG 128x128, roxo #9D00FF). Requer Pillow: uv pip install pillow"""
import math
from PIL import Image, ImageDraw

PURPLE = (157, 0, 255, 255)
S, OUT = 1024, 128   # desenha grande e reduz, para bordas suaves

def gear():
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    c, teeth = S / 2, 8
    r_body, r_tooth, tw = S * 0.30, S * 0.44, math.radians(17)
    for k in range(teeth):
        a = 2 * math.pi * k / teeth
        pts = [(c + r * math.cos(a + o), c + r * math.sin(a + o))
               for r, o in ((r_body * 0.9, -tw * 1.25), (r_tooth, -tw * 0.75), (r_tooth, tw * 0.75), (r_body * 0.9, tw * 1.25))]
        d.polygon(pts, fill=PURPLE)
    d.ellipse([c - r_body, c - r_body, c + r_body, c + r_body], fill=PURPLE)
    h = S * 0.145
    d.ellipse([c - h, c - h, c + h, c + h], fill=(0, 0, 0, 0))
    return im

def ticket():
    mask = Image.new("L", (S, S), 0); d = ImageDraw.Draw(mask)
    x0, y0, x1, y1 = S * 0.07, S * 0.24, S * 0.93, S * 0.76
    d.rounded_rectangle([x0, y0, x1, y1], radius=S * 0.07, fill=255)
    n = S * 0.085  # entalhes semicirculares nas laterais
    for x in (x0, x1):
        d.ellipse([x - n, S / 2 - n, x + n, S / 2 + n], fill=0)
    # linha tracejada de destaque
    x = S * 0.64
    for y in range(int(y0 + S * 0.05), int(y1 - S * 0.05), int(S * 0.075)):
        d.rectangle([x - S * 0.012, y, x + S * 0.012, y + S * 0.042], fill=0)
    # estrela/linhas de texto no canhoto esquerdo
    for i, w in enumerate((0.40, 0.30)):
        yy = S * (0.42 + i * 0.10)
        d.rounded_rectangle([S * 0.18, yy, S * (0.18 + w), yy + S * 0.04], radius=S * 0.02, fill=0)
    im = Image.new("RGBA", (S, S), PURPLE); im.putalpha(mask)
    return im

for name, fn in (("config", gear), ("ticket", ticket)):
    fn().resize((OUT, OUT), Image.LANCZOS).save(f"assets/emojis/{name}.png")
    print("ok", name)
