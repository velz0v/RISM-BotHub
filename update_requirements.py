#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Гибридный сборщик зависимостей RISM BotHub.

Обходит bots/<бот>/requirements.txt, объединяет их пакеты с ручными
зависимостями пользователя и записывает корневой requirements.txt,
который устанавливается одним `pip install -r requirements.txt`
(все боты работают в одном общем Python-окружении).

Как устроен корневой requirements.txt:

    <ручные строки пользователя — сохраняются как есть>
    # ==== BotHub: auto-collected dependencies (BEGIN - do not edit) ====
    # sources: bots/bot1/requirements.txt, ...
    <собранные пакеты — пересобираются при каждом запуске>
    # ==== BotHub: auto-collected dependencies (END - do not edit) ====

Правила:
  • строки вне маркеров считаются ручными и никогда не изменяются;
  • автосекция полностью пересобирается при каждом запуске: повторный
    запуск не создаёт дубликатов и не портит файл;
  • одинаковый пакет у нескольких ботов даёт одну строку в файле;
  • разные версии одного пакета — конфликт: предупреждение в консоли
    и комментарий в файле; в файл попадает строка из папки, идущей
    первой по алфавиту (детерминированно);
  • пакет, указанный в ручной секции, имеет приоритет — автоматические
    строки для него не добавляются;
  • папка bots/template не собирается (шаблон, а не бот);
  • pip-опции (-r, -e, --index-url и т.п.) не переносятся автоматически —
    их нужно добавлять в корневой файл вручную.

Запуск:  python update_requirements.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BOTS_DIR = ROOT / "bots"
ROOT_REQ = ROOT / "requirements.txt"

EXCLUDE_DIRS = {"template", "__pycache__"}       # папки внутри bots/, которые не собираются

BEGIN_MARK = "# ==== BotHub: auto-collected dependencies (BEGIN - do not edit) ===="
END_MARK = "# ==== BotHub: auto-collected dependencies (END - do not edit) ===="
MANUAL_HINT = "# Ручные зависимости (правьте свободно): добавляйте свои пакеты ниже."
SOURCES_PREFIX = "# sources: "
NOTHING_FOUND = "# (автоматических зависимостей не найдено)"

NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]*\])?(.*)$")
URL_SCHEME_RE = re.compile(r"(git\+|svn\+|hg\+|bzr\+|https?://)")
INLINE_COMMENT_RE = re.compile(r"\s+#.*$")
EGG_RE = re.compile(r"[?&]egg=([A-Za-z0-9._-]+)")
NORMALIZE_RE = re.compile(r"[-_.]+")


def parse_requirement(raw: str):
    """Строка requirements.txt -> (key, clean) или None.

    key   — ключ для поиска дублей и конфликтов (нормализованное имя пакета);
    clean — строка для записи в общий файл.
    Для pip-опций (-r, -e, --index-url ...) возвращает ("option", line):
    их нельзя объединять автоматически.
    """
    line = raw.strip()
    if not line or line.startswith("#"):
        return None
    if URL_SCHEME_RE.search(line):
        # URL-зависимости: # в URL — часть адреса, комментарий не отрезаем.
        egg = EGG_RE.search(line)
        if egg:
            return (NORMALIZE_RE.sub("-", egg.group(1).lower()), line)
        return ("url:" + line.lower(), line)
    line = INLINE_COMMENT_RE.sub("", line).strip()  # хвостовой комментарий
    if not line:
        return None
    if line.startswith("-"):
        return ("option", line)
    match = NAME_RE.match(line)
    if match is None:
        # Необычная строка (архив, локальный путь и т.п.) — дедуп по всей строке.
        return ("raw:" + line.lower(), line)
    name, extras, spec = match.groups()
    key = NORMALIZE_RE.sub("-", name.lower()) + (extras.lower() if extras else "")
    clean = f"{name}{extras or ''}{spec.strip()}".strip()
    return (key, clean)


def collect_from_bots():
    """Собрать требования всех ботов.

    Возвращает (variants, per_bot, bot_files):
      variants — key -> {строка: [файлы, где она встречена]};
      per_bot  — файл -> [строки пакетов];
      bot_files — список собранных файлов.
    """
    variants: dict[str, dict[str, list[str]]] = {}
    per_bot: dict[str, list[str]] = {}
    bot_files: list[str] = []
    if not BOTS_DIR.is_dir():
        print(f"! Папка ботов не найдена: {BOTS_DIR}")
        return variants, per_bot, bot_files
    for bot_dir in sorted(p for p in BOTS_DIR.iterdir() if p.is_dir()):
        if bot_dir.name in EXCLUDE_DIRS or bot_dir.name.startswith("."):
            continue
        req_file = bot_dir / "requirements.txt"
        if not req_file.is_file():
            continue
        rel = req_file.relative_to(ROOT).as_posix()
        bot_files.append(rel)
        items = per_bot.setdefault(rel, [])
        for raw in req_file.read_text(encoding="utf-8", errors="replace").splitlines():
            parsed = parse_requirement(raw)
            if parsed is None:
                continue
            key, clean = parsed
            if key == "option":
                print(f"! {rel}: pip-опция «{clean}» не переносится автоматически — "
                      f"добавьте её в корневой requirements.txt вручную.")
                continue
            items.append(clean)
            variants.setdefault(key, {}).setdefault(clean, []).append(rel)
    return variants, per_bot, bot_files


def build_auto(variants: dict[str, dict[str, list[str]]]):
    """Единый отсортированный список пакетов + комментарии о конфликтах."""
    auto_lines: list[str] = []
    conflict_lines: list[str] = []
    conflicts = 0
    for key in sorted(variants):
        versions = variants[key]
        if len(versions) == 1:
            auto_lines.append(next(iter(versions)))
            continue
        # Конфликт: побеждает строка из алфавитно первого файла.
        winner_line, winner_src = min(
            ((line, files[0]) for line, files in versions.items()),
            key=lambda item: (item[1], item[0]),
        )
        auto_lines.append(winner_line)
        conflicts += 1
        others = ", ".join(
            f"«{line}» ({files[0]})"
            for line, files in sorted(versions.items())
            if line != winner_line
        )
        conflict_lines.append(f"# CONFLICT [{key}]: оставлено «{winner_line}» ({winner_src}); также найдено: {others}")
        print(f"! КОНФЛИКТ версий [{key}]: «{winner_line}» ({winner_src}) vs {others}")
        print(f"  -> в requirements.txt записано «{winner_line}» из {winner_src}; сверьте версии вручную.")
    return auto_lines, conflict_lines, conflicts


def read_root_manual() -> list[str]:
    """Ручная секция корневого requirements.txt (всё, что вне маркеров)."""
    lines = ROOT_REQ.read_text(encoding="utf-8", errors="replace").splitlines() if ROOT_REQ.is_file() else []
    if BEGIN_MARK in lines and END_MARK in lines and lines.index(BEGIN_MARK) < lines.index(END_MARK):
        begin = lines.index(BEGIN_MARK)
        end = lines.index(END_MARK)
        manual = lines[:begin] + lines[end + 1:]
    else:
        manual = list(lines)
    # Сироты-маркеры и пустой «хвост» в ручную секцию не переносим.
    manual = [line for line in manual if line not in (BEGIN_MARK, END_MARK)]
    while manual and not manual[-1].strip():
        manual.pop()
    return manual


def write_root(manual: list[str], auto_lines: list[str], conflict_lines: list[str], bot_files: list[str]) -> None:
    out = list(manual) if manual else [MANUAL_HINT]
    out.append("")
    out.append(BEGIN_MARK)
    out.append(SOURCES_PREFIX + (", ".join(bot_files) if bot_files else "(нет файлов requirements.txt в папках ботов)"))
    out.extend(conflict_lines)
    out.extend(auto_lines)
    if not auto_lines and not conflict_lines:
        out.append(NOTHING_FOUND)
    out.append(END_MARK)
    ROOT_REQ.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> int:
    print("== RISM BotHub: сборка корневого requirements.txt ==")

    manual = read_root_manual()
    variants, per_bot, bot_files = collect_from_bots()
    for rel in bot_files:
        items = per_bot[rel]
        print(f"  {rel}: " + (", ".join(items) if items else "нет пакетов"))

    # Ручная секция приоритетна: ключи из неё выкидываем из автоматики.
    manual_keys = []
    for raw in manual:
        parsed = parse_requirement(raw)
        if parsed and parsed[0] != "option":
            manual_keys.append(parsed[0])
    for key in sorted({k for k in manual_keys if manual_keys.count(k) > 1}):
        print(f"! Пакет [{key}] в ручной секции указан несколько раз — pip может не принять такой файл.")
    for key in sorted(set(variants) & set(manual_keys)):
        print(f"! [{key}] уже указан вручную в корневом requirements.txt — "
              f"автоматические строки для него пропущены (ручная секция приоритетна).")
        variants.pop(key)

    auto_lines, conflict_lines, conflicts = build_auto(variants)
    write_root(manual, auto_lines, conflict_lines, bot_files)

    manual_count = sum(1 for line in manual if line.strip() and not line.strip().startswith("#"))
    print(f"Автозависимости: {len(auto_lines)} уникальных пакет(ов) из {len(bot_files)} файл(ов).")
    if conflicts:
        print(f"! Обнаружено конфликтов версий: {conflicts} — см. предупреждения выше и комментарии CONFLICT в файле.")
    print(f"Ручные зависимости сохранены без изменений ({manual_count} пакетных строк).")
    print(f"Готово: {ROOT_REQ}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
