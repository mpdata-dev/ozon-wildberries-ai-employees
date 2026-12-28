"""Сводка учебного магазина: посмотреть на работу сотрудника без ключей и Telegram.

Кабинет учебный, а чтение, расчёт и текст те же, что у нанятого сотрудника.
"""

import asyncio
import importlib
import json
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from morning_analyst import sales_drop, wildberries
from morning_analyst.cabinet import Cabinet
from morning_analyst.digest import compose, plain_text
from morning_analyst.verdict import Week

TRAINING_CASE = "stockout"


class TrainingSession:
    """Учебный кабинет из wb-ozon-seller-analyst вместо подключения к настоящему."""

    def __init__(self, backend):
        self._backend = backend

    async def call_tool(self, tool, arguments):
        answer = json.dumps(self._backend.call(tool, arguments))
        return SimpleNamespace(content=[SimpleNamespace(text=answer)])


def training_brief():
    """Возвращает сводку учебного магазина, в котором кончился товар.

    Raises:
        httpx.HTTPError: расчёт и учебный магазин не скачались с GitHub.
    """
    with tempfile.TemporaryDirectory() as folder:
        calculation = sales_drop.load(Path(folder))
        sys.path.insert(0, str(calculation.source / "tests"))
        backend = importlib.import_module("fake_servers").Cabinet(TRAINING_CASE)
        cabinet = Cabinet(TrainingSession(backend), calculation.allow_reads.is_allowed)
        week = Week(date.today() - timedelta(days=1))
        report = asyncio.run(wildberries.read_shop(cabinet, calculation, week))
    return plain_text(compose([report]))
