"""Кодировка текста перевода Anvil of Dawn.

В игре: ASCII 0x20–0x7E как в оригинале (латиница сохраняется), кириллица — CP866
(А–Я 0x80–0x9F, а–п 0xA0–0xAF, р–я 0xE0–0xEF, Ё 0xF0, ё 0xF1); шрифты расширены до 256 глифов.
В таблицах: обычный текст; байты вне ASCII и кириллицы (и \r) — `{XX}` (две hex-цифры),
разметка игры (`{N}`, `/A1`, `}`, `@`, `%d`) — как в оригинале.
"""
import re

ESC = re.compile(r'\{([0-9A-F]{2})\}')

# Типографика, которой нет в шрифтах
TYPOGRAPHY = {
    '«': '"', '»': '"', '„': '"', '“': '"', '”': '"',
    '‘': "'", '’': "'",
    '—': '-', '–': '-', '−': '-',
    '…': '...',
    ' ': ' ',
}


def is_cyr(ch):
    return 'А' <= ch <= 'я' or ch in 'Ёё'


def decode(b):
    """Байты игры → текст таблицы."""
    out = []
    for x in b:
        if 0x20 <= x < 0x7F or x in (9, 10):
            out.append(chr(x))
        elif 0x80 <= x <= 0xAF or 0xE0 <= x <= 0xF1:
            out.append(bytes([x]).decode('cp866'))
        else:
            out.append('{%02X}' % x)
    return ''.join(out)


def decode_ascii(b):
    """Оригинальный (английский) текст: всё вне ASCII — `{XX}`."""
    return ''.join(chr(x) if 0x20 <= x < 0x7F or x in (9, 10) else '{%02X}' % x for x in b)


def encode(s):
    """Текст таблицы → байты игры. ValueError при недопустимом символе."""
    out = bytearray()
    i = 0
    while i < len(s):
        m = ESC.match(s, i)
        if m:
            out.append(int(m.group(1), 16))
            i = m.end()
            continue
        ch = s[i]
        ch = TYPOGRAPHY.get(ch, ch)
        for c in ch:
            if c in '\n\t' or ' ' <= c <= '~':
                out.append(ord(c))
            elif is_cyr(c):
                out += c.encode('cp866')
            else:
                raise ValueError('символ %r (U+%04X) не поддерживается шрифтом' % (c, ord(c)))
        i += 1
    return bytes(out)
