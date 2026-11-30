"""Проверки aodtext: python -I test_aodtext.py <игра> <ANVIL.EXE 1.1b95> <каталог таблиц csv>
1) пустой перевод → RES.000 и CREDITS.TXT байт в байт;
2) все строки EXE удлинены → каждый фиксап, указывавший на строку, указывает на её перевод; прочие фиксапы,
   код и данные не изменились (кроме патчей)."""
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aodenc  # noqa: E402
import aodtext  # noqa: E402
import table  # noqa: E402
from le import LE  # noqa: E402

game, exe, tabdir = sys.argv[1:4]
tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'aodtext.py')
tmp = tempfile.mkdtemp()
try:
    rows = {k: table.read(table.find(tabdir, k)) for k in aodtext.KINDS}
    # 1) пустой перевод
    d1 = os.path.join(tmp, 'empty')
    os.makedirs(d1)
    for k, t in rows.items():
        table.write(os.path.join(d1, k + '.csv'), [(o, '', key, '') for key, (o, _) in t.items()])
    out1 = os.path.join(tmp, 'b1')
    subprocess.run([sys.executable, '-I', tool, 'build', '--game', game, '--exe', exe, '--tables', d1, '--out', out1],
                   check=True, stdout=subprocess.DEVNULL)
    for f in ('RES.000', 'CREDITS.TXT'):
        assert open(os.path.join(out1, 'DATA', f), 'rb').read() == open(os.path.join(game, 'DATA', f), 'rb').read(), f
    print('пустой перевод: RES.000, CREDITS.TXT байт в байт — ок')

    # 2) удлинённые строки EXE
    d2 = os.path.join(tmp, 'long')
    os.makedirs(d2)
    exe_rows = []
    want = {}
    for key, (o, _) in rows['EXE'].items():
        va = int(key[4:], 16)
        tr = o if va in aodtext.EXE_BUFFERS else o + ' [удлинённая строка %05X]' % va
        if any(va in g for g in aodtext.EXE_SAME):
            tr = o + ' [одинаково]'
        exe_rows.append((o, tr, key, ''))
        want[va] = aodenc.encode(tr)
    table.write(os.path.join(d2, 'EXE.csv'), exe_rows)
    out2 = os.path.join(tmp, 'b2')
    subprocess.run([sys.executable, '-I', tool, 'build', '--game', game, '--exe', exe, '--tables', d2, '--out', out2],
                   check=True)
    a, b = LE(exe), LE(os.path.join(out2, 'ANVIL.EXE'))
    bysrc_a = {s: t for s, t, *_ in a.fixrecs}
    bysrc_b = {s: t for s, t, *_ in b.fixrecs}
    assert set(bysrc_a) == set(bysrc_b)
    moved = 0
    for s, t in bysrc_a.items():
        if t in want:
            got = bytes(b.read(bysrc_b[s], len(want[t]) + 1))
            assert got == want[t] + b'\0', (hex(s), hex(t), got)
            moved += bysrc_b[s] != t
        else:
            assert bysrc_b[s] == t, hex(s)
    patched = {va + k for va, old, new in aodtext.FONT_PATCH for k in range(len(bytes.fromhex(old)))}
    patched |= {aodtext.fix_voice_skip.VA + k for k in range(len(aodtext.fix_voice_skip.OLD))}
    srcs = {s + k for s in bysrc_a for k in range(4)}
    ca, cb = a.mem[1][1], b.mem[1][1]
    diff = [0x10000 + i for i in range(0x439A9) if ca[i] != cb[i] and 0x10000 + i not in patched and 0x10000 + i not in srcs]
    assert not diff, [hex(x) for x in diff[:10]]
    print('удлинение строк EXE: %d ссылок перенаправлено, остальное не изменилось — ок' % moved)
finally:
    shutil.rmtree(tmp)
