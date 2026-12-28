"""Папка сотрудника: ключи, настройки, журнал, пауза и память о сегодняшней сводке.

Устройство взято из ai-employees Марка Фултона (MIT): окно вместо точного времени, одна работа
за день, файл PAUSED и журнал runlog.jsonl. См. THIRD_PARTY.md.
"""

import json
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, time
from enum import StrEnum
from pathlib import Path

OWNER_ONLY = 0o600
OWNER_ONLY_FOLDER = 0o700
WINDOW_END = time(21, 0)


class Verdict(StrEnum):
    """Можно ли работать сейчас. Названия как в журнале ai-employees."""

    RUN = "run"
    PAUSED = "skipped-paused"
    OUT_OF_WINDOW = "skipped-out-of-window"
    ALREADY_RAN = "skipped-already-ran"


class BusyError(Exception):
    """Другая сводка готовится прямо сейчас."""


@dataclass
class Settings:
    chat_id: int
    start: str = "09:00"
    claude: str = ""

    @property
    def start_time(self):
        return time.fromisoformat(self.start)


@dataclass
class Today:
    """Что уже сделано за день. Наступил новый день — начинается с чистого листа."""

    day: str
    sent: list[str] = field(default_factory=list)
    told_unread: list[str] = field(default_factory=list)
    undelivered: str = ""


class Workplace:
    """Файлы одного сотрудника на компьютере продавца."""

    def __init__(self, root=None):
        self.root = root or Path.home() / "ai-employees" / "morning-analyst"
        self._keys = self.root / "keys.json"
        self._settings = self.root / "settings.json"
        self._today = self.root / "state.json"
        self._paused = self.root / "PAUSED"
        self.runlog = self.root / "runlog.jsonl"
        self.brief = self.root / "brief-latest.txt"
        self.connector_home = self.root / "connector"

    @property
    def is_hired(self):
        return self._settings.exists()

    @property
    def is_paused(self):
        return self._paused.exists()

    def create(self):
        self.root.mkdir(parents=True, exist_ok=True)
        self.root.chmod(OWNER_ONLY_FOLDER)

    def keys(self):
        return _read_json(self._keys, {})

    def save_keys(self, keys):
        _write_private(self._keys, json.dumps(keys, ensure_ascii=False, indent=2))

    def settings(self):
        return Settings(**_read_json(self._settings, {}))

    def save_settings(self, settings):
        _write_private(self._settings, json.dumps(asdict(settings), ensure_ascii=False, indent=2))

    def today(self, now):
        saved = Today(**_read_json(self._today, {"day": ""}))
        day = now.date().isoformat()
        return saved if saved.day == day else Today(day)

    def save_today(self, today):
        _write_private(self._today, json.dumps(asdict(today), ensure_ascii=False))

    def pause(self):
        self._paused.touch()

    def resume(self):
        self._paused.unlink(missing_ok=True)

    def record(self, started, status, notes=""):
        """Дописывает в журнал одну строку. Ключей и текста сводки в журнале нет."""
        line = {
            "start": started.isoformat(timespec="seconds"),
            "end": datetime.now().astimezone().isoformat(timespec="seconds"),
            "status": status,
            "notes": notes,
        }
        with self.runlog.open("a", encoding="utf-8") as log:
            log.write(json.dumps(line, ensure_ascii=False) + "\n")

    def last_record(self):
        if not self.runlog.exists():
            return None
        return json.loads(self.runlog.read_text(encoding="utf-8").splitlines()[-1])

    @contextmanager
    def exclusive(self):
        """Не даёт двум сводкам готовиться сразу. Система снимает замок и после сбоя."""
        with (self.root / "lock").open("w") as lock:
            _lock(lock)
            yield


def decide(now, start, is_paused, is_done):
    """Проверяет паузу, окно и то, что сводки сегодня ещё не было."""
    if is_paused:
        return Verdict.PAUSED
    if not start <= now.time() < WINDOW_END:
        return Verdict.OUT_OF_WINDOW
    return Verdict.ALREADY_RAN if is_done else Verdict.RUN


def _read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write_private(path, text):
    """Пишет через временный файл: выключенный посреди записи компьютер не испортит старый."""
    draft = path.with_suffix(".tmp")
    with open(draft, "w", encoding="utf-8", opener=_open_for_owner) as file:
        file.write(text)
    draft.replace(path)


def _open_for_owner(path, flags):
    return os.open(path, flags, OWNER_ONLY)


def _lock(file):
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        raise BusyError from error
