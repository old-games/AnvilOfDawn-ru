"""Пересборка LE (ANVIL.EXE, DOS/4G) с дописанными в конец объекта 2 данными и перенаправленными фиксапами.

Раскладка ANVIL.EXE 1.1b95: расширитель DOS/4G (MZ) до 0x26654, заглушка MZ, LE с 0x28FEC; таблицы загрузчика
подряд (объекты, карта страниц, резидентные имена, точки входа, таблица страниц фиксапов, записи фиксапов, пустые
импорты), страницы данных — с (заглушка + поле +0x80), до конца файла. Объект 1 — код (68 страниц), объект 2 — данные
(20 страниц файла, дальше BSS и стек до 0x24380). Все фиксапы — 32-битные внутренние (тип 7), запись на источник.

Новые данные кладутся в объект 2 с текущего конца (vsize, выше вершины стека): страницы BSS пишутся нулями,
vsize объекта растёт. Смещения цели в записях — 16 или 32 бита (флаг 0x10), при пересборке выбирается по значению.
"""
import struct

PG = 0x1000


def _u32(d, o):
    return struct.unpack_from('<I', d, o)[0]


def rebuild(data, append=b'', retarget=None):
    """data — исходный EXE; append — байты в конец объекта 2; retarget — {старый VA цели: новый VA}.
    Возвращает (новый EXE, VA начала добавленных данных)."""
    retarget = retarget or {}
    d = bytes(data)
    le = d.find(b'LE\x00\x00')
    stub = next(p for p in range(le - 2, -1, -2) if d[p:p + 2] == b'MZ' and _u32(d, p + 0x3C) + p == le)
    f = lambda o: _u32(d, le + o)
    assert f(0x28) == PG and f(0x44) == 2 and f(0x74) == 0 and f(0x88) == 0 and f(0x98) == 0
    npages, lastpage, datapages = f(0x14), f(0x2C), f(0x80) + stub
    objs = [list(struct.unpack_from('<6I', d, le + f(0x40) + 24 * i)) for i in range(2)]
    (vs1, base1, fl1, pmi1, pmn1, r1), (vs2, base2, fl2, pmi2, pmn2, r2) = objs
    assert pmi1 == 1 and pmi2 == pmn1 + 1 and pmi2 + pmn2 - 1 == npages
    # страницы в порядке карты (проверяем, что карта тождественная)
    pm = le + f(0x48)
    for p in range(1, npages + 1):
        hi, lo, flags = struct.unpack_from('>HBB', d, pm + (p - 1) * 4)
        assert (hi << 8 | lo) == p and flags == 0
    pages = []
    for p in range(1, npages + 1):
        off = datapages + (p - 1) * PG
        pages.append(d[off:off + (lastpage if p == npages else PG)])

    # объект 2: дописываем данные после vsize
    start = (vs2 + 15) & ~15
    new_vs2 = start + len(append) if append else vs2
    obj2 = bytearray(b''.join(pages[pmi2 - 1:]))
    if append:
        obj2 += bytes(start - len(obj2)) if len(obj2) < start else b''
        assert len(obj2) <= start
        obj2 += bytes(start - len(obj2)) + append
    new_pmn2 = (len(obj2) + PG - 1) // PG
    obj2_pages = [bytes(obj2[k * PG:(k + 1) * PG]) for k in range(new_pmn2)]
    new_pages = pages[:pmn1] + obj2_pages
    new_np = len(new_pages)
    new_last = len(new_pages[-1])

    # фиксапы: записи страницы с перенаправлением цели
    fp, fr = le + f(0x68), le + f(0x6C)
    bases = {1: base1, 2: base2}
    page_recs = []
    used = set()
    for p in range(npages):
        a, b = struct.unpack_from('<II', d, fp + p * 4)
        pos, end = fr + a, fr + b
        out = bytearray()
        while pos < end:
            src, flg = d[pos], d[pos + 1]
            assert src == 7 and flg in (0, 0x10), (hex(src), hex(flg))
            so = d[pos + 2:pos + 4]
            obj = d[pos + 4]
            if flg & 0x10:
                toff = _u32(d, pos + 5)
                pos += 9
            else:
                toff = struct.unpack_from('<H', d, pos + 5)[0]
                pos += 7
            tva = bases[obj] + toff
            if tva in retarget:
                used.add(tva)
                tva = retarget[tva]
                obj = 1 if base1 <= tva < base1 + vs1 else 2
                toff = tva - bases[obj]
            if toff > 0xFFFF:
                out += bytes([7, 0x10]) + so + bytes([obj]) + struct.pack('<I', toff)
            else:
                out += bytes([7, 0]) + so + bytes([obj]) + struct.pack('<H', toff)
        page_recs.append(bytes(out))
    missing = set(retarget) - used
    assert not missing, 'нет фиксапов на %s' % ', '.join(hex(x) for x in sorted(missing))
    page_recs += [b''] * (new_np - npages)

    # таблицы загрузчика
    hdr = bytearray(d[le:le + f(0x40)])
    objtab = bytearray()
    objtab += struct.pack('<6I', vs1, base1, fl1, 1, pmn1, r1)
    objtab += struct.pack('<6I', new_vs2, base2, fl2, pmn1 + 1, new_pmn2, r2)
    pagemap = b''.join(struct.pack('>HBB', (p >> 8), p & 0xFF, 0) for p in range(1, new_np + 1))
    names_entry = d[le + f(0x58):le + f(0x68)]  # резидентные имена + точки входа
    assert f(0x50) == f(0x58) and f(0x5C) > f(0x58)
    o_obj = len(hdr)
    o_pm = o_obj + len(objtab)
    o_names = o_pm + len(pagemap)
    o_entry = o_names + (f(0x5C) - f(0x58))
    o_fp = o_names + len(names_entry)
    fixpage = bytearray()
    acc = 0
    for r in page_recs:
        fixpage += struct.pack('<I', acc)
        acc += len(r)
    fixpage += struct.pack('<I', acc)
    o_fr = o_fp + len(fixpage)
    recs = b''.join(page_recs)
    o_imp = o_fr + len(recs)
    loader = bytes(hdr) + bytes(objtab) + pagemap + names_entry + bytes(fixpage) + recs
    # данные страниц — с границы 0x200 от заглушки
    dp_rel = ((le - stub) + len(loader) + 0x1FF) & ~0x1FF
    put = lambda o, v: struct.pack_into('<I', hdr, o, v)
    put(0x14, new_np)
    put(0x2C, new_last)
    put(0x30, len(fixpage) + len(recs) + 1)  # +1 — пустая таблица имён импортируемых процедур (как у WLINK)
    put(0x38, o_imp - o_obj + 1)
    put(0x40, o_obj)
    put(0x48, o_pm)
    put(0x50, o_names)
    put(0x58, o_names)
    put(0x5C, o_entry)
    put(0x68, o_fp)
    put(0x6C, o_fr)
    put(0x70, o_imp)
    put(0x78, o_imp)
    put(0x80, dp_rel)
    loader = bytes(hdr) + bytes(objtab) + pagemap + names_entry + bytes(fixpage) + recs
    out = bytearray(d[:le]) + loader
    out += bytes(stub + dp_rel - len(out))  # в том числе байт пустой таблицы импорта
    for k, pg in enumerate(new_pages):
        out += pg if k == new_np - 1 else pg + bytes(PG - len(pg))
    return bytes(out), base2 + start
