"""Таблицы перевода: A оригинал, B перевод, C ключ, D пояснение (как в «Системе Переводчик»).
.xlsx — без заголовка (для СП), .csv — с заголовком original,translation,key,note."""
import csv
import os

HEADER = ['original', 'translation', 'key', 'note']


def write(path, rows):
    """rows: [(original, translation, key, note)]"""
    if path.endswith('.csv'):
        with open(path, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(rows)
        return
    import openpyxl
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    wb = openpyxl.Workbook()
    ws = wb.active
    for r in rows:
        for v in r:
            if v and ILLEGAL_CHARACTERS_RE.search(v):
                raise ValueError('недопустимый для XLSX символ в %r' % v)
        ws.append(list(r))
    ws.column_dimensions['A'].width = 60
    ws.column_dimensions['B'].width = 60
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 40
    wb.save(path)


def read(path):
    """→ {key: (original, translation)}"""
    rows = []
    if path.endswith('.csv'):
        with open(path, newline='', encoding='utf-8') as f:
            r = csv.reader(f)
            head = next(r)
            assert head[:3] == HEADER[:3], head
            rows = [row + [''] * (4 - len(row)) for row in r]
    else:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True)
        for row in wb.active.iter_rows(values_only=True):
            row = ['' if v is None else str(v) for v in row] + [''] * 4
            rows.append(row[:4])
    out = {}
    for orig, tr, key, _note in rows:
        if not key:
            continue
        if key in out:
            raise ValueError('%s: ключ %s повторяется' % (path, key))
        out[key] = (orig.replace('\r\n', '\n').replace('\r', '\n'), tr.replace('\r\n', '\n').replace('\r', '\n'))
    return out


def find(dirname, kind):
    """data/<KIND>.xlsx или .csv (оба сразу — ошибка); None, если нет."""
    found = [os.path.join(dirname, kind + ext) for ext in ('.xlsx', '.csv')
             if os.path.exists(os.path.join(dirname, kind + ext))]
    if len(found) > 1:
        raise ValueError('есть и %s, и %s' % tuple(found))
    return found[0] if found else None


def find_all(dirname, kind):
    """<KIND>.xlsx|csv и <KIND>_*.xlsx|csv."""
    import glob
    base = find(dirname, kind)
    extra = sorted(p for ext in ('xlsx', 'csv') for p in glob.glob(os.path.join(dirname, '%s_*.%s' % (kind, ext))))
    return ([base] if base else []) + extra
