#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Демо-бот 1 RISM BotHub.

Показывает, что бот жив: раз в 5 секунд печатает строку в stdout (она
попадает в bots/bot1/logs/bot.log) и обновляет files/state.json в своей
собственной папке. Корректно останавливается по Ctrl+C / SIGINT — именно
так BotHub завершает ботов при остановке.

Файлы создавайте только относительно этой папки (Path(__file__).parent)
— тогда ничего не появится в корне BotHub или в папках других ботов.
"""

import json
import time
from datetime import datetime
from pathlib import Path

BOT_NAME = "bot1"
BASE_DIR = Path(__file__).resolve().parent        # собственная папка бота
STATE_FILE = BASE_DIR / "files" / "state.json"    # все файлы — только здесь
INTERVAL_SECONDS = 5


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
            print(f"{BOT_NAME}: heartbeat #{counter}", flush=True)
            time.sleep(INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print(f"{BOT_NAME}: получен сигнал остановки, корректно завершаюсь (счётчик={counter})", flush=True)


if __name__ == "__main__":
    main()
