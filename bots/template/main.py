#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Шаблон бота RISM BotHub — замените содержимое своим кодом.

Правила, которые важно соблюдать:
  • BotHub запускает этот файл процессом с рабочей папкой = папка бота,
    поэтому любые относительные пути (файлы, базы, JSON, кэш) попадают
    только сюда, в вашу папку;
  • вывод print()/ошибки автоматически пишутся в logs/bot.log внутри
    этой папки (плюс дублируются в консоль панели);
  • по сигналу остановки (Ctrl+C/SIGINT) Python бросает KeyboardInterrupt
    в главный поток — поймайте его и корректно завершите работу;
  • зависимости перечисляйте в requirements.txt рядом и запускайте
    `python update_requirements.py` в корне BotHub.
"""

import json
import time
from datetime import datetime
from pathlib import Path

BOT_NAME = "template"
BASE_DIR = Path(__file__).resolve().parent        # собственная папка бота
STATE_FILE = BASE_DIR / "files" / "state.json"
INTERVAL_SECONDS = 10


def main() -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    print(f"{BOT_NAME}: запущен", flush=True)
    counter = 0
    try:
        while True:
            counter += 1
            # Пример сохранения данных внутри собственной папки бота.
            STATE_FILE.write_text(
                json.dumps(
                    {"bot": BOT_NAME, "counter": counter, "time": datetime.now().isoformat(timespec="seconds")},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            print(f"{BOT_NAME}: работаю, тик #{counter}", flush=True)
            time.sleep(INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print(f"{BOT_NAME}: получен сигнал остановки, корректно завершаюсь", flush=True)


if __name__ == "__main__":
    main()
