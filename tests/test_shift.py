"""Смена целиком: учебный кабинет, настоящий расчёт, поддельный Telegram."""

import json
from datetime import timedelta

import pytest
from conftest import at

from morning_analyst.shift import Outcome, Trigger, work
from morning_analyst.workplace import BusyError


def fire(shop, now=None):
    return work(shop.workplace, Trigger.SCHEDULE, now or at(9))[0]


def statuses(shop):
    lines = shop.workplace.runlog.read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["status"] for line in lines]


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("stable", ["140\u00a0160\u00a0₽ меньше", "реже кладут в корзину", "отзывы"]),
        ("stockout", ["товар кончился", "когда приедет поставка", "52\u00a0560\u00a0₽"]),
        ("returned", ["не было на складе WB 4\u00a0дня", "240 шт."]),
        ("sold_out_today", ["реже кладут в корзину", "Сейчас на складе 0 штук"]),
        ("own_stock", ["едет с вашего склада", "срок доставки"]),
        ("uniform", ["Магазин на Wildberries", "4 из 4", "Цены пока не меняйте"]),
        ("cancels", ["отменили 60 шт.", "причины отмен"]),
    ],
)
def test_wildberries_message(shop, case, expected):
    shop.connect(wildberries=case)
    assert fire(shop) is Outcome.SENT
    (message,) = shop.messages
    assert [part for part in expected if part not in message] == []
    assert message.count("Сделать сегодня") == 1


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("ozon_ads_stopped", ["Заказов с рекламы 18", "не хватило бюджета"]),
        ("ozon_no_cause", ["Причины по кабинету не видно", "Premium Plus"]),
        ("ozon_stockout", ["товар кончился", "без заказов 5\u00a0дней"]),
        ("ozon_price_cut", ["товар подешевел", "Скидки к празднику"]),
        ("ozon_price_rise", ["товар подорожал", "меньше 325\u00a0₽"]),
        ("ozon_returned", ["заказы снова обычные", "Срочного тут нет"]),
        ("ozon_stocks_fail", ["Не проверил: остатки"]),
        ("ozon_no_ads_key", ["Не проверил: рекламу"]),
    ],
)
def test_ozon_message(shop, case, expected):
    shop.connect(ozon=case)
    assert fire(shop) is Outcome.SENT
    assert [part for part in expected if part not in shop.messages[0]] == []


def test_calm_day_is_one_line(shop):
    shop.connect(wildberries="low_data", ozon="ozon_big_shop")
    fire(shop)
    assert "\n" not in shop.messages[0]
    assert shop.messages[0].endswith("Делать ничего не нужно.")


def test_two_shops_get_one_message_with_one_task(shop):
    shop.connect(wildberries="stockout", ozon="ozon_ads_stopped")
    fire(shop)
    (message,) = shop.messages
    assert message.index("Плед") < message.index("Органайзер")
    assert message.count("Сделать сегодня") == 1


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("401", "Токен неверный или истёк"),
        ("403", "нет категории «Аналитика»"),
        ("429", "ограничила число запросов"),
        ("503", "кабинет не ответил"),
        ("zero", "ноль заказов за всю неделю"),
    ],
)
def test_unread_cabinet_is_never_calm(shop, case, reason):
    shop.connect(wildberries=case)
    fire(shop)
    (message,) = shop.messages
    assert reason in message
    assert "сегодня без сводки" in message
    assert "Срочного нет" not in message
    assert statuses(shop) == ["partial"]


def test_unread_shop_comes_later_the_same_day_once(shop):
    shop.connect(wildberries="503", ozon="ozon_no_cause")
    fire(shop, at(9))
    assert fire(shop, at(10)) is Outcome.NOTHING_NEW
    shop.connect(wildberries="stockout", ozon="ozon_no_cause")
    fire(shop, at(11))
    assert fire(shop, at(12)) is Outcome.SKIPPED

    first, second = shop.messages
    assert "Wildberries: сегодня без сводки" in first and "Органайзер" in first
    assert "Плед" in second and "Органайзер" not in second


def test_expired_key_does_not_promise_retry(shop):
    shop.connect(wildberries="401", ozon="503")
    fire(shop)
    wildberries, ozon = shop.messages[0].split("<b>Ozon")
    assert "попробую ещё" not in wildberries
    assert ozon.count("попробую ещё") == 1


def test_second_fire_reads_and_sends_nothing(shop):
    shop.connect(wildberries="stockout")
    fire(shop, at(9))
    calls = len(shop.calls())
    assert fire(shop, at(10)) is Outcome.SKIPPED
    assert (len(shop.messages), len(shop.calls())) == (1, calls)


def test_next_day_starts_again(shop):
    shop.connect(wildberries="low_data")
    fire(shop, at(9) - timedelta(days=1))
    fire(shop, at(9))
    assert len(shop.messages) == 2


def test_computer_slept_until_afternoon(shop):
    shop.connect(wildberries="low_data")
    assert fire(shop, at(15, 40)) is Outcome.SENT


def test_too_early_and_too_late_are_silent(shop):
    shop.connect(wildberries="low_data")
    assert {fire(shop, at(8, 59)), fire(shop, at(21))} == {Outcome.SKIPPED}
    assert shop.messages == []
    assert statuses(shop) == ["skipped-out-of-window"] * 2


def test_pause_stops_schedule_but_not_person(shop):
    shop.connect(wildberries="low_data")
    shop.workplace.pause()
    assert fire(shop) is Outcome.SKIPPED
    assert work(shop.workplace, Trigger.PERSON, at(9))[0] is Outcome.SENT
    shop.workplace.resume()
    assert fire(shop) is Outcome.SKIPPED


def test_refused_message_goes_later_without_second_reading(shop):
    shop.connect(wildberries="stockout")
    shop.telegram.refuse = 502
    assert fire(shop, at(9)) is Outcome.NOT_DELIVERED
    calls = len(shop.calls())
    assert "товар кончился" in shop.workplace.brief.read_text(encoding="utf-8")

    shop.telegram.refuse = None
    assert fire(shop, at(10)) is Outcome.SENT
    assert (len(shop.messages), len(shop.calls())) == (1, calls)
    assert statuses(shop) == ["failed", "ok"]


def test_two_shifts_at_once(shop):
    shop.connect(wildberries="low_data")
    with shop.workplace.exclusive(), pytest.raises(BusyError):
        fire(shop)


def test_program_error_is_reported_not_hidden(shop, monkeypatch):
    shop.connect(wildberries="stable")
    monkeypatch.setenv("PYTHONPATH", "")
    monkeypatch.setenv("FAKE_SERVERS", "")
    monkeypatch.setattr("morning_analyst.cabinet.sys.executable", "нет-такой-программы")
    fire(shop)
    assert "в программе ошибка" in shop.messages[0]


def test_token_stays_out_of_every_file_but_keys(shop):
    shop.connect(wildberries="stockout", telegram_token="1:секрет")
    shop.telegram.refuse = 401
    fire(shop)
    leaks = [
        path.name
        for path in shop.workplace.root.rglob("*")
        if path.is_file() and "секрет" in path.read_text(encoding="utf-8")
    ]
    assert leaks == ["keys.json"]
