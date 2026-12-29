"""Одна смена: прочитать кабинеты, собрать сообщение, отправить и записать в журнал."""

import logging
from dataclasses import replace
from datetime import datetime, timedelta
from enum import Enum, auto

import httpx

from morning_analyst import ozon, rivals, sales_drop, telegram, wildberries
from morning_analyst.cabinet import CabinetError, Failure
from morning_analyst.digest import News, Shop, Unread, compose, escape, plain_text
from morning_analyst.explain import explain
from morning_analyst.verdict import EmptyReportError, Week
from morning_analyst.workplace import WINDOW_END, Verdict, decide

log = logging.getLogger(__name__)

READERS = {Shop.WILDBERRIES: wildberries.read, Shop.OZON: ozon.read}
KEY_OF_SHOP = {Shop.WILDBERRIES: "wb_token", Shop.OZON: "ozon_api_key"}
NEW_KEY = {
    Shop.WILDBERRIES: (
        "Выпустите новый токен и введите его командой morning-analyst hire, сводка придёт сразу."
    ),
    Shop.OZON: (
        "Создайте новый ключ и введите его командой morning-analyst hire, сводка придёт сразу."
    ),
}
BAD_KEY = {
    Shop.WILDBERRIES: "Токен неверный или истёк: он работает 180 дней.",
    Shop.OZON: "Ключ неверный или истёк: он работает 3 месяца.",
}
NO_RIGHTS = {
    Shop.WILDBERRIES: "У токена нет категории «Аналитика».",
    Shop.OZON: "Ключу не хватает прав, нужна роль «Admin read only».",
}
CHECK_YOURSELF = "Заказы за неделю пока посмотрите в кабинете сами."


class Trigger(Enum):
    SCHEDULE = auto()
    PERSON = auto()


class Outcome(Enum):
    SENT = auto()
    SKIPPED = auto()
    NOTHING_NEW = auto()
    NOT_DELIVERED = auto()


def work(workplace, trigger, now=None):
    """Готовит и отправляет сводку.

    По расписанию соблюдает паузу, окно и одну сводку в день. По просьбе человека шлёт всегда.

    Returns:
        Outcome и текст сообщения без разметки, если оно было.
    """
    now = now or datetime.now().astimezone()
    with workplace.exclusive():
        keys, settings, today = workplace.keys(), workplace.settings(), workplace.today(now)
        shops = [shop for shop in Shop if keys.get(KEY_OF_SHOP[shop])]
        if trigger is Trigger.PERSON:
            today.sent, today.told_unread, today.undelivered = [], [], ""
        else:
            is_done = set(today.sent) >= set(shops) and not today.undelivered
            verdict = decide(now, settings.start_time, workplace.is_paused, is_done)
            if verdict is not Verdict.RUN:
                # Повторов по одиннадцать в день, в журнале они только мешали бы.
                if verdict is not Verdict.ALREADY_RAN:
                    workplace.record(now, verdict)
                return Outcome.SKIPPED, ""

        if not today.undelivered:
            will_retry = trigger is Trigger.SCHEDULE and now.hour + 1 < WINDOW_END.hour
            _prepare(workplace, keys, settings, today, shops, now, will_retry)
        return _deliver(workplace, keys, settings, today, now)


def _prepare(workplace, keys, settings, today, shops, now, will_retry):
    """Читает площадки, по которым сводки ещё не было. О том же сбое второй раз не пишет."""
    week = Week(now.date() - timedelta(days=1))
    reports = [
        _read_shop(workplace, keys, shop, week) for shop in shops if shop.value not in today.sent
    ]
    fresh = [
        report
        for report in reports
        if not (isinstance(report, Unread) and report.shop.value in today.told_unread)
    ]
    for report in fresh:
        done = today.told_unread if isinstance(report, Unread) else today.sent
        done.append(report.shop.value)
    if fresh:
        today.undelivered = _write_message(fresh, keys, settings, will_retry)
        workplace.brief.write_text(plain_text(today.undelivered) + "\n", encoding="utf-8")
        workplace.save_today(today)


def _deliver(workplace, keys, settings, today, now):
    message = today.undelivered
    unread = [shop for shop in today.told_unread if shop not in today.sent]
    notes = f"не прочитано: {', '.join(unread)}" if unread else ""
    if not message:
        workplace.record(now, "partial", notes)
        return Outcome.NOTHING_NEW, ""
    try:
        telegram.send(keys["telegram_token"], settings.chat_id, message)
    except telegram.TelegramError as error:
        workplace.record(now, "failed", f"Telegram не принял сводку: {error}")
        return Outcome.NOT_DELIVERED, plain_text(message)
    today.undelivered = ""
    workplace.save_today(today)
    workplace.record(now, "partial" if unread else "ok", notes)
    return Outcome.SENT, plain_text(message)


def _read_shop(workplace, keys, shop, week):
    """Превращает любой сбой в честное «данных нет»."""
    try:
        calculation = sales_drop.load(workplace.root)
        return READERS[shop](keys, workplace.connector_home, calculation, week)
    except CabinetError as error:
        log.warning("%s: %s", shop, error)
        return _unread(shop, error.failure)
    except EmptyReportError:
        return Unread(
            shop,
            "Кабинет показал ноль заказов за всю неделю, и этому числу я не верю:"
            " отчёт мог не загрузиться, а карточки могли скрыть.",
            "Откройте кабинет и проверьте, видны ли карточки покупателям.",
        )
    except httpx.HTTPError as error:
        log.warning("%s: %s", shop, type(error).__name__)
        return Unread(shop, "Данных нет: не скачался расчёт с GitHub.", CHECK_YOURSELF)
    # Программа работает без человека: молчание после сбоя выглядело бы как спокойный день.
    except (Exception, SystemExit):
        log.exception("%s: ошибка программы", shop)
        return Unread(
            shop, "Данных нет: в программе ошибка, она записана в run.log.", CHECK_YOURSELF
        )


def _unread(shop, failure):
    if failure is Failure.BAD_KEY:
        return Unread(shop, BAD_KEY[shop], NEW_KEY[shop], helps_retry=False)
    if failure is Failure.NO_RIGHTS:
        return Unread(shop, NO_RIGHTS[shop], NEW_KEY[shop], helps_retry=False)
    if failure is Failure.TOO_MANY_REQUESTS:
        return Unread(shop, "Данных нет: площадка ограничила число запросов.", CHECK_YOURSELF)
    return Unread(shop, "Данных нет: кабинет не ответил.", CHECK_YOURSELF)


def _write_message(reports, keys, settings, will_retry):
    main = max(
        (each for each in reports if isinstance(each, News)),
        key=lambda each: each.lost,
        default=None,
    )
    if main and main.cause.maybe_outside:
        _add_rivals(main, keys.get("mpdata_key"))
    message = compose(reports, will_retry)
    if main and main.facts and settings.claude:
        note = explain(settings.claude, plain_text(message), main.facts)
        message += f"\n\nПояснение Claude: {escape(note)}" if note else ""
    return message


def _add_rivals(news, key):
    name = "цены конкурентов"
    if not key:
        news.skipped.append(name)
        return
    try:
        found = rivals.compare(news.shop, news.title, news.product_id, key)
    except httpx.HTTPError as error:
        log.warning("MPData: %s", type(error).__name__)
        found = None
    if found:
        news.cause = replace(news.cause, text=f"{news.cause.text} {found}")
        news.checked.append(name)
    else:
        news.skipped.append(name)
