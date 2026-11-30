"""Спрайты D3GR (шрифты RES.001: 0–7, 0x20, 0x21, 0xC7, 0xC8, 0xE0–0xE3).
Заголовок: 'D3GR', u32 флаги, u32 начало данных кадров (+8) = 0x1C + 4·число кадров, нули, u16 число кадров (+0x18),
u16 0, u32 смещения кадров от начала данных (+0x1C).
Кадр: u32 размер (с заголовком 16 байт), u32 тип (2 — растр, 1/3 — пустой), u16 x0, u16 y0, u16 высота, u16 ширина,
пиксели по строкам (индексы палитры, 0 — прозрачный).
Тип — биты: 1 — пустой, 2 — растр, 4 — растр сжат (распаковщик 0x12D54, см. decompress)."""
import struct


def frames(r):
    cnt = struct.unpack_from('<H', r, 0x18)[0]
    doff = struct.unpack_from('<I', r, 8)[0]
    offs = struct.unpack_from('<%dI' % cnt, r, 0x1C)
    out = []
    for c in range(cnt):
        o = doff + offs[c]
        size, t, x0, y0, h, w = struct.unpack_from('<IIHHHH', r, o)
        if t & 4:
            pix = decompress(r[o + 16:o + size], w * h)
        elif t & 2:
            pix = bytes(r[o + 16:o + 16 + w * h])  # в шрифтах перевода 1997 поле размера бывает больше w·h
        else:
            pix = b''
        out.append(dict(type=t, x0=x0, y0=y0, w=w, h=h, pix=pix, raw=bytes(r[o:o + size])))
    return out


def make_frame(x0, y0, w, h, pix, t=2):
    assert len(pix) == w * h
    return struct.pack('<IIHHHH', 16 + len(pix), t, x0, y0, h, w) + bytes(pix)


def build(header, raw_frames):
    """header — первые 0x1C байт исходного ресурса (флаги и пр. сохраняются)."""
    cnt = len(raw_frames)
    doff = 0x1C + 4 * cnt
    h = bytearray(header[:0x1C])
    struct.pack_into('<I', h, 8, doff)
    struct.pack_into('<H', h, 0x18, cnt)
    offs, data = [], bytearray()
    for f in raw_frames:
        offs.append(len(data))
        data += f
    return bytes(h) + struct.pack('<%dI' % cnt, *offs) + bytes(data)


def decompress(data, size):
    """Тип 4 (0x12D54): u32 число лексем, u32 пропуск в выходе (нули), затем по 16 лексем на u16 флагов (с бита 0):
    0 — литерал u16 (два пикселя), 1 — u16 ссылка: длина (t >> 13) + 2 слова, назад на (t & 0x1FFF)·2 байт."""
    n, skip = struct.unpack_from('<II', data, 0)
    out = bytearray(skip)
    pos = 8
    while n:
        flags = struct.unpack_from('<H', data, pos)[0]
        pos += 2
        for bit in range(16):
            t = struct.unpack_from('<H', data, pos)[0]
            pos += 2
            if flags >> bit & 1:
                ln, dist = ((t >> 13) + 2) * 2, (t & 0x1FFF) * 2
                for k in range(ln):
                    out.append(out[-dist])
            else:
                out += struct.pack('<H', t)
            n -= 1
            if not n:
                break
    if len(out) < size:
        out += bytes(size - len(out))
    return bytes(out[:size])


def compress(pix):
    """Сжатие в формат типа 4 (жадный поиск совпадений по словам)."""
    if len(pix) % 2:
        pix += b'\0'
    words = [pix[i:i + 2] for i in range(0, len(pix), 2)]
    skip = 0  # в игре пропуск всегда 0 (буфер вывода может быть не обнулён)
    toks = []
    index = {}
    i = skip
    while i < len(words):
        best_len, best_d = 0, 0
        key = b''.join(words[i:i + 2])
        for j in reversed(index.get(key, [])[-64:]):
            d = i - j
            if d > 0x1FFF:
                break
            ln = 0
            while ln < 9 and i + ln < len(words) and words[j + ln] == words[i + ln]:
                ln += 1
            if ln > best_len:
                best_len, best_d = ln, d
                if ln == 9:
                    break
        step = best_len if best_len >= 2 else 1
        if best_len >= 2:
            toks.append((1, (best_len - 2) << 13 | best_d))
        else:
            toks.append((0, words[i]))
        for k in range(i, i + step):
            index.setdefault(b''.join(words[k:k + 2]), []).append(k)
        i += step
    # хвост из нулей можно не писать (буфер вывода дополняется нулями) — не используем, пишем всё
    out = bytearray(struct.pack('<II', len(toks), skip * 2))
    for g in range(0, len(toks), 16):
        grp = toks[g:g + 16]
        out += struct.pack('<H', sum(1 << b for b, (f, _) in enumerate(grp) if f))
        for f, v in grp:
            out += struct.pack('<H', v) if f else v
    return bytes(out)
