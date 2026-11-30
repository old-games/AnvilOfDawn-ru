"""Сборка русской Anvil of Dawn из архива проекта «Системы Переводчик» (СП) — для CI и тестеров.

  python -I tools/build_sp.py <архив СП .zip или папка> <оригинал .zip> <выход .zip> [--report out.md]

Архив СП — выгрузка проекта по токену (https://translate.old-games.ru/docs/tools/): manifest.json, таблица на
текстовый перевод (вид TEXT/UI/EXE/CREDITS — по ключам, не по названию), папка PNG на графический. Оригинал — ZIP
установленной игры 1.1b95 (ANVIL.EXE после патча 1.1b95 и DATA/ — в корне архива или в одной папке).
Шрифты — из репозитория (data/fonts: FONT_XX.D3GR, правки из банка СП — FONT_XX.png рядом).

Ошибка в строке перевода (символ, которого нет в шрифте, неверные %d, английский текст правили…) или в картинке
сборку не останавливает: строка остаётся английской и попадает в отчёт (Markdown) со ссылкой на фразу в СП.
В отчёте ещё предупреждения (субтитры шире экрана, разметка не как в оригинале).

Код выхода: 0 — собрано, 2 — собрано с ошибками перевода, 1 — не собрано.
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import traceback
import zipfile
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import quote

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
import aodtext  # noqa: E402

SP_URL = 'https://translate.old-games.ru'
REPO = os.path.dirname(TOOLS)


def find_game(root):
    """Каталог игры в распакованном оригинале: тот, где ANVIL.EXE и DATA/RES.000."""
    for d, dirs, files in os.walk(root):
        dirs.sort()
        if 'ANVIL.EXE' in files and os.path.exists(os.path.join(d, 'DATA', 'RES.000')):
            return d
    raise ValueError('в оригинале нет ANVIL.EXE и DATA/RES.000')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def git_revision():
    try:
        return subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True,
                              check=True, cwd=TOOLS).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return '?'


def pack(game, built, out_zip, folder):
    """Игра целиком: файлы сборки вместо оригинальных, остальное как есть, в папке folder."""
    tmp = out_zip + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        for d, dirs, files in os.walk(game):
            dirs.sort()
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(d, f), game)
                src = os.path.join(built, rel)
                z.write(src if os.path.exists(src) else os.path.join(d, f), os.path.join(folder, rel))
    os.replace(tmp, out_zip)


def cell(text):
    return str(text).replace('|', '\\|').replace('\n', ' ')


def render(log, *, original, revision, failure, sp_url):
    man = getattr(log, 'manifest', {}) or {}
    project = man.get('project', {})
    by_kind = {t['kind']: t for t in log.sp if t.get('kind')}
    errors = []
    counts = {}
    for key, msg in log.errors:
        kind = aodtext.kind_of([key]) if ':' in key or key == 'CREDITS' else None
        t = by_kind.get(kind) if kind and kind != '?' else by_kind.get('IMAGES')
        if t:
            counts[t['id']] = counts.get(t['id'], 0) + 1
        if t and t.get('kind') != 'IMAGES':
            link = '[%s](%s/translations/%s?key=%s)' % (key, sp_url, t['id'], quote(key, safe=''))
        else:
            link = key
        errors.append((t['title'] if t else '', link, msg))
    now = datetime.now(timezone.utc).strftime('%d.%m.%Y %H:%M UTC')
    if failure:
        verdict = '**не собрано** — ошибка сборки (ниже)'
    elif errors:
        verdict = 'собрано, **ошибок перевода: %d** (эти строки и картинки в сборке на английском)' % len(errors)
    else:
        verdict = 'собрано, ошибок перевода нет'
    out = ['# Сборка перевода %s — %s' % (project.get('title', 'Anvil of Dawn'), now), '',
           'Итог: ' + verdict, '',
           '- СП: проект %s, ревизия %s' % (project.get('id', '?'), man.get('revision', '?')),
           '- утилиты: %s' % revision,
           '- оригинал: %s' % os.path.basename(original)
           + (' (SHA-256 %s…)' % sha256(original)[:16] if os.path.isfile(original) else ''), '']
    if failure:
        out += ['## Сборка не удалась', '', '```', failure.strip(), '```', '']
    if errors:
        out += ['## Ошибки перевода — исправить в СП', '', '| Перевод | Фраза | Ошибка |', '|---|---|---|']
        out += ['| %s | %s | %s |' % (cell(t), link, cell(m)) for t, link, m in errors]
        out.append('')
    if log.sp:
        out += ['## Перевод', '', '| Перевод | Вид | Статус | Фраз | Переведено | Ошибок |', '|---|---|---|---|---|---|']
        for t in log.sp:
            graphics = t['type'] == 'graphics'
            done = t.get('redrawn' if graphics else 'translated', '')
            out.append('| %s | %s | %s | %s | %s | %s |' % (
                cell(t['title']), t.get('kind') or 'пропущен', t.get('status', ''), t.get('phrases', ''),
                ('%s перерисовано' % done) if graphics and done != '' else done, counts.get(t['id'], 0)))
        out.append('')
    if log.warnings:
        out += ['## Предупреждения', '']
        out += ['- ' + cell(w) for w in log.warnings]
        out.append('')
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('export', help='архив проекта СП (.zip) или его распакованная папка')
    ap.add_argument('original', help='ZIP оригинальной игры 1.1b95')
    ap.add_argument('output', help='ZIP русской игры')
    ap.add_argument('--report', help='отчёт Markdown (по умолчанию — выход с .md)')
    ap.add_argument('--font-dir', default=os.path.join(REPO, 'data', 'fonts'), help='шрифты (data/fonts)')
    ap.add_argument('--folder', default='ANVIL', help='папка игры в выходном архиве')
    ap.add_argument('--revision', help='версия утилит для отчёта (по умолчанию — коммит git)')
    ap.add_argument('--sp-url', default=SP_URL, help='адрес СП для ссылок в отчёте')
    a = ap.parse_args()
    report = a.report or os.path.splitext(a.output)[0] + '.md'
    tmp = tempfile.mkdtemp(prefix='aod_sp_build_')
    log = aodtext.BuildLog()
    failure = None
    try:
        with zipfile.ZipFile(a.original) as z:
            z.extractall(os.path.join(tmp, 'orig'))
        game = find_game(os.path.join(tmp, 'orig'))
        built = os.path.join(tmp, 'built')
        args = SimpleNamespace(game=game, exe=os.path.join(game, 'ANVIL.EXE'), font_dir=a.font_dir, fonts=None,
                               font_png=None, images=None, tables=None, sp_zip=a.export, out=built)
        aodtext.build(args, log)
        pack(game, built, a.output, a.folder)
        print('игра: %s' % a.output)
    except Exception as e:  # любая ошибка — в отчёт
        failure = ''.join(traceback.format_exception_only(type(e), e))
        traceback.print_exc()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for w in log.warnings:
        print('предупреждение:', w)
    for k, e in log.errors:
        print('ОШИБКА %s: %s' % (k, e))
    text = render(log, original=a.original, revision=a.revision or git_revision(), failure=failure, sp_url=a.sp_url)
    with open(report, 'w', encoding='utf-8') as f:
        f.write(text + '\n')
    print('отчёт: %s' % report)
    if failure:
        if os.path.exists(a.output):
            os.remove(a.output)
        sys.exit(1)
    if log.errors:
        sys.exit(2)


if __name__ == '__main__':
    main()
