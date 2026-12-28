import os
import sys
from datetime import datetime
from pathlib import Path
from threading import Thread

import pytest

TESTS = Path(__file__).parent
sys.path.insert(0, str(TESTS / "fakes"))

from telegram import FakeTelegram  # noqa: E402

from morning_analyst import ozon, sales_drop  # noqa: E402
from morning_analyst.workplace import Settings, Workplace  # noqa: E402

CACHE = TESTS.parent / ".test-cache"
ALL_KEYS = {
    "wb_token": "учебный",
    "ozon_client_id": "1",
    "ozon_api_key": "учебный",
    "ozon_ads_client_id": "2",
    "ozon_ads_client_secret": "учебный",
    "telegram_token": "1:учебный",
}


@pytest.fixture(scope="session")
def calculation():
    """Расчёт на закреплённом коммите. Первый раз скачивается с GitHub."""
    CACHE.mkdir(exist_ok=True)
    return sales_drop.load(CACHE)


@pytest.fixture
def telegram_server():
    server = FakeTelegram()
    Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


@pytest.fixture
def shop(tmp_path, monkeypatch, telegram_server, calculation):
    """Нанятый сотрудник с учебными кабинетами и поддельным Telegram."""
    monkeypatch.setenv("PYTHONPATH", str(TESTS / "fakes"))
    # Учебный кабинет пишет по-русски, а Windows без этого берёт cp1252. Настоящий ставит UTF-8 сам.
    monkeypatch.setenv("PYTHONUTF8", "1")
    monkeypatch.setenv("FAKE_SERVERS", str(CACHE / f"sales-drop-{sales_drop.COMMIT}" / "tests"))
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "calls.jsonl"))
    monkeypatch.setenv("TELEGRAM_API_URL", telegram_server.url)
    monkeypatch.setattr(sales_drop, "load", lambda _root: calculation)
    monkeypatch.setattr(ozon, "REPORT_PAUSE_SECONDS", 0)
    return HiredAnalyst(tmp_path / "analyst", monkeypatch, telegram_server)


class HiredAnalyst:
    """Папка сотрудника вместе с тем, что видно снаружи: кабинетом и чатом."""

    def __init__(self, root, monkeypatch, telegram):
        self.workplace = Workplace(root)
        self.workplace.create()
        self.workplace.save_settings(Settings(chat_id=42))
        self.telegram = telegram
        self._monkeypatch = monkeypatch

    def connect(self, wildberries=None, ozon=None, **extra):
        """Подключает площадки с нужным учебным случаем, остальные отключает."""
        keys = dict(ALL_KEYS)
        if wildberries:
            self._monkeypatch.setenv("FAKE_WILDBERRIES", wildberries)
        else:
            del keys["wb_token"]
        if ozon:
            self._monkeypatch.setenv("FAKE_OZON", ozon)
        else:
            del keys["ozon_api_key"]
        self.workplace.save_keys(keys | extra)

    @property
    def messages(self):
        return self.telegram.messages

    def calls(self):
        log = Path(os.environ["FAKE_LOG"])
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def at(hour, minute=0):
    """Сегодня в нужный час: учебный кабинет отдаёт дни только за последнюю неделю."""
    return datetime.now().astimezone().replace(hour=hour, minute=minute, second=0, microsecond=0)
