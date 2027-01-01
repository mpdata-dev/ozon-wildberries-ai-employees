"""Правила, до которых учебный кабинет не доходит."""

import os
import plistlib
import re
import stat
import sys
from datetime import date, time

import httpx
import pytest

from morning_analyst import cli, rivals, schedule, shift
from morning_analyst import explain as explaining
from morning_analyst.cabinet import Cabinet
from morning_analyst.digest import (
    Calm,
    Cause,
    News,
    Shop,
    Unread,
    compose,
    days_text,
    period_text,
    plain_text,
    signed_percent,
)
from morning_analyst.ozon import Reports
from morning_analyst.verdict import supply_news, supply_note
from morning_analyst.wildberries import Ads, Findings, find_cause
from morning_analyst.workplace import Settings, Workplace


def product_row(cause, **weeks):
    usual = {
        "переходы": [4200, 4200],
        "корзин на 100 переходов": [12, 12],
        "штук на 100 корзин": [33, 33],
        "цена штуки": [2190, 2190],
    }
    return {"причина": {"части": [cause]}, "по неделям": usual | weeks}


@pytest.mark.parametrize(
    ("row", "findings", "expected"),
    [
        (
            product_row("переходы", переходы=[4200, 3000]),
            Findings(on_wb=9, ads=Ads((900, 100), "Плед, поиск")),
            "кампанию «Плед, поиск»",
        ),
        (
            product_row("переходы", переходы=[4200, 3000]),
            Findings(on_wb=9, ads=Ads((900, 850), "Плед, поиск")),
            "место в поиске",
        ),
        (
            product_row("заказы на переход", **{"штук на 100 корзин": [33, 20]}),
            Findings(on_wb=9, lost_sizes=["44", "46"]),
            "поставка этих размеров: 44, 46",
        ),
        (
            product_row("заказы на переход", **{"цена штуки": [1000, 1200]}),
            Findings(on_wb=9),
            "оставить ли новую цену",
        ),
        (
            product_row("цена штуки", **{"цена штуки": [1000, 800]}),
            Findings(on_wb=9),
            "кто снизил цену",
        ),
    ],
)
def test_action_follows_broken_part(row, findings, expected):
    action = find_cause(row, findings).action
    assert expected in action.replace("на каком он месте в поиске", "место в поиске")


def test_product_ending_this_week_is_news(calculation):
    week = {"openCount": 900, "cartCount": 90, "orderCount": 70, "orderSum": 70000}
    week |= {"cancelCount": 0, "cancelSum": 0}
    ending = {"nmId": 1, "title": "Плед", "stock": 30, "weeks": [week] * 4}
    analysis = calculation.decompose.analyze([ending])
    news = supply_news(Shop.WILDBERRIES, analysis)
    assert "примерно на 3\u00a0дня" in news.headline

    sold_out = ending | {"stock": 0}
    analysis = calculation.decompose.analyze([sold_out])
    news = supply_news(Shop.WILDBERRIES, analysis)
    assert "на складе 0 штук" in news.headline
    assert "Возможная причина" not in compose([news])
    assert "раскупили" not in compose([news])
    assert supply_note(analysis, "Подушка") == "Ещё кончился Плед."
    assert supply_note(analysis, "Плед") == ""


def test_calm_with_unread_part_does_not_promise_nothing_to_do():
    message = compose([Calm(Shop.OZON, "заказы в обычных пределах", ["остатки"])])
    assert "не проверил остатки" in message
    assert "Делать ничего не нужно" not in message


def test_foreign_text_does_not_break_telegram_markup():
    cause = Cause("кампания «A&B <поиск>» остановилась.", "откройте «A&B <поиск>».")
    news = News(Shop.OZON, 1, "Полка <b>60 & 80: меньше.", "Весь магазин.", cause)
    message = compose([news])
    assert message.startswith("<b>Полка &lt;b&gt;60 &amp; 80: меньше.</b>\n")
    assert "<b>Сделать сегодня:</b> откройте «A&amp;B &lt;поиск&gt;»." in message
    assert "&" not in plain_text(message).replace("A&B", "").replace("60 & 80", "")


def test_same_failure_of_two_shops_is_told_once():
    reports = [Unread(shop, "Кабинет не ответил.", "Посмотрите заказы сами.") for shop in Shop]
    message = compose(reports)
    assert "Wildberries и Ozon: сегодня без сводки" in message
    assert message.count("Посмотрите заказы сами.") == 1


@pytest.mark.anyio
async def test_cabinet_refuses_everything_outside_reading_list(calculation):
    class TestSession:
        async def call_tool(self, *_args):
            raise AssertionError("вызов ушёл в кабинет")

    cabinet = Cabinet(TestSession(), calculation.allow_reads.is_allowed)
    for tool, arguments in (
        ("wb_set_price", {"nm_id": 1, "price": 1}),
        ("wb_call_method", {"operation_id": "wb_delete_api_advert"}),
        ("ozon_set_price", {"offer_id": "1", "price": "1"}),
    ):
        with pytest.raises(PermissionError):
            await cabinet.call(tool, **arguments)


@pytest.mark.anyio
async def test_long_ozon_report_is_read_to_the_last_page(tmp_path, monkeypatch):
    monkeypatch.setattr("morning_analyst.ozon.REPORT_PAUSE_SECONDS", 0)
    offsets = []

    class TestCabinet:
        async def call(self, _tool, operation_id, body):
            offsets.append(body["offset"])
            return {"result": {"data": [{}] * (1000 if len(offsets) < 3 else 200)}}

    pages = await Reports(TestCabinet(), tmp_path).read({}, ["sku"])
    assert (offsets, len(pages)) == ([0, 700, 1400], 3)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def search_answer(*products):
    return {
        "products": [
            {"id": number, "price": price, "seller": {"id": seller}, "matches_query": True}
            for number, price, seller in products
        ]
    }


def test_rivals_skip_own_products(monkeypatch):
    answer = search_answer(("1", 2040, "я"), ("2", 1000, "я"), ("3", 1590, "а"), ("4", 2500, "б"))
    monkeypatch.setattr(rivals, "_get", lambda *_args, **_params: answer)
    text = rivals.compare(Shop.WILDBERRIES, "Плед", "1", "ключ")
    assert "дешевле вашего 1 из первых 2 чужих товаров" in text
    assert "1\u00a0590" in text


def test_ozon_card_prices_are_both_marked(monkeypatch):
    found = [
        {"id": number, "special_price": price, "seller": {"id": number}}
        for number, price in (("1", 2040), ("2", 1590))
    ]
    monkeypatch.setattr(rivals, "_get", lambda *_args, **_params: {"products": found})
    text = rivals.compare(Shop.OZON, "Плед", "1", "ключ")
    assert "1\u00a0590\u00a0₽ с картой" in text
    assert "ваш 2\u00a0040\u00a0₽ с картой" in text


def test_mpdata_key_is_asked_at_once_and_enter_skips_it(tmp_path, monkeypatch, capsys):
    shown, prompts = [], []

    def press_enter(prompt):
        shown.append(capsys.readouterr().out)
        prompts.append(prompt)
        return ""

    workplace = Workplace(tmp_path / "analyst")
    workplace.create()
    monkeypatch.setattr(cli, "getpass", press_enter)
    monkeypatch.setattr(cli.shutil, "which", lambda _name: None)
    monkeypatch.setattr("builtins.input", press_enter)
    keys, settings = {}, Settings(chat_id=42)

    cli._ask_extras(keys, settings, workplace)

    assert "Ключ MPData" in prompts[0]
    assert cli.MPDATA_KEY_URL in shown[0]
    assert not re.search("кредит|расход|соглас", shown[0], re.IGNORECASE)
    assert workplace.keys() == {}
    assert keys == {"mpdata_key": ""}
    assert settings.start == "09:00"


def test_mpdata_failure_is_named_in_message(monkeypatch):
    def refuse(*_args):
        raise httpx.ConnectError("нет связи")

    monkeypatch.setattr(rivals, "compare", refuse)
    news = News(Shop.OZON, 1, "", "", Cause("а", "б", maybe_outside=True))
    shift._add_rivals(news, "ключ")
    assert news.skipped == ["цены конкурентов"]


@pytest.mark.skipif(os.name == "nt", reason="поддельный claude — скрипт для sh")
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (
            "Остаток 640 шт., поэтому дело не в наличии.",
            "Остаток 640 шт., поэтому дело не в наличии.",
        ),
        ("Потеряно 99 999 ₽.", ""),
        ("Нет.", ""),
    ],
)
def test_explanation_with_foreign_number_is_dropped(tmp_path, answer, expected):
    claude = tmp_path / "claude"
    claude.write_text(f"#!/bin/sh\ncat >/dev/null\necho '{answer}'\n", encoding="utf-8")
    claude.chmod(0o755)
    assert explaining.explain(str(claude), "сводка", {"остаток": 640}) == expected


def test_missing_claude_does_not_break_message():
    assert explaining.explain("нет-такой-программы", "сводка", {}) == ""


def test_schedule_fires_hourly_until_evening(tmp_path):
    job = plistlib.loads(plistlib.dumps(schedule.launchd_job(time(8, 30), tmp_path / "run.log")))
    fires = [(each["Hour"], each["Minute"]) for each in job["StartCalendarInterval"]]
    assert (fires[0], fires[-1], len(fires)) == ((8, 30), (20, 30), 13)
    assert schedule.cron_line(time(8, 30), "run.log").startswith("30 8-20 * * * ")
    assert "-Hours 12" in schedule.windows_script(time(8, 30))


@pytest.mark.skipif(sys.platform == "win32", reason="на Windows права задаёт папка пользователя")
def test_keys_are_readable_by_owner_only(tmp_path):
    workplace = Workplace(tmp_path / "analyst")
    workplace.create()
    workplace.save_keys({"wb_token": "секрет"})
    assert stat.S_IMODE((workplace.root / "keys.json").stat().st_mode) == 0o600
    assert stat.S_IMODE(workplace.root.stat().st_mode) == 0o700


def test_russian_dates_and_counts():
    assert period_text(date(2026, 12, 21), date(2026, 12, 27)) == "21–27\u00a0декабря"
    assert period_text(date(2026, 12, 29), date(2027, 1, 4)) == ("29\u00a0декабря – 4\u00a0января")
    assert [days_text(number) for number in (1, 2, 5, 11, 21)] == [
        "1\u00a0день",
        "2\u00a0дня",
        "5\u00a0дней",
        "11\u00a0дней",
        "21\u00a0день",
    ]
    assert [signed_percent(number) for number in (-0.2, 1.6, -23.1)] == ["0%", "+2%", "−23%"]
