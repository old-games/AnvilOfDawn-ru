"""Шрифты Anvil of Dawn ⇄ атлас PNG банка шрифтов СП (https://translate.old-games.ru/docs/tools/, банк шрифтов).

Атлас: 16 столбцов × 16 строк ячеек без отступов и зазоров, ячейка i = код i (порядок CP866, первый код 0:
кириллица А–Я 0x80–0x9F, а–п 0xA0–0xAF, р–я 0xE0–0xEF, Ё 0xF0, ё 0xF1); глиф — в ячейке на своём месте (левый
верхний угол ячейки = точка вывода, строки сверху вниз как в игре). PNG индексированный с палитрой игры
(RES.001:0x19), индекс 0 прозрачный (tRNS). Параметры для загрузки в банк — в README и `atlas_params`.

Обратно принимается атлас, выгруженный из СП (палитра там своя: 0 — прозрачный, дальше цвета шрифта): размер ячейки —
размер картинки / 16, цвет → индекс палитры игры (сначала среди цветов этого шрифта). Неизменённый глиф сохраняет
кадр игры (и ширину), изменённый — рамка по рисунку, шаг = правый край рисунка − интервал шрифта, как у оригинала.

  python -I aodfont.py export RES.001 <каталог>            # FONT_XX.png (атлас) для всех шрифтов
  python -I aodfont.py import <каталог> RES.001 out.RES     # собрать шрифты из атласов (только имеющиеся файлы)
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image  # noqa: E402

import d3gr  # noqa: E402
import res as resmod  # noqa: E402

FONTS = (0, 1, 2, 3, 4, 5, 6, 7, 0x20, 0x21, 0xC7, 0xC8, 0xE0, 0xE1, 0xE2, 0xE3)
# Шрифты-перекраски: тот же рисунок, что у основы, цвета заменяются один к одному (проверено на оригинале игры);
# в банк СП не выгружаются, при сборке получаются из основы (C8 — копия 21 байт в байт, на 04 в коде нет ссылок)
DERIVED = {4: 0, 0x21: 0x20, 0xC8: 0x20}
BANK_FONTS = tuple(n for n in FONTS if n not in DERIVED)

# Вспомогательный атлас для перерисовки нажатых кнопок (в игре такого шрифта нет): надпись нажатой кнопки = надпись
# обычной (шрифт 00), сдвинутая на 1 px вправо и перекрашенная — соответствие снято с RES1_23_0/1 попиксельно
# (51, 52 и 62 на кнопке не встречаются — взяты соседние)
BUTTON_RED = {51: 125, 52: 125, 53: 125, 54: 126, 55: 127, 56: 128, 57: 129, 58: 130, 59: 131, 60: 132,
              61: 74, 62: 74, 63: 76}
PALETTE_RES = 0x19
COLS = 16


def game_palette(res1):
    """[(r, g, b)] × 256 — палитра интерфейса в 8 бит."""
    p = res1[PALETTE_RES][0x20:0x20 + 768]
    return [tuple(min(255, v * 255 // 63) for v in p[i * 3:i * 3 + 3]) for i in range(256)]


def font_palette(pal, frames):
    """Палитра атласа шрифта: палитра игры, но цвета, которые шрифт использует под разными индексами (в шрифтах 3 и 4
    часть индексов в палитре 0x19 совпадает — шрифт выводится и с другими палитрами), слегка сдвинуты, чтобы СП
    (хранит цвета, а не индексы) не склеила их и индекс восстановился при сборке."""
    out = list(pal)
    seen = set()
    for i in sorted({v for f in frames for v in f['pix'] if v}):
        rgb = out[i]
        k = 0
        while rgb in seen:
            k += 1
            rgb = tuple(min(255, max(0, c + (d if c < 250 else -d))) for c, d in zip(pal[i], ((k & 1), (k >> 1 & 1), (k >> 2 & 1) + (k >> 3))))
        out[i] = rgb
        seen.add(rgb)
    return out


def spacing(font_res):
    return (struct.unpack_from('<I', font_res, 4)[0] >> 4) & 0xF


def cell_size(frames):
    cw = max([f['x0'] + f['w'] for f in frames if f['type'] == 2] + [1])
    ch = max([f['y0'] + f['h'] for f in frames if f['type'] == 2] + [1])
    return cw, ch


def baseline(frames):
    """Низ основной части заглавных (по «H», без строки тени) — для параметра «база» в СП."""
    f = frames[ord('H')]
    rows = [f['pix'][y * f['w']:(y + 1) * f['w']] for y in range(f['h'])]
    main = max(set(v for v in f['pix'] if v), key=f['pix'].count)
    last = max((y for y, r in enumerate(rows) if main in r), default=f['h'] - 1)
    return f['y0'] + last + 1


def atlas_params(font_res):
    fr = d3gr.frames(font_res)
    cw, ch = cell_size(fr)
    return dict(cellW=cw, cellH=ch, cols=COLS, order='cp866', first=0, baseline=baseline(fr), autoWidth=True,
                spacing=0, background='прозрачный')


def export_atlas(font_res, path, pal):
    fr = d3gr.frames(font_res)
    assert len(fr) == 256, 'ожидается шрифт на 256 глифов (после сборки)'
    cw, ch = cell_size(fr)
    img = Image.new('P', (COLS * cw, 16 * ch), 0)
    img.putpalette([c for rgb in font_palette(pal, fr) for c in rgb])
    px = img.load()
    for c, f in enumerate(fr):
        if f['type'] != 2:
            continue
        cx, cy = (c % COLS) * cw, (c // COLS) * ch
        for y in range(f['h']):
            for x in range(f['w']):
                v = f['pix'][y * f['w'] + x]
                if v:
                    px[cx + f['x0'] + x, cy + f['y0'] + y] = v
    img.save(path, transparency=0)


def _color_map(img, font_frames, pal):
    """Индекс PNG → индекс палитры игры (0 — прозрачно)."""
    if img.mode != 'P':
        raise ValueError('нужен PNG с палитрой (индексированный), а не %s' % img.mode)
    raw = img.getpalette() or []
    colors = [tuple(raw[i * 3:i * 3 + 3]) for i in range(len(raw) // 3)]
    trns = img.info.get('transparency')
    alpha = [255] * len(colors)
    if isinstance(trns, bytes):
        for i, a in enumerate(trns):
            alpha[i] = a
    elif isinstance(trns, int):
        alpha[trns] = 0
    used = sorted({v for f in font_frames for v in f['pix'] if v})
    out = {}
    for i, rgb in enumerate(colors):
        if alpha[i] < 128:
            out[i] = 0
            continue
        if i < 256 and pal[i] == rgb:  # палитра игры (наш атлас): индекс как есть, даже если цвета повторяются
            out[i] = i
            continue
        same = [k for k in used if pal[k] == rgb] or [k for k in range(1, 256) if pal[k] == rgb]
        if same:
            out[i] = same[0]
        else:
            out[i] = min(used or range(1, 256), key=lambda k: sum((a - b) ** 2 for a, b in zip(pal[k], rgb)))
    return out


def import_atlas(path, font_res, pal):
    """Атлас (наш или выгруженный из СП) → ресурс шрифта; font_res — собранный шрифт на 256 глифов."""
    fr = d3gr.frames(font_res)
    assert len(fr) == 256
    img = Image.open(path)
    W, H = img.size
    if W % COLS or H % 16:
        raise ValueError('%s: размер %dx%d не делится на сетку 16×16' % (path, W, H))
    cw, ch = W // COLS, H // 16
    cmap = _color_map(img, fr, font_palette(pal, fr))
    src = img.load()
    empty = next(f['raw'] for f in fr if f['type'] != 2)
    out = []
    for c, f in enumerate(fr):
        if c < 0x20:
            out.append(f['raw'])  # СП не хранит управляющие коды
            continue
        cx, cy = (c % COLS) * cw, (c // COLS) * ch
        ink = {(x, y): cmap.get(src[cx + x, cy + y], 0) for y in range(ch) for x in range(cw)}
        ink = {p: v for p, v in ink.items() if v}
        old = {}
        if f['type'] == 2:
            old = {(f['x0'] + i % f['w'], f['y0'] + i // f['w']): v for i, v in enumerate(f['pix']) if v}
        if ink == old:
            out.append(f['raw'])
            continue
        if not ink:
            out.append(empty)
            continue
        x0, y0 = min(x for x, _ in ink), min(y for _, y in ink)
        x1, y1 = max(x for x, _ in ink), max(y for _, y in ink)
        w, h = x1 - x0 + 1, y1 - y0 + 1  # рамка по рисунку: шаг = x0 + w − интервал, как у глифов игры
        pix = bytes(ink.get((x0 + i % w, y0 + i // w), 0) for i in range(w * h))
        out.append(d3gr.make_frame(x0, y0, w, h, pix))
    return d3gr.build(font_res[:0x1C], out)


def color_map(base_res, variant_res):
    """Индекс цвета основы → индекс цвета варианта (по всем глифам)."""
    m = {}
    for x, y in zip(d3gr.frames(base_res), d3gr.frames(variant_res)):
        if x['type'] != 2 and y['type'] != 2:
            continue  # пустые кадры (тип 1 или 3)
        if (x['type'], x['w'], x['h'], x['x0'], x['y0']) != (y['type'], y['w'], y['h'], y['x0'], y['y0']):
            raise ValueError('шрифт-вариант отличается рисунком')
        for a, b in zip(x['pix'], y['pix']):
            if m.setdefault(a, b) != b:
                raise ValueError('цвет %d основы → %d и %d' % (a, m[a], b))
    return m


def recolor(base_res, variant_res, cmap):
    """Вариант из (изменённой) основы: кадры основы с заменой цветов, заголовок варианта."""
    out = []
    for f, v in zip(d3gr.frames(base_res), d3gr.frames(variant_res)):
        if f['type'] != 2:
            out.append(v['raw'] if v['type'] != 2 else f['raw'])  # пустой кадр — как у варианта
            continue
        if any(v not in cmap for v in set(f['pix'])):
            raise ValueError('в основе цвет, которого нет в варианте: %s' % sorted(set(f['pix']) - set(cmap)))
        out.append(d3gr.make_frame(f['x0'], f['y0'], f['w'], f['h'], bytes(cmap[v] for v in f['pix'])))
    return d3gr.build(variant_res[:0x1C], out)


def same_render(a, b):
    """Одинаковый вывод: те же пиксели на тех же местах и тот же шаг."""
    fa, fb = d3gr.frames(a), d3gr.frames(b)
    if len(fa) != len(fb):
        return False

    def pts(f):
        if f['type'] != 2:
            return None, 0
        return ({(f['x0'] + i % f['w'], f['y0'] + i // f['w'], v) for i, v in enumerate(f['pix']) if v},
                f['x0'] + f['w'])

    return all(pts(x) == pts(y) for x, y in zip(fa, fb))


def main():
    cmd = sys.argv[1]
    if cmd == 'export':
        res1 = resmod.load(sys.argv[2])
        os.makedirs(sys.argv[3], exist_ok=True)
        pal = game_palette(res1)
        for n in BANK_FONTS:
            export_atlas(res1[n], os.path.join(sys.argv[3], 'FONT_%02X.png' % n), pal)
            print('FONT_%02X.png' % n, atlas_params(res1[n]))
    elif cmd == 'import':
        res1 = resmod.load(sys.argv[3])
        pal = game_palette(res1)
        for n in FONTS:
            p = os.path.join(sys.argv[2], 'FONT_%02X.png' % n)
            if os.path.exists(p):
                res1[n] = import_atlas(p, res1[n], pal)
        resmod.save(sys.argv[4], res1)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
