"""Превью текста шрифтами D3GR: python -I font_preview.py RES.001 out.png "текст" [шрифт ...]"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image  # noqa: E402

import aodenc  # noqa: E402
import d3gr  # noqa: E402
import res as resmod  # noqa: E402

PAL = {}  # индекс → серый: простая псевдопалитра


def render(fr, text, S=3):
    b = aodenc.encode(text)
    x = 0
    glyphs = []
    for c in b:
        f = fr[c]
        glyphs.append((x, f))
        x += f['x0'] + f['w'] if f['type'] == 2 else 4
    H = max((f['y0'] + f['h']) for _, f in glyphs if f['type'] == 2) + 2
    img = Image.new('RGB', ((x + 4) * S, H * S), (30, 30, 60))
    px = img.load()
    for gx, f in glyphs:
        if f['type'] != 2:
            continue
        for yy in range(f['h']):
            for xx in range(f['w']):
                v = f['pix'][yy * f['w'] + xx]
                if v:
                    col = (255, 230, 150) if v != 0x10 else (90, 60, 30)
                    for dy in range(S):
                        for dx in range(S):
                            px[(gx + f['x0'] + xx) * S + dx, (f['y0'] + yy) * S + dy] = col
    return img


if __name__ == '__main__':
    res = resmod.load(sys.argv[1])
    text = sys.argv[3]
    fonts = [int(a, 16) for a in sys.argv[4:]] or [0, 2, 3, 6, 0x20, 0xC7, 0xE1, 0xE2, 7]
    imgs = [render(d3gr.frames(res[n]), text) for n in fonts]
    W = max(i.width for i in imgs)
    out = Image.new('RGB', (W, sum(i.height + 6 for i in imgs)), (0, 0, 0))
    y = 0
    for i in imgs:
        out.paste(i, (0, y))
        y += i.height + 6
    out.save(sys.argv[2])
