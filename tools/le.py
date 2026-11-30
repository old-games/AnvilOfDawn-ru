"""Загрузчик LE (DOS/4G): объекты в плоский образ с применёнными фиксапами.

python le.py EXE dis VA N      — дизассемблировать N инструкций с VA
python le.py EXE va2file VA    — смещение в файле
python le.py EXE xref VA       — фиксапы/относительные переходы, ссылающиеся на VA
"""
import struct, sys


class LE:
    def __init__(self, path):
        d = self.data = open(path, 'rb').read()
        le = d.find(b"LE\x00\x00")
        self.stub = next(p for p in range(le - 2, -1, -2) if d[p:p+2] == b"MZ" and struct.unpack_from("<I", d, p + 0x3C)[0] + p == le)
        self.le = le
        f = lambda o: struct.unpack_from('<I', d, le + o)[0]
        self.pgsize = f(0x28)
        npages = f(0x14)
        lastpage = f(0x2C)
        datapages = f(0x80) + self.stub
        ot = le + f(0x40)
        self.objs = []
        for i in range(f(0x44)):
            vs, base, fl, pmi, pmn, _ = struct.unpack_from('<6I', d, ot + i * 24)
            self.objs.append((vs, base, fl, pmi, pmn))
        pm = le + f(0x48)
        fixpage = le + f(0x68)
        fixrec = le + f(0x6C)
        self.page_file = {}
        self.page_va = {}
        self.mem = {}
        self.fixups = []  # (src_va, target_va, тип)
        self.fixrecs = []  # (src_va, target_va, объект цели, файловое смещение поля смещения цели, размер поля)
        for oi, (vs, base, fl, pmi, pmn) in enumerate(self.objs):
            buf = bytearray(max(vs, pmn * self.pgsize))
            for k in range(pmn):
                p = pmi + k  # 1-based
                hi, lo, flags = struct.unpack_from('>HBB', d, pm + (p - 1) * 4)
                num = (hi << 8) | lo
                off = datapages + (num - 1) * self.pgsize
                size = lastpage if p == npages else self.pgsize
                buf[k * self.pgsize:k * self.pgsize + size] = d[off:off + size]
                self.page_file[p] = off
                self.page_va[p] = base + k * self.pgsize
            self.mem[oi + 1] = (base, buf)
        for p in range(1, npages + 1):
            a, b = struct.unpack_from('<II', d, fixpage + (p - 1) * 4)
            pos = fixrec + a
            end = fixrec + b
            pva = self.page_va[p]
            while pos < end:
                src, flg = d[pos], d[pos + 1]
                pos += 2
                if src & 0x20:
                    cnt = d[pos]; pos += 1
                    offs = None
                else:
                    so = struct.unpack_from('<h', d, pos)[0]; pos += 2
                assert flg & 3 == 0, hex(flg)
                if flg & 0x40:
                    obj = struct.unpack_from('<H', d, pos)[0]; pos += 2
                else:
                    obj = d[pos]; pos += 1
                stype = src & 0xF
                tpos, tsize = pos, 0
                if stype == 2:
                    toff = 0
                elif flg & 0x10:
                    toff = struct.unpack_from('<I', d, pos)[0]; pos += 4; tsize = 4
                else:
                    toff = struct.unpack_from('<H', d, pos)[0]; pos += 2; tsize = 2
                if src & 0x20:
                    lst = struct.unpack_from('<%dh' % cnt, d, pos); pos += 2 * cnt
                else:
                    lst = [so]
                tva = self.mem[obj][0] + toff
                for so in lst:
                    sva = pva + so
                    self.fixups.append((sva, tva, stype))
                    self.fixrecs.append((sva, tva, obj, tpos, tsize))
                    if stype == 7:
                        self._put(sva, struct.pack('<I', tva))
                    elif stype == 8:
                        self._put(sva, struct.pack('<i', tva - (sva + 4)))

    def _put(self, va, b):
        for base, buf in self.mem.values():
            if base <= va < base + len(buf):
                o = va - base
                n = min(len(b), len(buf) - o)
                buf[o:o + n] = b[:n]
                if n < len(b):
                    self._put(va + n, b[n:])
                return

    def read(self, va, n):
        for base, buf in self.mem.values():
            if base <= va < base + len(buf):
                return bytes(buf[va - base:va - base + n])
        raise ValueError(hex(va))

    def va2file(self, va):
        for oi, (vs, base, fl, pmi, pmn) in enumerate(self.objs):
            if base <= va < base + pmn * self.pgsize:
                k = (va - base) // self.pgsize
                return self.page_file[pmi + k] + (va - base) % self.pgsize
        return None

    def dis(self, va, n):
        import capstone
        md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
        md.skipdata = True
        code = self.read(va, n * 15)
        out = []
        for ins in md.disasm(code, va):
            out.append(ins)
            if len(out) >= n:
                break
        return out


if __name__ == '__main__':
    le = LE(sys.argv[1])
    cmd = sys.argv[2]
    if cmd == 'dis':
        for i in le.dis(int(sys.argv[3], 16), int(sys.argv[4])):
            print('%08x  %-24s %s %s' % (i.address, i.bytes.hex(), i.mnemonic, i.op_str))
    elif cmd == 'va2file':
        print(hex(le.va2file(int(sys.argv[3], 16))))


def calls_to(le, target):
    """Адреса инструкций call/jmp rel32 на target в объекте 1."""
    import struct as st
    base, buf = le.mem[1]
    res = []
    for i in range(len(buf) - 5):
        if buf[i] in (0xE8, 0xE9) and base + i + 5 + st.unpack_from('<i', buf, i + 1)[0] == target:
            res.append(base + i)
    return res


def refs_to(le, value):
    """Адреса в объекте 1, где лежит imm32 == value."""
    import struct as st
    base, buf = le.mem[1]
    pat = st.pack('<I', value)
    res, i = [], -1
    b = bytes(buf)
    while True:
        i = b.find(pat, i + 1)
        if i < 0:
            return res
        res.append(base + i)
