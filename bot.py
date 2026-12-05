#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RISM BotHub — простой мультизапускатель нескольких независимых Python-ботов
для Pterodactyl (и обычного терминала).

Что делает:
  • запускает всех ботов из списка BOTS ниже — каждый отдельным процессом
    Python, все работают одновременно;
  • каждый процесс стартует в собственной папке бота, поэтому все файлы,
    базы, JSON, изображения, кэш и т.д. создаются только внутри неё;
  • пишет индивидуальный лог бота (stdout + stderr) в bots/<имя>/logs/bot.log;
  • пишет общий лог BotHub (запуски, остановки, ошибки процессов)
    в logs/general.log;
  • ротирует все логи по размеру;
  • при остановке BotHub (Ctrl+C, SIGTERM, «^C»/«stop» в консоли панели)
    корректно завершает все дочерние процессы (боты и их потомки);
  • НЕ перезапускает упавших ботов автоматически.

Запуск:  python bot.py
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

# ======================= СПИСОК ЗАПУСКАЕМЫХ БОТОВ =======================
# Путь указывается вручную от корня BotHub; имя входного файла любое
# (main.py, bot.py, app.py — что угодно). enabled=False — бот не запускается.
BOTS = [
    {"name": "bot1", "path": "bots/bot1/main.py", "enabled": True},
    {"name": "bot2", "path": "bots/bot2/app.py", "enabled": True},
]

# ============================== НАСТРОЙКИ ==============================

BASE_DIR = Path(__file__).resolve().parent       # корень BotHub
HUB_LOG_DIR = BASE_DIR / "logs"                  # папка общего лога
HUB_LOG_FILE = HUB_LOG_DIR / "general.log"       # общий лог BotHub
BOT_LOG_DIRNAME = "logs"                         # подпапка логов внутри папки бота
BOT_LOG_FILENAME = "bot.log"                     # индивидуальный лог бота

MAX_LOG_BYTES = 5 * 1024 * 1024                  # ротация логов: размер файла (5 МБ)
LOG_BACKUPS = 3                                  # ротация логов: число архивных копий

POLL_INTERVAL = 0.5                              # период проверки дочерних процессов, с
STOP_TIMEOUT = 10.0                              # секунд на «мягкую» остановку до SIGKILL
MIRROR_TO_CONSOLE = True                         # дублировать вывод ботов в консоль панели
STOP_COMMANDS = {"^c", "stop", "quit", "exit"}   # команды остановки из консоли панели

HUB_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(message)s"
BOT_LOG_FORMAT = "%(asctime)s %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Общий логгер BotHub (logs/general.log + консоль панели).
general = logging.getLogger("bothub")


class BotProcess:
    """Один запущенный бот: процесс, поток чтения вывода и его логгер."""

    def __init__(self, name: str, script: Path) -> None:
        self.name = name
        self.script = script
        self.folder = script.parent
        self.proc: subprocess.Popen | None = None
        self.reader: threading.Thread | None = None
        self.started_at: float | None = None

        # Индивидуальный лог бота — в его собственной папке.
        self.logger = logging.getLogger(f"bothub.bot.{name}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        log_file = self.folder / BOT_LOG_DIRNAME / BOT_LOG_FILENAME
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_file, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
        )
        file_handler.setFormatter(logging.Formatter(BOT_LOG_FORMAT, DATE_FORMAT))
        self.logger.addHandler(file_handler)
        if MIRROR_TO_CONSOLE:
            console = logging.StreamHandler(sys.stdout)
            console.setFormatter(logging.Formatter(f"[{name}] %(message)s"))
            self.logger.addHandler(console)

    # ---- запуск ---------------------------------------------------------

    def start(self) -> bool:
        """Запустить процесс бота в его собственной папке."""
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"        # вывод бота сразу попадает в лог
        env["BOTHUB_BOT_NAME"] = self.name   # бот может узнать своё имя в BotHub
        # Изоляция импортов: убираем корень BotHub из PYTHONPATH, оставляя
        # только папку самого бота.
        foreign = {BASE_DIR, BASE_DIR / "bots", self.folder}
        parts = [
            p for p in (env.get("PYTHONPATH") or "").split(os.pathsep)
            if p and Path(p).resolve() not in foreign
        ]
        env["PYTHONPATH"] = os.pathsep.join([str(self.folder)] + parts)

        kwargs: dict = {}
        if hasattr(os, "setsid"):
            # Своя сессия/группа процессов: при остановке завершим и потомков,
            # которых бот мог породить сам.
            kwargs["start_new_session"] = True
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-u", str(self.script)],
                cwd=str(self.folder),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                **kwargs,
            )
        except OSError as exc:
            general.error("Бот '%s': не удалось запустить %s: %s", self.name, self.script, exc)
            return False

        self.started_at = time.monotonic()
        general.info(
            "Бот '%s' запущен: PID %s, файл %s, рабочая папка %s",
            self.name, self.proc.pid, self.script, self.folder,
        )
        self.reader = threading.Thread(target=self._read_output, name=f"log-{self.name}", daemon=True)
        self.reader.start()
        return True

    def _read_output(self) -> None:
        """Писать stdout/stderr бота в его индивидуальный лог."""
        stream = self.proc.stdout
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line:
                    self.logger.info("%s", line)
        except (OSError, ValueError):
            pass  # pipe закрыт при остановке BotHub
        finally:
            try:
                stream.close()
            except Exception:
                pass

    # ---- состояние ------------------------------------------------------

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    # ---- остановка ------------------------------------------------------

    def stop(self, sig: int) -> None:
        """Послать сигнал всей группе процессов бота (сам бот и его потомки)."""
        if self.proc is None:
            return
        try:
            if hasattr(os, "killpg"):
                os.killpg(self.proc.pid, sig)  # PID = лидер группы (start_new_session)
            else:
                self.proc.send_signal(sig)
        except (ProcessLookupError, PermissionError):
            try:
                self.proc.send_signal(sig)
            except (ProcessLookupError, OSError):
                pass

    def close_logger(self) -> None:
        for handler in list(self.logger.handlers):
            handler.flush()
            handler.close()
            self.logger.removeHandler(handler)


class BotHub:
    """Мультизапускатель: управляет списком дочерних процессов."""

    def __init__(self) -> None:
        self.procs: list[BotProcess] = []
        self.stop_event = threading.Event()
        self.user_stop = False
        self.had_crash = False
        self.exit_code = 0

    # ---- подготовка -----------------------------------------------------

    def setup_logging(self) -> None:
        HUB_LOG_DIR.mkdir(parents=True, exist_ok=True)
        general.setLevel(logging.INFO)
        general.propagate = False
        file_handler = RotatingFileHandler(
            HUB_LOG_FILE, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
        )
        file_handler.setFormatter(logging.Formatter(HUB_LOG_FORMAT, DATE_FORMAT))
        general.addHandler(file_handler)
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(logging.Formatter(HUB_LOG_FORMAT, DATE_FORMAT))
        general.addHandler(console)

    def resolve_bots(self) -> None:
        """Проверить список BOTS и подготовить процессы (без запуска)."""
        if not BOTS:
            general.error("Список BOTS в bot.py пуст — нечего запускать.")
            self.exit_code = 1
            return
        seen: set[str] = set()
        for entry in BOTS:
            name = str(entry.get("name", "")).strip()
            path = str(entry.get("path", "")).strip()
            enabled = bool(entry.get("enabled", True))
            if not name or not path:
                general.error("Некорректная запись в BOTS (нужны 'name' и 'path'): %r — пропущена.", entry)
                self.exit_code = 1
                continue
            if name in seen:
                general.error("В BOTS два бота с именем '%s' — вторая запись пропущена.", name)
                self.exit_code = 1
                continue
            seen.add(name)
            if not enabled:
                general.info("Бот '%s' отключён (enabled=False) — не запускается.", name)
                continue
            script = (BASE_DIR / path).resolve()
            if script.suffix != ".py" or not script.is_file():
                general.error("Бот '%s': файл запуска не найден: %s — пропущен.", name, path)
                self.exit_code = 1
                continue
            self.procs.append(BotProcess(name, script))

    def start_all(self) -> None:
        started: list[BotProcess] = []
        for bot in self.procs:
            if bot.start():
                started.append(bot)
            else:
                self.had_crash = True
        self.procs = started
        if not self.procs:
            general.error("Ни один бот не запущен. Проверьте BOTS и папки ботов.")
            self.exit_code = 1
        else:
            general.info(
                "BotHub работает: %d бот(ов). Остановка — Ctrl+C, SIGTERM или «stop» в консоли.",
                len(self.procs),
            )

    # ---- работа ---------------------------------------------------------

    def run(self) -> int:
        """Пока есть живые боты — наблюдать; по сигналу — корректно остановить."""
        if not self.procs:
            return self.exit_code or 1
        while not self.stop_event.is_set():
            self._reap()
            if not self.procs:
                general.info("Все боты завершились — BotHub останавливается.")
                break
            self.stop_event.wait(POLL_INTERVAL)
        if self.stop_event.is_set():
            self._shutdown()
        else:
            self.exit_code = 1 if self.had_crash else 0
        general.info("BotHub остановлен (код выхода %s).", self.exit_code)
        self._flush()
        return self.exit_code

    def request_stop(self) -> None:
        self.user_stop = True
        self.stop_event.set()

    def _reap(self) -> None:
        """Заметить завершившихся ботов и зафиксировать это в общем логе."""
        for bot in list(self.procs):
            code = bot.proc.poll()
            if code is None:
                continue
            self.procs.remove(bot)
            if bot.reader is not None:
                bot.reader.join(timeout=2.0)
            bot.close_logger()
            duration = self._format_duration(time.monotonic() - (bot.started_at or time.monotonic()))
            if code == 0:
                general.info("Бот '%s' завершился (код 0), проработав %s.", bot.name, duration)
            elif code < 0:
                general.warning("Бот '%s' завершён сигналом %s, проработав %s.", bot.name, -code, duration)
            else:
                general.warning("Бот '%s' завершился аварийно (код %s), проработав %s.", bot.name, code, duration)
            if code != 0:
                self.had_crash = True

    def _shutdown(self) -> None:
        """Корректно остановить все дочерние процессы."""
        self.exit_code = 0  # остановка по команде пользователя — это не авария
        alive = [b for b in self.procs if b.is_alive()]
        if not alive:
            self._reap()
            return
        general.info("Остановка %d бот(ов): SIGINT, ожидание до %g с, затем SIGKILL.", len(alive), STOP_TIMEOUT)
        for bot in alive:
            bot.stop(signal.SIGINT)
        deadline = time.monotonic() + STOP_TIMEOUT
        while time.monotonic() < deadline and any(b.is_alive() for b in self.procs):
            self._reap()
            time.sleep(0.1)
        for bot in self.procs:
            if bot.is_alive():
                general.warning("Бот '%s' не ответил на SIGINT — принудительное завершение (SIGKILL).", bot.name)
                bot.stop(signal.SIGKILL)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and any(b.is_alive() for b in self.procs):
            self._reap()
            time.sleep(0.1)
        for bot in list(self.procs):  # редкий случай «неубиваемых» процессов
            if bot.is_alive():
                try:
                    bot.proc.wait(timeout=2.0)
                except (subprocess.TimeoutExpired, OSError):
                    general.error("Бот '%s' (PID %s) не завершился после SIGKILL.", bot.name, bot.proc.pid)
            if bot.reader is not None:
                bot.reader.join(timeout=2.0)
            bot.close_logger()
        self.procs.clear()

    def _watch_stdin(self) -> None:
        """Панель Pterodactyl может прислать «^C» или «stop» в stdin BotHub."""
        try:
            for raw in sys.stdin:
                command = raw.strip().lower()
                if command in STOP_COMMANDS:
                    general.info("Получена команда «%s» из консоли — останавливаю ботов.", command)
                    self.request_stop()
                    break
        except Exception:
            pass

    @staticmethod
    def _format_duration(seconds: float) -> str:
        total = max(0, int(seconds))
        hours, rem = divmod(total, 3600)
        minutes, secs = divmod(rem, 60)
        if hours:
            return f"{hours}ч {minutes:02d}м {secs:02d}с"
        return f"{minutes}м {secs:02d}с"

    @staticmethod
    def _flush() -> None:
        for handler in list(general.handlers):
            handler.flush()


def main() -> int:
    hub = BotHub()
    hub.setup_logging()
    general.info(
        "=== RISM BotHub === PID %s, Python %s (%s)",
        os.getpid(), sys.version.split()[0], sys.executable,
    )

    def handle_signal(signum: int, _frame) -> None:
        if not hub.stop_event.is_set():
            general.info("Получен сигнал %s — останавливаю ботов.", signum)
        hub.request_stop()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    # Поток чтения консоли панели: «^C» / «stop» останавливает BotHub.
    threading.Thread(target=hub._watch_stdin, name="stdin", daemon=True).start()

    hub.resolve_bots()
    hub.start_all()
    return hub.run()


if __name__ == "__main__":
    sys.exit(main())
