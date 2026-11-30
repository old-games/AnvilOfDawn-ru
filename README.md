# Anvil of Dawn — русский перевод

Утилиты для перевода Anvil of Dawn (DreamForge, 1995) на русский: выгрузка текстов, шрифтов и картинок с текстом
для «Системы Переводчик» old-games.ru (СП, <https://translate.old-games.ru>) и сборка русской игры обратно.

Игровых файлов в репозитории нет (авторские права), кроме русских шрифтов в `data/fonts`. Нужна установленная
игра версии **1.1b95**: `ANVIL.EXE` после официального патча 1.1b95 (RTPatch, меняет только EXE) и `DATA/`.

## Установка

Python 3.13:

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt

Команды ниже — из корня репозитория; игра — в `game/` (в `.gitignore`).

## Как устроен перевод

| Что | Где в игре | Таблица / папка СП | Ключ |
|---|---|---|---|
| Весь текст игры: реплики, описания, субтитры роликов… | `DATA/RES.000` (строка = ресурс) | TEXT | `RES0:<ресурс>` |
| Подсказки областей экрана | `DATA/RES.001` 0xCB–0xDD | UI | `RES1:<ресурс>:<смещение>` |
| Строки программы (подсказки кнопок, броня, вес…) | `ANVIL.EXE` | EXE | `EXE:<VA>` |
| Титры | `DATA/CREDITS.TXT` | CREDITS | `CREDITS` |
| Картинки с текстом (кнопки, компас, курсор NEXT…) | кадры D3GR `DATA/RES.001` | графический перевод | `RES1_<ресурс>_<кадр>.png` |
| Шрифты (16 шт., 7 — руны) | `DATA/RES.001` | банк шрифтов СП | `data/fonts` |

Таблицы — в раскладке СП: A оригинал, B перевод, C ключ, D пояснение для переводчика (`.xlsx` без заголовка,
`.csv` с заголовком `original,translation,key,note`). Строки сопоставляются по ключу, вид таблицы определяется по
ключам. Пустой перевод — оригинал.

Кодировка (`tools/aodenc.py`): ASCII как в оригинале, кириллица — CP866; символы, которых нет в шрифтах, — ошибка
строки. Разметка: `{N}`/`{S}`/… в начале реплики, `}` в конце, `/A1`, `/X` — служебные, `@` — граница фразы озвучки
(в субтитрах роликов — перевод строки), `%d`/`%s` — подстановки (в EXE обязаны совпадать с оригиналом).

Что делает сборка:
- шрифты расширяются до 256 глифов, в `ANVIL.EXE` символ читается беззнаковым (5 байт, `FONT_PATCH`);
- строки EXE длиннее оригинала переносятся в конец сегмента данных, все ссылки на них перенаправляются
  (`tools/lewrite.py`); строки printf проверяются на размер буфера;
- исправлен баг 1.1b95: клик по озвученной реплике проматывал её остаток (`tools/fix_voice_skip.py`);
- субтитры роликов проверяются по ширине экрана (320 px, переносов по словам игра не делает) — предупреждение.

## Команды

Выгрузка для СП (`--rus` — перевод 2013 года в колонку B, необязательно):

    python -I tools/aodtext.py export --game game --exe game/ANVIL.EXE [--rus <русская версия>] --out translation [--format csv]
    python -I tools/aodimg.py export game/DATA translation/graphics/IMAGES          # картинки с текстом → PNG
    python -I tools/aodfont.py export build/ru/DATA/RES.001 translation/fonts         # шрифты → атласы для банка СП

Сборка из таблиц или из архива проекта СП:

    python -I tools/aodtext.py build --game game --exe game/ANVIL.EXE --font-dir data/fonts --tables translation [--images <папка PNG>] --out build/ru
    python -I tools/aodtext.py build --game game --exe game/ANVIL.EXE --font-dir data/fonts --sp-zip project.zip --out build/ru
    python -I tools/build_sp.py project.zip AnvilOfDawn_orig.zip anvil-ru.zip       # игра целиком (zip) + отчёт anvil-ru.md

`aodtext.py build` пишет только изменённые файлы (`ANVIL.EXE`, `DATA/RES.000`, `RES.001`, `CREDITS.TXT`) — их
скопировать поверх игры. Ошибка в строке перевода сборку не останавливает: строка остаётся английской,
код выхода 2 (0 — без ошибок, 1 — не собрано).

Шрифты в архив СП не входят: правки из банка шрифтов СП кладутся в `data/fonts` (см. `data/fonts/README.md`).

Прочее:

    python -I tools/test_aodtext.py game game/ANVIL.EXE translation   # пустой перевод = оригинал байт в байт, перенос всех строк EXE
    python -I tools/font_preview.py build/ru/DATA/RES.001 out.png "текст" [шрифт hex …]
    python -I tools/sheets.py game/DATA/RES.001 work/sheets         # обзорные листы всех кадров ресурса
    python -I tools/res.py game/DATA/RES.000                         # список ресурсов
    python -I tools/le.py game/ANVIL.EXE dis <VA hex> <N>            # дизассемблер LE (нужен capstone)

## Форматы

- `DATA/RES.NNN`: u32 число ресурсов, u32 смещения, данные подряд (`tools/res.py`); дескриптор в коде —
  `0x8FFFRRRR` (файл, номер).
- D3GR (`tools/d3gr.py`) — спрайты: шрифты, картинки, палитры; кадры растровые и сжатые (LZ по 16-битным словам).
- `ANVIL.EXE` — Watcom C + DOS/4G, формат LE (`tools/le.py` — загрузчик с фиксапами, `tools/lewrite.py` — пересборка).
