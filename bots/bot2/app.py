#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Демо-бот 2 RISM BotHub — имя входного файла может быть любым (app.py).

Раз в 7 секунд пишет сообщение в stdout (попадает в bots/bot2/logs/bot.log)
и обновляет files/state.json в своей собственной папке. Демонстрирует
обычный импорт соседнего модуля (helper.py) — многофайловые боты работают
как есть, их исходники BotHub не изменяет.
"""

import json
import time
from datetime import datetime
from pathlib import Path

from helper import format_message

BOT_NAME = "bot2"
BASE_DIR = Path(__file__).resolve().parent        # собственная папка бота
STATE_FILE = BASE_DIR / "files" / "state.json"    # все файлы — только здесь
INTERVAL_SECONDS = 7


def main() -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    print(f"{BOT_NAME}: запущен, файлы пишу в {STATE_FILE.parent}", flush=True)
    counter = 0
    try:
        while True:
            counter += 1
            STATE_FILE.write_text(
                json.dumps(
                    {
                        "bot": BOT_NAME,
                        "counter": counter,
                        "time": datetime.now().isoformat(timespec="seconds"),
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            print(format_message(BOT_NAME, counter), flush=True)
            time.sleep(INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print(f"{BOT_NAME}: получен сигнал остановки, корректно завершаюсь (счётчик={counter})", flush=True)


if __name__ == "__main__":
    main()
