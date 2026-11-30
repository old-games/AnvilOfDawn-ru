"""Кодировка русской версии (шрифт перевода 1997/2013): кириллица поверх латиницы.
А–Ъ = 0x40–0x5A, Ы Ь Э Ю Я = 0x16–0x1A, а–ъ = 0x60–0x7A, ы ь э ю я = 0x1B–0x1F; Ё/ё нет.
Остальные байты (0x20–0x3F, 0x5B–0x5F, 0x7B–0x7F) — как в ASCII. Латиницы нет."""
UP = 'АБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЩЪ'
LO = UP.lower()
DEC = {}
for i, c in enumerate(UP):
    DEC[0x40 + i] = c
for i, c in enumerate(LO):
    DEC[0x60 + i] = c
for i, c in enumerate('ЫЬЭЮЯ'):
    DEC[0x16 + i] = c
for i, c in enumerate('ыьэюя'):
    DEC[0x1B + i] = c


def decode(b):
    return ''.join(DEC.get(x, chr(x) if 0x20 <= x < 0x7F or x in (9, 10) else '{%02X}' % x) for x in b)


import re

_UPPER = set(range(0x40, 0x5B)) | set(range(0x16, 0x1B))
_LOWER = set(range(0x60, 0x7B)) | set(range(0x1B, 0x20))
_PREFIX = re.compile(rb'(?:\{[A-Z]\} ?|/[A-Z]?[0-9]? ?)+')


def decode_markup(b, en):
    """Русская строка старой версии → текст; разметка восстанавливается латиницей по английской строке `en`:
    `{X}`, префиксы `/A1` в начале, `%d`; `@` (0x40, совпадает с «А») — только если в `en` есть `@`."""
    out = []
    i = 0
    has_at = b'@' in en
    specs = set(re.findall(rb'%[-+#0-9.]*[a-zA-Z]', en))
    mp = _PREFIX.match(en)
    if mp:
        p = mp.group(0).rstrip(b' ')
        if b.startswith(p):
            out.append(p.decode())
            i = len(p)
    while i < len(b):
        x = b[i]
        if x == 0x7B and i + 2 < len(b) and b[i + 2] == 0x7D and 0x41 <= b[i + 1] <= 0x5A:
            out.append(b[i:i + 3].decode())
            i += 3
            continue
        if x == 0x25:
            m = re.match(rb'%[-+#0-9.]*[a-zA-Z]', b[i:])
            if m and m.group(0) in specs:
                out.append(m.group(0).decode())
                i += m.end()
                continue
        if x == 0x40 and has_at:
            nxt = b[i + 1] if i + 1 < len(b) else None
            prev = b[i - 1] if i else None
            if nxt is None or nxt in _UPPER or (prev is not None and prev != 0x20 and nxt in _LOWER):
                out.append('@')
                i += 1
                continue
        out.append(decode(bytes([x])))
        i += 1
    return ''.join(out)
