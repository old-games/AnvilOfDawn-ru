"""Картинки Anvil of Dawn ⇄ PNG (кадры спрайтов D3GR).

Имя PNG: RES<файл>_<ресурс hex>_<кадр>.png, например RES1_C4_0.png. PNG — индексированный с палитрой игры
(RES.001:0x19), индекс 0 — прозрачный (tRNS): так СП требует от перерисовок «побайтно ту же PLTE» (https://translate.old-games.ru/docs/tools/, графика).
Принимается и RGB/RGBA: цвет → ближайший цвет палитры (неизменённые пиксели сохраняют индекс, прозрачное — 0).
Размер картинки можно менять, точка привязки (x0, y0) остаётся прежней.

  python -I aodimg.py export <DATA> <каталог> [--all]   # картинки с текстом (TEXT_IMAGES) или все кадры
  python -I aodimg.py import <DATA> <каталог> <выход DATA>
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image  # noqa: E402

import d3gr  # noqa: E402
import res as resmod  # noqa: E402

PALETTE_RES = 0x19
TRANSPARENT = (255, 0, 255)

# Картинки с английским текстом (просмотрены все кадры RES.001–006, 15.11): (файл, ресурс) → кадры
TEXT_IMAGES = {
    (1, 0x10): range(3),    # курсор «NEXT»
    (1, 0x23): range(2),    # кнопка «Done» (обычная/нажатая)
    (1, 0x4D): range(6, 18),  # компас: буквы N E S W (0–5, 18–25 — рамки, полосы, пустая шкала, без букв)
    (1, 0x4E): list(range(0, 16)) + list(range(24, 72)),  # компас при повороте (16–23 — без букв)
    (1, 0xC4): range(10),   # кнопки More Detail / Accept / Reject / Done / Edit (обычная/нажатая)
    (1, 0xC6): (0, 4, 5),   # экран сохранения: Save / Restore
    (1, 0xC9): (4,),        # подписи экрана настроек
}
# Текст на картинках (для таблицы графического перевода СП «Файл | Текст на изображении | Перевод»)
COMPASS_4D = dict(zip(range(6, 18), 'NESWNESWWNES'))
OPTIONS_TEXT = ('Game Icons / Hands / Spells / Automap / Icons Visible / Sound / Volume / Balance / Music / '
                'Brightness / Automap / Output to Printer / Output to Disk / Sound FX / Voices / Subtitles')


def image_text(fno, i, k):
    if (fno, i) == (1, 0x10):
        return 'NEXT'
    if (fno, i) == (1, 0x23):
        return 'Done' + (' (нажатая)' if k else '')
    if (fno, i) == (1, 0x4D):
        return '%s (буква компаса)' % COMPASS_4D[k]
    if (fno, i) == (1, 0x4E):
        return 'N / E / S / W (кадр поворота компаса)'
    if (fno, i) == (1, 0xC4):
        return ('More Detail', 'Accept', 'Reject', 'Done', 'Edit')[k // 2] + (' (нажатая)' if k % 2 else '')
    if (fno, i) == (1, 0xC6):
        return {0: 'Save / Restore (экран сохранения целиком)', 4: 'Save', 5: 'Restore'}[k]
    if (fno, i) == (1, 0xC9):
        return OPTIONS_TEXT
    return ''


NAME = re.compile(r'^RES(\d)_([0-9A-F]+)_(\d+)\.png$', re.I)


def palette(data_dir):
    r1 = resmod.load(os.path.join(data_dir, 'RES.001'))
    pal = [v * 255 // 63 for v in r1[PALETTE_RES][0x20:0x20 + 768]]
    return pal


def frame_png(f, pal):
    im = Image.frombytes('P', (f['w'], f['h']), f['pix'])
    im.putpalette(pal)
    return im


def png_pixels(path, f, pal):
    """PNG → индексы палитры (w, h, байты)."""
    im = Image.open(path)
    w, h = im.size
    if im.mode == 'P':
        return w, h, im.tobytes()
    im = im.convert('RGBA')
    colors = [tuple(pal[i * 3:i * 3 + 3]) for i in range(256)]
    exact = {}
    for i in range(255, -1, -1):
        exact[colors[i]] = i
    cache = {}
    out = bytearray()
    src = im.load()
    for y in range(h):
        for x in range(w):
            c = src[x, y]
            if c[3] < 128 or c[:3] == TRANSPARENT:  # прозрачное (и пурпурный фон старых выгрузок)
                out.append(0)
                continue
            c = c[:3]
            if (w, h) == (f['w'], f['h']) and f['pix'][y * w + x] and colors[f['pix'][y * w + x]] == c:
                out.append(f['pix'][y * w + x])  # пиксель не менялся — индекс как был
            elif c in exact:
                out.append(exact[c])
            else:
                if c not in cache:
                    cache[c] = min(range(1, 256), key=lambda i: sum((a - b) ** 2 for a, b in zip(colors[i], c)))
                out.append(cache[c])
    return w, h, bytes(out)


def replace_frames(r, repl):
    """repl: {кадр: (w, h, пиксели)} → новый ресурс D3GR (тип кадра — как был: сжатый/несжатый)."""
    fr = d3gr.frames(r)
    raws = []
    for k, f in enumerate(fr):
        if k not in repl:
            raws.append(f['raw'])
            continue
        w, h, pix = repl[k]
        if f['type'] & 4:
            raws.append(_frame_packed(f, w, h, d3gr.compress(pix)))
        else:
            raws.append(d3gr.make_frame(f['x0'], f['y0'], w, h, pix, t=f['type']))
    return d3gr.build(r[:0x1C], raws)


def _frame_packed(f, w, h, packed):
    import struct
    return struct.pack('<IIHHHH', 16 + len(packed), f['type'], f['x0'], f['y0'], h, w) + packed


def export(data_dir, out, everything=False):
    os.makedirs(out, exist_ok=True)
    pal = palette(data_dir)
    n = 0
    files = sorted({fno for fno, _ in TEXT_IMAGES}) if not everything else range(1, 7)
    for fno in files:
        res = resmod.load(os.path.join(data_dir, 'RES.%03d' % fno))
        for i, r in enumerate(res):
            if r[:4] != b'D3GR':
                continue
            if not everything and (fno, i) not in TEXT_IMAGES:
                continue
            fr = d3gr.frames(r)
            for k in (TEXT_IMAGES[(fno, i)] if not everything else range(len(fr))):
                f = fr[k]
                if f['type'] & 1 or not f['w'] or not f['h']:
                    continue
                frame_png(f, pal).save(os.path.join(out, 'RES%d_%X_%d.png' % (fno, i, k)), transparency=0)
                n += 1
    print('картинок: %d → %s' % (n, out))


def load_replacements(png_dir):
    """{(файл, ресурс): {кадр: путь}}"""
    out = {}
    for name in sorted(os.listdir(png_dir)):
        m = NAME.match(name)
        if m:
            out.setdefault((int(m.group(1)), int(m.group(2), 16)), {})[int(m.group(3))] = os.path.join(png_dir, name)
    return out


def apply(res_by_file, png_dir, pal, log=print, errors=None):
    """res_by_file: {номер файла: список ресурсов} — меняются на месте.
    errors — список (имя файла, ошибка): картинка с ошибкой пропускается (кадр игры остаётся); без него — исключение."""
    def fail(path, msg):
        if errors is None:
            raise ValueError('%s: %s' % (path, msg))
        errors.append((os.path.basename(path), msg))

    for (fno, i), frames_ in sorted(load_replacements(png_dir).items()):
        if fno not in res_by_file or i >= len(res_by_file[fno]):
            for path in frames_.values():
                fail(path, 'такого ресурса сборка не меняет')
            continue
        r = res_by_file[fno][i]
        fr = d3gr.frames(r)
        repl = {}
        for k, path in frames_.items():
            if k >= len(fr):
                fail(path, 'в ресурсе %d кадров' % len(fr))
                continue
            try:
                w, h, pix = png_pixels(path, fr[k], pal)
            except (ValueError, OSError) as e:
                fail(path, str(e))
                continue
            if fr[k]['type'] & 4 and (w * h) % 2:
                fail(path, 'ширина×высота %d×%d должны быть чётными (сжатие по 2 пикселя)' % (w, h))
                continue
            if (w, h, pix) == (fr[k]['w'], fr[k]['h'], fr[k]['pix']):
                continue  # не изменилась — кадр игры как есть
            if (w, h) != (fr[k]['w'], fr[k]['h']):
                log('картинка %s: размер %dx%d -> %dx%d' % (os.path.basename(path), fr[k]['w'], fr[k]['h'], w, h))
            repl[k] = (w, h, pix)
        if repl:
            res_by_file[fno][i] = replace_frames(r, repl)


def main():
    if sys.argv[1] == 'export':
        export(sys.argv[2], sys.argv[3], '--all' in sys.argv)
    elif sys.argv[1] == 'import':
        data, png_dir, out = sys.argv[2:5]
        reps = load_replacements(png_dir)
        files = {fno for fno, _ in reps}
        res_by_file = {fno: resmod.load(os.path.join(data, 'RES.%03d' % fno)) for fno in files}
        apply(res_by_file, png_dir, palette(data))
        os.makedirs(out, exist_ok=True)
        for fno, res in res_by_file.items():
            resmod.save(os.path.join(out, 'RES.%03d' % fno), res)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
