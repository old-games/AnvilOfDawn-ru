"""Ресурсы Anvil of Dawn: DATA/RES.NNN = u32 count, count×u32 смещений, данные подряд.
Дескриптор ресурса 0x8FFFRRRR: файл = (d >> 16) & 0x7FFF, номер = d & 0xFFFF (разбор 0x38D28).

python3 -I res.py RES.000 — список ресурсов (текстовые — с содержимым)."""
import os
import struct
import sys


class Resources(list):
    pad = b''  # байты между таблицей смещений и первым ресурсом (в RES.001 — 4 байта)


def load(path):
    d = open(path, 'rb').read()
    n = struct.unpack_from('<I', d, 0)[0]
    offs = list(struct.unpack_from('<%dI' % n, d, 4)) + [len(d)]
    res = Resources(d[offs[i]:offs[i + 1]] for i in range(n))
    res.pad = d[4 + 4 * n:offs[0]] if n else b''
    return res


def save(path, res):
    n = len(res)
    pad = getattr(res, 'pad', b'')
    offs, pos = [], 4 + 4 * n + len(pad)
    for r in res:
        offs.append(pos)
        pos += len(r)
    with open(path, 'wb') as f:
        f.write(struct.pack('<I%dI' % n, n, *offs))
        f.write(pad)
        for r in res:
            f.write(r)


def is_text(r):
    t = r.rstrip(b'\0')
    return bool(t) and all(32 <= c < 127 or c in (9, 10, 13) for c in t)


# Области экрана с подсказками (RES.001 0xCB–0xDD; загрузка 0x27DC4): u16 n, n записей по 13 байт
# (+0 x1, +2 y1, +4 x2, +6 y2, +8 s16 смещение подсказки в пуле или −1, ...), u16 размер пула (≤ 0x800), пул строк с \0.
REGION_POOL_MAX = 0x800


def parse_regions(r):
    if len(r) < 4:
        return None
    n = struct.unpack_from('<H', r, 0)[0]
    p = 2 + 13 * n
    if n == 0 or n >= 100 or p + 2 > len(r):
        return None
    size = struct.unpack_from('<H', r, p)[0]
    if p + 2 + size != len(r):
        return None
    pool = r[p + 2:]
    refs = [struct.unpack_from('<h', r, 2 + 13 * k + 8)[0] for k in range(n)]
    if not all(o == -1 or 0 <= o < size for o in refs):
        return None
    strings, o = [], 0  # (смещение, байты)
    while o < size:
        e = pool.index(b'\0', o)
        strings.append((o, pool[o:e]))
        o = e + 1
    starts = {o for o, _ in strings}
    assert all(o == -1 or o in starts for o in refs)
    return dict(n=n, records=r[2:p], strings=strings)


def build_regions(reg, new_strings):
    """new_strings: {старое смещение: байты}"""
    pool, remap = bytearray(), {}
    for o, s in reg['strings']:
        remap[o] = len(pool)
        pool += new_strings.get(o, s) + b'\0'
    if len(pool) > REGION_POOL_MAX:
        raise ValueError('подсказки области: %d байт, предел %d' % (len(pool), REGION_POOL_MAX))
    rec = bytearray(reg['records'])
    for k in range(reg['n']):
        o = struct.unpack_from('<h', rec, 13 * k + 8)[0]
        if o != -1:
            struct.pack_into('<h', rec, 13 * k + 8, remap[o])
    return struct.pack('<H', reg['n']) + bytes(rec) + struct.pack('<H', len(pool)) + bytes(pool)


if __name__ == '__main__':
    res = load(sys.argv[1])
    f = int(os.path.splitext(sys.argv[1])[1][1:])
    for i, r in enumerate(res):
        if is_text(r):
            print('%08X %s' % (0x80000000 | f << 16 | i, r.rstrip(b'\0').decode().replace('\n', '\\n')[:150]))
        else:
            print('%08X <bin %d>' % (0x80000000 | f << 16 | i, len(r)))
