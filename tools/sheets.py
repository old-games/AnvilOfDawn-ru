"""Обзорные листы кадров D3GR: python -I sheets.py RES.NNN <каталог> [макс. кадров на ресурс]"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw  # noqa: E402

import d3gr  # noqa: E402
import res as resmod  # noqa: E402

path, out = sys.argv[1], sys.argv[2]
maxf = int(sys.argv[3]) if len(sys.argv) > 3 else 12
os.makedirs(out, exist_ok=True)
r1 = resmod.load(os.path.join(os.path.dirname(path), 'RES.001'))
pal = [v * 255 // 63 for v in r1[0x19][0x20:0x20 + 768]]
res = resmod.load(path)
fno = int(os.path.splitext(path)[1][1:])
tiles = []
for i, r in enumerate(res):
    if r[:4] != b'D3GR' or r[4:8] in (b'\x01\x20\x00\x00', b'\x11\x00\x00\x00'):
        continue
    try:
        fr = d3gr.frames(r)
    except Exception as e:  # noqa: BLE001
        print('%02X:%X ошибка %s' % (fno, i, e))
        continue
    for k, f in enumerate(fr[:maxf]):
        if f['type'] & 1 or not f['w'] or not f['h']:
            continue
        im = Image.frombytes('P', (f['w'], f['h']), f['pix'])
        im.putpalette(pal)
        im = im.convert('RGB')
        if im.width <= 80 and im.height <= 60:
            im = im.resize((im.width * 2, im.height * 2), Image.NEAREST)
        im.thumbnail((320, 200))
        if im.width < 64:
            pad = Image.new('RGB', (64, im.height), (40, 40, 40))
            pad.paste(im, (0, 0))
            im = pad
        tiles.append(('%X:%X:%d' % (fno, i, k), im))
# раскладка по листам 1280×~
W = 1280
sheet, x, y, rowh, n = None, 0, 0, 0, 0


def flush():
    global sheet, n
    if sheet is not None:
        sheet.crop((0, 0, W, y + rowh + 12)).save(os.path.join(out, 'sheet_%d_%02d.png' % (fno, n)))
        n += 1


sheet = Image.new('RGB', (W, 1600), (40, 40, 40))
for name, im in tiles:
    if x + im.width > W:
        x, y, rowh = 0, y + rowh + 14, 0
    if y + im.height + 14 > 1600:
        flush()
        sheet = Image.new('RGB', (W, 1600), (40, 40, 40))
        x = y = rowh = 0
    sheet.paste(im, (x, y + 12))
    ImageDraw.Draw(sheet).text((x + 1, y), name, fill=(255, 255, 0))
    x += im.width + 4
    rowh = max(rowh, im.height + 12)
flush()
print('листов: %d, кадров: %d' % (n, len(tiles)))
