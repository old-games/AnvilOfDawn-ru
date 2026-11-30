"""Перевод Anvil of Dawn: выгрузка текста в таблицы и сборка игры.

export: оригинал (1.1b95) + русская версия 2013 → таблицы TEXT (RES.000), UI (подсказки областей RES.001),
        EXE (строки ANVIL.EXE), CREDITS (CREDITS.TXT); формат по расширению (--format xlsx|csv).
build:  оригинал + таблицы → ANVIL.EXE, DATA/RES.000, DATA/RES.001, DATA/CREDITS.TXT в новой кодировке (aodenc):
        шрифты расширяются до 256 глифов (кириллица — из шрифтов русской версии), EXE — патч беззнакового символа
        и пропуска реплик (fix_voice_skip).

  python -I aodtext.py export --game game --exe game/ANVIL.EXE --rus <русская версия 2013> --out translation
  python -I aodtext.py build --game game --exe game/ANVIL.EXE --font-dir data/fonts --tables translation --out build/game
  python -I aodtext.py fonts --game game --fonts <русская версия 2013>/DATA/RES.001 --out data/fonts
Пустой перевод = оригинальный текст. Ошибка в строке перевода сборку не останавливает: строка остаётся в оригинале,
код выхода 2.
"""
import argparse
import os
import re
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aodenc  # noqa: E402
import d3gr  # noqa: E402
import fix_voice_skip  # noqa: E402
import aodfont  # noqa: E402
import aodimg  # noqa: E402
import lewrite  # noqa: E402
import res as resmod  # noqa: E402
import rusenc  # noqa: E402
import table  # noqa: E402
from le import LE  # noqa: E402

KINDS = ('TEXT', 'UI', 'EXE', 'CREDITS')

# Легенда автокарты (пишется в automaps\autoNN.txt): 5 байт символов карты + подпись
LEGEND = range(0x1EA, 0x1FB)

# Шрифты D3GR по 128 глифов (7 — руны)
FONTS = (0, 1, 2, 3, 4, 5, 6, 7, 0x20, 0x21, 0xC7, 0xC8, 0xE0, 0xE1, 0xE2, 0xE3)

# Строки EXE, видимые игроку, но не переведённые в версии 2013 (остальные непереведённые — имена файлов, отладка)
EXE_EXTRA = (0x6003C, 0x60084, 0x600D0, 0x60100, 0x60270, 0x60288, 0x60298, 0x602B0, 0x602D0, 0x602E4, 0x618E4)

# Строки EXE, которые printf (0x4AF6C) пишет в буферы фиксированного размера: VA → размер буфера
# (HPS → 0x78300, опыт → 0x78560, урон → 0x7F734; размер — до следующего адреса, на который есть ссылки)
EXE_BUFFERS = {0x60348: 64, 0x60514: 60, 0x60534: 60, 0x6060C: 60, 0x6064C: 60, 0x6067C: 60}
NUM_WIDTH = 6  # запас на число при подстановке %d
# Строки, переводы которых обязаны совпадать (0x1CD4C сравнивает текст подсказки с «Help is off» через strcmp)
EXE_SAME = ((0x60754, 0x61870, 0x61D14),)
# Сообщения (0x27920 копирует не больше 63 байт)
EXE_MESSAGE_MAX = 63

# Ошибки подстановок в EXE версии 2013 (printf): «%о» — это байты %n (запись в память), «%%» вместо %s
EXE_FIXES = {0x6064C: ('%о', '%d'), 0x61A48: ("'%%'", "'%s'")}

# Беззнаковый код символа в выводе текста (шрифты с 256 глифами): VA, было, стало
FONT_PATCH = (
    (0x11448, '0fbed0', '0fb6d0'),  # символ: movsx edx, al → movzx
    (0x114BB, '7e82', '7482'),  # вывод строки-ресурса: конец по jle → je
    (0x11502, '0fbe13', '0fb613'),  # ширина строки-ресурса
    (0x1153D, '0fbe13', '0fb613'),  # ширина строки
    (0x11590, '0f8e', '0f84'),  # вывод строки по центру: конец по jle → je
)

# Субтитры роликов (0x27274 → 0x27531): «@» — перевод строки, до 5 строк по 13 px с y=133, шрифт 0xE2,
# каждая строка по центру ширины 320 px, переносов по словам нет
# (0x7E–0x87 — реплики Полководца, выводятся окном диалога, не сюда)
CUTSCENE = set(range(0x7A, 0x7E)) | set(range(0x88, 0x9E))
SUB_FONT, SUB_WIDTH, SUB_LINES = 0xE2, 320, 5

NOTE_MARKUP = {
    '{': '{N}/{I}/{M}/{S}/{H} в начале — служебная метка реплики, оставить как есть.',
    '}': '«}» в конце — конец разговора, оставить.',
    '@': '«@» — граница фразы для озвучки (на экране не видна); число и примерные места сохранить.',
    '/': 'Префикс /A, /A1, /1, /X — служебный, оставить.',
    '%': '%d, %s — подставляемые значения, сохранить.',
}


# ---------- разметка ----------

def ends_brace(s):
    """Конечная «}» (конец разговора), но не escape {XX}."""
    return bool(re.search(r'\}\s*$', s)) and not re.search(r'\{[0-9A-F]{2}\}\s*$', s)


def signature(s):
    m = re.match(r'(?:\{[A-Z]\} ?|/[A-Z]?[0-9]? ?)+', s)
    return (
        tuple(re.findall(r'\{[A-Z]\}', s)),
        m.group(0).replace(' ', '') if m else '',
        s.count('@'),
        ends_brace(s),
        tuple(re.findall(r'%[-+#0-9.]*[a-zA-Z]', s)),
    )


def text_width(font_res, b):
    """Ширина строки в пикселях, как в игре (0x11528): Σ(x0 + ширина кадра − интервал шрифта)."""
    fr = d3gr.frames(font_res)
    k = (struct.unpack_from('<I', font_res, 4)[0] >> 4) & 0xF
    return sum(fr[c]['x0'] + fr[c]['w'] - k for c in b)


def sub_lines(text):
    return text.split('@')


def sub_problems(font_res, text):
    """Проблемы субтитра ролика: [(номер строки, ширина, текст)] и превышение числа строк."""
    lines = sub_lines(text)
    wide = [(n + 1, text_width(font_res, aodenc.encode(ln)), ln) for n, ln in enumerate(lines)]
    wide = [w for w in wide if w[1] > SUB_WIDTH]
    return wide, len(lines) > SUB_LINES


def _wrap(font_res, words):
    lines, cur = [], ''
    for w in words:
        t = (cur + ' ' + w).strip()
        if cur and text_width(font_res, aodenc.encode(t)) > SUB_WIDTH:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


def sub_suggest(font_res, text):
    """Вариант переноса: широкие строки делятся по словам, остальные не трогаются; если строк больше 5 —
    убираются ведущие @, затем — перенос всего текста подряд."""
    lead = len(text) - len(text.lstrip('@'))
    parts = [p.strip() for p in text.lstrip('@').split('@')]
    lines = []
    for p in parts:
        lines += _wrap(font_res, p.split()) or ['']
    if len(lines) > SUB_LINES:
        lines = _wrap(font_res, ' '.join(parts).split())
    lead = min(lead, max(0, SUB_LINES - len(lines)))
    return '@' * lead + '@'.join(lines)


def markup_note(orig, cutscene=False):
    parts = []
    if re.search(r'\{[A-Z]\}', orig):
        parts.append(NOTE_MARKUP['{'])
    if ends_brace(orig):
        parts.append(NOTE_MARKUP['}'])
    if cutscene:
        parts.append('Субтитры ролика: «@» — перевод строки; всего не больше %d строк (ведущие @ опускают текст ниже), '
                     'каждая строка не шире %d px, переносов по словам нет.' % (SUB_LINES, SUB_WIDTH))
    elif '@' in orig:
        parts.append(NOTE_MARKUP['@'])
    if re.match(r'(?:\{[A-Z]\} ?)*/', orig):
        parts.append(NOTE_MARKUP['/'])
    if re.search(r'%[-+#0-9.]*[a-zA-Z]', orig):
        parts.append(NOTE_MARKUP['%'])
    return parts


def check_markup(orig, tr):
    if not tr:
        return None
    a, b = signature(orig), signature(tr)
    if a == b:
        return None
    names = ('метки {X}', 'префикс', 'число @', 'конечная }', 'подстановки %')
    return 'разметка расходится с оригиналом: ' + ', '.join(
        '%s %r → %r' % (n, x, y) for n, x, y in zip(names, a, b) if x != y)


# ---------- EXE ----------

def exe_strings(le):
    """{VA: байты} — строки объекта 2, на начало которых есть фиксапы."""
    base, buf = le.mem[2]
    init = le.objs[1][4] * le.pgsize
    out = {}
    for _s, t, _o, _p, _z in le.fixrecs:
        if base <= t < base + init and t not in out:
            o = t - base
            e = buf.index(b'\0', o)
            s = bytes(buf[o:e])
            if len(s) >= 2 and all(32 <= c < 127 or c in (7, 9, 10, 13) for c in s) and any(c > 32 for c in s):
                out[t] = s
    return out


# ---------- export ----------

def export(args):
    os.makedirs(args.out, exist_ok=True)
    ext = '.' + args.format
    en = resmod.load(os.path.join(args.game, 'DATA', 'RES.000'))
    ru = resmod.load(os.path.join(args.rus, 'DATA', 'RES.000')) if args.rus else None
    report = []

    def put(kind, rows):
        path = os.path.join(args.out, kind + ext)
        table.write(path, rows)
        print('%s: %d строк → %s' % (kind, len(rows), path))

    # шрифт субтитров роликов в новой кодировке — для проверки ширины перевода 2013
    sub_font = None
    if args.rus:
        en1 = resmod.load(os.path.join(args.game, 'DATA', 'RES.001'))
        ru1 = resmod.load(os.path.join(args.rus, 'DATA', 'RES.001'))
        sub_font = build_font(SUB_FONT, en1[SUB_FONT], ru1[SUB_FONT])

    # TEXT
    rows = []
    for i, r in enumerate(en):
        legend = i in LEGEND
        # пустые в оригинале строки (b'\0') — только если версия 2013 их заполнила (вторая строка описания свойства)
        empty_filled = r == b'\0' and ru is not None and ru[i] != r
        if not (resmod.is_text(r) or legend or empty_filled):
            continue
        blank = not r.strip(b'\0 ')  # строка из пробела — пустая строка многострочной надписи
        e = r.rstrip(b'\0')
        orig = aodenc.decode_ascii(e)
        tr = ''
        notes = []
        if ru is not None and ru[i] != r:
            rb = ru[i].rstrip(b'\0')
            if legend:
                tr = aodenc.decode_ascii(rb[:5]) + rb[5:].decode('cp1251')
            else:
                tr = rusenc.decode_markup(rb, e)
            bad = check_markup(orig, tr)
            if bad:
                notes.append('Версия 2013: ' + bad + '.')
                report.append('RES0:%04X %s\n  EN: %s\n  RU: %s' % (i, bad, orig, tr))
        if legend:
            notes.append('Легенда автокарты (файл automaps\\autoNN.txt): первые 5 знаков — символы карты, не менять.')
        cut = i in CUTSCENE
        if cut and tr and sub_font is not None:
            wide, many = sub_problems(sub_font, tr)
            if wide or many:
                bad = '; '.join('строка %d — %d px' % (n, w) for n, w, _ in wide) + ('; больше %d строк' % SUB_LINES if many else '')
                notes.append('Версия 2013: не помещается на экран (%s).' % bad.strip('; '))
                report.append('RES0:%04X субтитр не помещается: %s\n  RU:      %s\n  перенос: %s'
                              % (i, bad.strip('; '), tr, sub_suggest(sub_font, tr)))
        notes += markup_note(orig, cut)
        if empty_filled:
            notes.insert(0, 'В оригинале строка пустая; в версии 2013 сюда дописано продолжение соседней строки.')
        elif blank:
            notes.insert(0, 'Пустая строка многострочной надписи (строки одной надписи идут подряд): можно вписать '
                            'текст, если не хватает строк, иначе оставить пустой.')
        rows.append((orig, tr, 'RES0:%04X' % i, ' '.join(notes)))
    put('TEXT', rows)

    # UI — подсказки областей RES.001
    en1 = resmod.load(os.path.join(args.game, 'DATA', 'RES.001'))
    ru1 = resmod.load(os.path.join(args.rus, 'DATA', 'RES.001')) if args.rus else None
    rows = []
    for i, r in enumerate(en1):
        reg = resmod.parse_regions(r)
        if not reg:
            continue
        rreg = resmod.parse_regions(ru1[i]) if ru1 is not None else None
        for k, (o, s) in enumerate(reg['strings']):
            if not s.strip():
                continue
            orig = aodenc.decode_ascii(s)
            tr = ''
            if rreg and len(rreg['strings']) == len(reg['strings']) and rreg['strings'][k][1] != s:
                tr = rusenc.decode_markup(rreg['strings'][k][1], s).rstrip(' ')
            rows.append((orig, tr, 'RES1:%02X:%03X' % (i, o), 'Подсказка внизу экрана. ' + ' '.join(markup_note(orig))))
    put('UI', rows)

    # EXE
    le = LE(args.exe)
    strs = exe_strings(le)
    rle = LE(os.path.join(args.rus, 'ANVIL.EXE')) if args.rus else None
    rows = []
    for va in sorted(strs):
        s = strs[va]
        tr = ''
        if rle is not None:
            rb = bytes(rle.read(va, 256))
            rb = rb[:rb.index(b'\0')]  # в версии 2013 часть строк длиннее оригинала (затёрт заполнитель)
            if rb != s:
                tr = rusenc.decode_markup(rb, s)
                if not s.endswith(b' '):
                    tr = tr.rstrip(' ')
                if va in EXE_FIXES and EXE_FIXES[va][0] in tr:
                    tr = tr.replace(*EXE_FIXES[va])
                    report.append('EXE:%05X исправлено при выгрузке: %s → %s' % ((va,) + EXE_FIXES[va]))
        if not tr and va not in EXE_EXTRA:
            continue
        orig = aodenc.decode_ascii(s)
        notes = []
        if va in EXE_BUFFERS:
            notes.append('Выводится в буфер %d байт: с числами (по %d знаков на %%d) не длиннее %d знаков.'
                         % (EXE_BUFFERS[va], NUM_WIDTH, EXE_BUFFERS[va] - 1))
        for grp in EXE_SAME:
            if va in grp:
                notes.append('Перевод должен совпадать с %s (игра сравнивает эти строки).'
                             % ', '.join('EXE:%05X' % x for x in grp if x != va))
        rows.append((orig, tr, 'EXE:%05X' % va, ' '.join(notes + markup_note(orig))))
    put('EXE', rows)

    # CREDITS
    eb = open(os.path.join(args.game, 'DATA', 'CREDITS.TXT'), 'rb').read()
    orig = credits_text(eb)
    tr = ''
    if args.rus:
        rb = open(os.path.join(args.rus, 'DATA', 'CREDITS.TXT'), 'rb').read()
        tr = rusenc.decode(rb).replace('ь;', 'ы').replace('{0D}\n', '\n')
    put('CREDITS', [(orig, tr, 'CREDITS', 'Титры целиком; {1B} в конце — признак конца, оставить.')])

    if report:
        path = os.path.join(args.out, 'report.txt')
        open(path, 'w', encoding='utf-8').write('\n'.join(report) + '\n')
        print('расхождения разметки в версии 2013: %d → %s' % (len(report), path))


# ---------- build ----------

def kind_of(keys):
    """Вид таблицы по ключам (RES0: → TEXT, RES1: → UI, EXE: → EXE, CREDITS)."""
    kinds = set()
    for k in keys:
        kinds.add('TEXT' if k.startswith('RES0:') else 'UI' if k.startswith('RES1:') else
                  'EXE' if k.startswith('EXE:') else 'CREDITS' if k == 'CREDITS' else '?')
    return kinds.pop() if len(kinds) == 1 else None


def load_sp_zip(path, tmp, log=None):
    """Архив проекта из СП (https://translate.old-games.ru/docs/tools/, сборка): manifest.json, файл на текстовый перевод (вид — по ключам), папка на
    графический (PNG RES<файл>_<ресурс>_<кадр>.png в любых подпапках). → (таблицы по видам, каталог картинок или None).
    В log.sp — переводы архива с видом (для отчёта), перевод не этой игры — предупреждение, он пропускается."""
    import json
    import zipfile
    log = log or BuildLog()
    if os.path.isdir(path):  # уже распакованный архив
        tmp = path
    else:
        with zipfile.ZipFile(path) as z:
            bad = z.testzip()
            if bad is not None:
                raise ValueError('%s: архив повреждён (%s)' % (path, bad))
            z.extractall(tmp)
    man = json.load(open(os.path.join(tmp, 'manifest.json'), encoding='utf-8'))
    log.manifest = man
    tabs = {k: {} for k in KINDS}
    img_dir = None
    for t in man['translations']:
        p = os.path.join(tmp, t['path'])
        info = dict(t, kind=None)
        log.sp.append(info)
        if t['type'] == 'text':
            rows = table.read(p)
            if not rows:
                continue
            kind = kind_of(rows)
            if kind is None or kind == '?':
                log.warn('перевод «%s» (id %s) пропущен: ключи не одного вида — не таблица этой игры' % (t['title'], t['id']))
                continue
            dup = set(rows) & set(tabs[kind])
            if dup:
                raise ValueError('перевод «%s»: ключи %s уже есть в другом переводе' % (t['title'], ', '.join(sorted(dup)[:5])))
            tabs[kind].update(rows)
            info['kind'] = kind
            print('СП: «%s» (id %s) → %s, %d строк' % (t['title'], t['id'], kind, len(rows)))
        elif t['type'] == 'graphics':
            if not os.path.isdir(p):
                raise ValueError('графический перевод «%s» (id %s): в архиве нет папки %s' % (t['title'], t['id'], t['path']))
            img_dir = img_dir or os.path.join(tmp, '_images')
            os.makedirs(img_dir, exist_ok=True)
            n = 0
            for root, _, files in os.walk(p):
                for f in files:
                    if aodimg.NAME.match(f):
                        if os.path.exists(os.path.join(img_dir, f)):
                            raise ValueError('картинка %s есть в двух графических переводах' % f)
                        shutil.copy(os.path.join(root, f), os.path.join(img_dir, f))
                        n += 1
            info['kind'] = 'IMAGES'
            print('СП: «%s» (id %s) → картинок %d' % (t['title'], t['id'], n))
    return tabs, img_dir


def load_table(dirname, kind):
    """<KIND>.xlsx|csv и дополнительные <KIND>_*.xlsx|csv (ключи не должны повторяться)."""
    out = {}
    for path in table.find_all(dirname, kind):
        for k, v in table.read(path).items():
            if k in out:
                raise ValueError('%s: ключ %s уже есть в другой таблице %s' % (path, k, kind))
            out[k] = v
    return out


def credits_text(b):
    return aodenc.decode_ascii(b).replace('{0D}\n', '\n')


def tr_bytes(key, orig_bytes, entry, log, orig=None):
    """Перевод из таблицы → байты; None — оставить оригинал (пусто или ошибка — она в log.errors)."""
    if entry is None:
        return None
    orig_text, tr = entry
    if orig_text != (orig if orig is not None else aodenc.decode_ascii(orig_bytes)):
        log.error(key, 'английский текст в таблице не совпадает с игрой (оригинал правили?)')
        return None
    if not tr:
        return None
    bad = check_markup(orig_text, tr)
    if bad:
        log.warn('%s: %s' % (key, bad))
    try:
        return aodenc.encode(tr)
    except ValueError as e:
        log.error(key, str(e))
        return None


class BuildLog:
    """Итог сборки. errors — (ключ или имя картинки, ошибка): эти строки/картинки остались как в оригинале;
    warnings — собрано, но стоит посмотреть; sp — переводы архива СП (для отчёта)."""

    def __init__(self):
        self.errors, self.warnings, self.sp = [], [], []

    def error(self, key, msg):
        self.errors.append((key, msg))

    def warn(self, msg):
        self.warnings.append(msg)


def make_yo(f, lower):
    """Ё/ё из Е/е: две точки над буквой (над строкой, если места нет — вплотную, как бреве у Й)."""
    w, h, y0 = f['w'], f['h'], f['y0']
    pix = f['pix']
    colors = [c for c in pix if c]
    main = max(set(colors), key=colors.count)
    gap = 1 if y0 >= 2 else 0
    up = 1 + gap
    ny0 = y0 - up
    if ny0 < 0:
        ny0, up = 0, y0
    assert up >= 1, 'у Е нет места сверху'
    dot = 2 if w >= 8 else 1
    row = bytearray(w)
    for x in (w // 4, w - w // 4 - dot):
        for k in range(dot):
            if 0 <= x + k < w:
                row[x + k] = main
    new = bytes(row) + bytes(w) * (up - 1) + pix
    return d3gr.make_frame(f['x0'], ny0, w, h + up, new)


# Шрифт 7 — руны (сообщения волшебных табличек и т.п.): кириллица = руна латинской буквы по созвучию
RUNE_FONT = 7
RUNES = dict(zip('АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ', 'ABVGDEEZZIJKLMNOPRSTUFHCCSWQYXEJJ'))


def normal(f):
    return d3gr.make_frame(f['x0'], f['y0'], f['w'], f['h'], f['pix']) if f['type'] == 2 else f['raw']


def build_font(n, en_r, ru_r):
    ef = d3gr.frames(en_r)
    assert len(ef) == 128
    empty = ef[0]['raw']
    out = [f['raw'] for f in ef] + [empty] * 128
    if n == RUNE_FONT:
        for cyr, lat in RUNES.items():
            out[cyr.encode('cp866')[0]] = ef[ord(lat)]['raw']
            out[cyr.lower().encode('cp866')[0]] = ef[ord(lat.lower())]['raw']
    elif ru_r is not None:
        rf = d3gr.frames(ru_r)
        for code, ch in rusenc.DEC.items():
            out[ch.encode('cp866')[0]] = normal(rf[code])
        out[0xF0] = make_yo(rf[0x45], False)
        out[0xF1] = make_yo(rf[0x65], True)
    return d3gr.build(en_r[:0x1C], out)


def patch_bytes(data, off, old, new, what):
    old, new = bytes.fromhex(old), bytes.fromhex(new)
    cur = bytes(data[off:off + len(old)])
    if cur == new:
        return
    if cur != old:
        raise ValueError('%s: по 0x%X ожидались %s, а там %s' % (what, off, old.hex(), cur.hex()))
    data[off:off + len(new)] = new


def font_resources(args, en1):
    """Шрифты 256 глифов: готовые FONT_XX.D3GR из --font-dir (репозиторий: data/fonts) или собранные из английских
    + кириллицы RES.001 версии 2013 (--fonts)."""
    if args.font_dir:
        out = {}
        for n in FONTS:
            p = os.path.join(args.font_dir, 'FONT_%02X.D3GR' % n)
            if not os.path.exists(p):
                raise ValueError('нет шрифта %s' % p)
            out[n] = open(p, 'rb').read()
            if len(d3gr.frames(out[n])) != 256:
                raise ValueError('%s: не 256 глифов' % p)
        return out
    src = resmod.load(args.fonts) if args.fonts else None
    return {n: build_font(n, en1[n], src[n] if src is not None else None) for n in FONTS}


def build(args, log=None):
    """Сборка: ошибка в строке/картинке перевода сборку не останавливает — она в log.errors, а в игре остаётся
    оригинал; ValueError — собрать нельзя (повреждённый архив, не та версия игры, нет шрифтов)."""
    log = log or BuildLog()
    out_data = os.path.join(args.out, 'DATA')
    os.makedirs(out_data, exist_ok=True)
    images = args.images
    if args.sp_zip:
        import tempfile
        import atexit
        tmp = tempfile.mkdtemp()
        atexit.register(shutil.rmtree, tmp, True)
        tabs, sp_images = load_sp_zip(args.sp_zip, tmp, log)
        images = images or sp_images
    else:
        tabs = {k: load_table(args.tables, k) for k in KINDS}

    # RES.000
    en = resmod.load(os.path.join(args.game, 'DATA', 'RES.000'))
    res0 = resmod.Resources(en)
    res0.pad = en.pad
    used = set()
    for i, r in enumerate(en):
        key = 'RES0:%04X' % i
        if key not in tabs['TEXT']:
            continue
        used.add(key)
        b = tr_bytes(key, r.rstrip(b'\0'), tabs['TEXT'][key], log)
        if b is not None:
            res0[i] = b + b'\0'
    resmod.save(os.path.join(out_data, 'RES.000'), res0)

    # RES.001: шрифты и подсказки
    en1 = resmod.load(os.path.join(args.game, 'DATA', 'RES.001'))
    res1 = resmod.Resources(en1)
    res1.pad = en1.pad
    built = font_resources(args, en1)
    for n in FONTS:
        res1[n] = built[n]
    font_png = args.font_png or args.font_dir  # атласы банка СП рядом с готовыми шрифтами — правки поверх них
    for n in FONTS:
        if n in aodfont.DERIVED:
            continue  # перекраски — всегда из основы (атлас 21 в банке — только для редактора графики)
        png = os.path.join(font_png, 'FONT_%02X.png' % n) if font_png else None
        if png and os.path.exists(png):
            try:
                res1[n] = aodfont.import_atlas(png, res1[n], aodfont.game_palette(res1))
            except ValueError as e:
                raise ValueError('шрифт %s: %s' % (png, e))
    for n, base in aodfont.DERIVED.items():  # перекраски: из основы, если свой атлас варианта не дан
        if res1[base] != built[base]:
            res1[n] = aodfont.recolor(res1[base], res1[n], aodfont.color_map(built[base], built[n]))
    for i in sorted(CUTSCENE):
        key = 'RES0:%04X' % i
        if res0[i] != en[i]:
            text = aodenc.decode(res0[i].rstrip(b'\0'))
            wide, many = sub_problems(res1[SUB_FONT], text)
            for n, w, ln in wide:
                log.warn('%s: субтитр, строка %d шире экрана (%d > %d px): %s' % (key, n, w, SUB_WIDTH, ln))
            if many:
                log.warn('%s: субтитр, строк больше %d' % (key, SUB_LINES))
    for i, r in enumerate(en1):
        reg = resmod.parse_regions(r)
        if not reg:
            continue
        new = {}
        for o, s in reg['strings']:
            key = 'RES1:%02X:%03X' % (i, o)
            if key in tabs['UI']:
                used.add(key)
                b = tr_bytes(key, s, tabs['UI'][key], log)
                if b is not None:
                    new[o] = b
        try:
            res1[i] = resmod.build_regions(reg, new)
        except ValueError as e:
            for o in new:
                log.error('RES1:%02X:%03X' % (i, o), 'подсказки ресурса RES1:%02X не собраны: %s' % (i, e))
    # картинки (PNG RES<файл>_<ресурс>_<кадр>.png)
    if images:
        reps = aodimg.load_replacements(images)
        by_file = {1: res1}
        for fno in sorted({f for f, _ in reps} - {1}):
            p = os.path.join(args.game, 'DATA', 'RES.%03d' % fno)
            if os.path.exists(p):
                by_file[fno] = resmod.load(p)
        img_errors = []
        aodimg.apply(by_file, images, aodimg.palette(os.path.join(args.game, 'DATA')), log=print, errors=img_errors)
        for name, e in img_errors:
            log.error(name, e)
        for fno, res in by_file.items():
            if fno != 1:
                resmod.save(os.path.join(out_data, 'RES.%03d' % fno), res)
        print('картинок в каталоге: %d (неизменённые не трогаются)' % sum(len(v) for v in reps.values()))
    resmod.save(os.path.join(out_data, 'RES.001'), res1)

    # ANVIL.EXE
    le = LE(args.exe)
    data = bytearray(le.data)
    for va, old, new in FONT_PATCH:
        patch_bytes(data, le.va2file(va), old, new, 'шрифт VA 0x%X (нужен ANVIL.EXE 1.1b95)' % va)
    off = le.va2file(fix_voice_skip.VA)
    patch_bytes(data, off, fix_voice_skip.OLD.hex(), fix_voice_skip.new_code().hex(), 'пропуск реплик')
    strs = exe_strings(le)
    exe_tr = {}
    for va, s in strs.items():
        key = 'EXE:%05X' % va
        if key not in tabs['EXE']:
            continue
        used.add(key)
        b = tr_bytes(key, s, tabs['EXE'][key], log)
        if b is None:
            continue
        if signature(tabs['EXE'][key][0])[4] != signature(tabs['EXE'][key][1])[4]:
            log.error(key, 'подстановки %d/%s не совпадают с оригиналом (printf испортит память)')
            continue
        if va in EXE_BUFFERS:
            worst = len(b) + b.count(b'%d') * (NUM_WIDTH - 2)
            if worst >= EXE_BUFFERS[va]:
                log.error(key, 'длиннее буфера: с числами до %d байт, в буфер влезает %d' % (worst + 1, EXE_BUFFERS[va] - 1))
                continue
        exe_tr[va] = b
    for grp in EXE_SAME:
        if len({exe_tr.get(va, strs[va]) for va in grp}) > 1:
            keys = ', '.join('EXE:%05X' % va for va in grp)
            for va in grp:
                if exe_tr.pop(va, None) is not None:
                    log.error('EXE:%05X' % va, 'переводы %s должны совпадать (игра сравнивает их текст)' % keys)
    tail, retarget = bytearray(), {}
    for va, b in exe_tr.items():
        s = strs[va]
        if len(b) <= len(s):
            o = le.va2file(va)
            assert le.va2file(va + len(s)) == o + len(s)
            data[o:o + len(s)] = b + b'\0' * (len(s) - len(b))
        else:  # длиннее — в конец объекта 2, ссылки перенаправляются
            retarget[va] = len(tail)
            tail += b + b'\0'
    if tail:
        _, start = lewrite.rebuild(bytes(data), bytes(tail))
        data, _ = lewrite.rebuild(bytes(data), bytes(tail), {va: start + o for va, o in retarget.items()})
        print('EXE: перенесено строк %d (%d байт) в конец данных' % (len(retarget), len(tail)))
    open(os.path.join(args.out, 'ANVIL.EXE'), 'wb').write(data)

    # CREDITS.TXT
    cb = open(os.path.join(args.game, 'DATA', 'CREDITS.TXT'), 'rb').read()
    entry = tabs['CREDITS'].get('CREDITS')
    if entry:
        used.add('CREDITS')
        b = tr_bytes('CREDITS', cb, entry, log, credits_text(cb))
        if b is not None:
            cb = b.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
    open(os.path.join(out_data, 'CREDITS.TXT'), 'wb').write(cb)

    for k in KINDS:
        for key in sorted(set(tabs[k]) - used):
            log.error(key, 'такой строки нет в игре (ключ из другой версии?)')
    return log


def make_fonts(args):
    """Готовые шрифты для репозитория: английские глифы + кириллица RES.001 версии 2013 → FONT_XX.D3GR."""
    en1 = resmod.load(os.path.join(args.game, 'DATA', 'RES.001'))
    src = resmod.load(args.fonts)
    os.makedirs(args.out, exist_ok=True)
    for n in FONTS:
        open(os.path.join(args.out, 'FONT_%02X.D3GR' % n), 'wb').write(build_font(n, en1[n], src[n]))
    print('шрифтов: %d → %s' % (len(FONTS), args.out))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    e = sub.add_parser('export')
    e.add_argument('--game', required=True, help='каталог оригинальной игры (DATA/RES.000…)')
    e.add_argument('--exe', required=True, help='ANVIL.EXE 1.1b95')
    e.add_argument('--rus', help='каталог русской версии 2013 (переводы в колонку B)')
    e.add_argument('--out', required=True)
    e.add_argument('--format', choices=('xlsx', 'csv'), default='xlsx')
    b = sub.add_parser('build')
    b.add_argument('--game', required=True)
    b.add_argument('--exe', required=True, help='ANVIL.EXE 1.1b95')
    fnt = b.add_mutually_exclusive_group()
    fnt.add_argument('--font-dir', help='готовые шрифты FONT_XX.D3GR (data/fonts); FONT_XX.png рядом — правки из банка СП')
    fnt.add_argument('--fonts', help='RES.001 с кириллицей (русская версия) — источник глифов')
    b.add_argument('--images', help='каталог с RES<файл>_<ресурс>_<кадр>.png (aodimg.py) — замена картинок')
    b.add_argument('--font-png', help='каталог с атласами FONT_XX.png (aodfont.py, банк шрифтов СП) — глифы заменяют собранные')
    src = b.add_mutually_exclusive_group(required=True)
    src.add_argument('--tables', help='каталог с TEXT/UI/EXE/CREDITS .xlsx или .csv')
    src.add_argument('--sp-zip', help='архив проекта из СП (токен выгрузки): тексты по ключам, картинки из графического перевода')
    b.add_argument('--out', required=True)
    f = sub.add_parser('fonts', help='готовые шрифты 256 глифов (FONT_XX.D3GR) для data/fonts')
    f.add_argument('--game', required=True)
    f.add_argument('--fonts', required=True, help='RES.001 русской версии 2013')
    f.add_argument('--out', required=True)
    args = ap.parse_args()
    try:
        if args.cmd == 'export':
            export(args)
        elif args.cmd == 'fonts':
            make_fonts(args)
        else:
            log = build(args)
            for w in log.warnings:
                print('предупреждение:', w)
            for k, e in log.errors:
                print('ОШИБКА %s: %s' % (k, e))
            print('готово: %s (ошибок: %d — эти строки остались в оригинале; предупреждений: %d)'
                  % (args.out, len(log.errors), len(log.warnings)))
            if log.errors:
                sys.exit(2)
    except ValueError as e:
        sys.exit('ошибка: %s' % e)


if __name__ == '__main__':
    main()
