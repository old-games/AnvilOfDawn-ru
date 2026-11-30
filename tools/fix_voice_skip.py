"""Anvil of Dawn 1.1b95: клик по озвученной реплике больше не проматывает её остаток.

Длинную реплику игра (функция 0x361EC) делит на предложения и показывает их по очереди
(0x36064); при озвучке время предложения — доля длины звука. Клик останавливает звук,
а 0x36064 выходит сразу, если звук задан, но не играет, — поэтому оставшиеся
предложения проскакивали. Патч: перед показом предложения, если звук уже не играет,
передаём «нет звука» (ecx = 0) — дальше предложения ждут клика или своего времени,
как при выключенном звуке.

python3 -I fix_voice_skip.py <путь>/ANVIL.EXE   (бэкап <путь>/ANVIL.EXE.orig)
"""
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from le import LE  # noqa: E402

VA = 0x3651B  # до call 0x36064 по 0x3653B
IS_PLAYING = 0x3D51C

OLD = bytes.fromhex(
    '0fb65c2428'  # movzx ebx, byte [esp+28h]
    '0fb6742424'  # movzx esi, byte [esp+24h]
    '89e9'  # mov ecx, ebp
    '89f2'  # mov edx, esi
    'eb10'  # jmp 3653Bh
    '0fb65c242c'  # 3652B: movzx ebx, byte [esp+2Ch]   (сюда je из 36505: звука нет)
    '0fb6542430'  # movzx edx, byte [esp+30h]
    '8b442410'  # mov eax, [esp+10h]
    '89e9'  # mov ecx, ebp
)


def new_code():
    call = struct.pack('<i', IS_PLAYING - (VA + 3 + 5))
    code = (
        bytes.fromhex('50')  # 3651B push eax          ; доля времени
        + bytes.fromhex('89e8')  # 3651C mov eax, ebp      ; номер звука
        + b'\xe8' + call  # 3651E call IsPlaying       ; eax = 0/1, edx сохраняется
        + bytes.fromhex('f7d8')  # 36523 neg eax
        + bytes.fromhex('21e8')  # 36525 and eax, ebp      ; звук или 0
        + bytes.fromhex('91')  # 36527 xchg eax, ecx
        + bytes.fromhex('58')  # 36528 pop eax
        + bytes.fromhex('eb06')  # 36529 jmp 36531h
        + bytes.fromhex('8b442410')  # 3652B mov eax, [esp+10h] ; звука нет (ebp = 0)
        + bytes.fromhex('31c9')  # 3652F xor ecx, ecx
        + bytes.fromhex('0fb65c242c')  # 36531 movzx ebx, byte [esp+2Ch] (= [esp+28h])
        + bytes.fromhex('0fb6542430')  # 36536 movzx edx, byte [esp+30h] (= [esp+24h])
    )
    assert len(code) == len(OLD)
    assert code[0x3652B - VA:0x3652B - VA + 4] == bytes.fromhex('8b442410')
    return code


def main(path):
    le = LE(path)
    assert not [s for s, _, _ in le.fixups if VA - 4 < s < VA + len(OLD)], 'фиксапы в месте патча'
    off = le.va2file(VA)
    assert le.va2file(VA + len(OLD) - 1) == off + len(OLD) - 1
    data = bytearray(open(path, 'rb').read())
    new = new_code()
    cur = bytes(data[off:off + len(OLD)])
    if cur == new:
        print('уже пропатчен')
        return
    assert cur == OLD, 'неожиданные байты: ' + cur.hex()
    if not os.path.exists(path + '.orig'):
        shutil.copy2(path, path + '.orig')
    data[off:off + len(OLD)] = new
    open(path, 'wb').write(data)
    print('VA %X, файл 0x%X, %d байт' % (VA, off, len(OLD)))
    print('было:  ' + OLD.hex(' '))
    print('стало: ' + new.hex(' '))


if __name__ == '__main__':
    main(sys.argv[1])
