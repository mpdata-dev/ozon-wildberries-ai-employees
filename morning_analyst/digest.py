"""Сообщение утренней сводки: сколько потеряно, возможная причина, одно дело.

Порядок взят из scheduled-digest Anthropic (Apache-2.0): сначала дорогое, у каждой записи
заголовок с числом и следующий шаг, а чего не прочитали, названо прямо. См. THIRD_PARTY.md.
"""

import html
from dataclasses import dataclass, field, replace
from enum import StrEnum

BOLD, BOLD_END = "<b>", "</b>"
MONTHS = (
    "января февраля марта апреля мая июня июля августа сентября октября ноября декабря"
).split()
MAX_TITLE = 60
NBSP = "\u00a0"


class Shop(StrEnum):
    WILDBERRIES = "Wildberries"
    OZON = "Ozon"


@dataclass(frozen=True)
class Cause:
    """Возможная причина и дело на сегодня.

    maybe_outside: в кабинете поломки не видно, есть смысл посмотреть цены конкурентов.
    explains_fall: текст называет возможную причину падения, перед ним пишем «Возможная причина:».
    """

    text: str
    action: str
    maybe_outside: bool = False
    explains_fall: bool = True


@dataclass
class News:
    """Есть о чём написать."""

    shop: Shop
    lost: int
    headline: str
    details: str
    cause: Cause
    checked: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    title: str = ""
    product_id: str = ""
    link: str = ""
    note: str = ""
    facts: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Calm:
    """Срочного нет."""

    shop: Shop
    summary: str
    skipped: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Unread:
    """Данные не прочитаны. Это не «всё спокойно»."""

    shop: Shop
    reason: str
    action: str
    helps_retry: bool = True


def compose(reports, will_retry=False):
    """Собирает сообщение с разметкой Telegram. Дело в нём одно, на самую большую потерю."""
    reports = [_escaped(report) for report in reports]
    news = sorted(_pick(reports, News), key=lambda each: each.lost, reverse=True)
    calm, unread = _pick(reports, Calm), _pick(reports, Unread)
    if not news and not unread:
        return _calm_line(calm)
    blocks = [_news_block(each, is_main=not number) for number, each in enumerate(news)]
    blocks += _unread_blocks(unread, will_retry)
    blocks += [f"{each.shop}: {_calm_summary(each)}." for each in calm]
    return "\n\n".join(blocks)


def escape(text):
    """Название товара с «<» или «&» Telegram иначе принял бы за разметку и отклонил сообщение."""
    return html.escape(text, quote=False)


def plain_text(message):
    """То же сообщение без разметки: для экрана, файла и Claude."""
    return html.unescape(message.replace(BOLD, "").replace(BOLD_END, ""))


def _escaped(report):
    if not isinstance(report, News):
        return report
    cause = replace(
        report.cause, text=escape(report.cause.text), action=escape(report.cause.action)
    )
    return replace(
        report,
        headline=escape(report.headline),
        details=escape(report.details),
        note=escape(report.note),
        cause=cause,
    )


def _pick(reports, kind):
    return [report for report in reports if isinstance(report, kind)]


def _calm_line(calm):
    shops = ". ".join(f"{each.shop}: {_calm_summary(each)}" for each in calm)
    # Часть не прочитана — обещать, что дел нет, нельзя.
    if any(each.skipped for each in calm):
        return f"{shops}."
    return f"Срочного нет. {shops}. Делать ничего не нужно."


def _calm_summary(calm):
    skipped = f", не проверил {', '.join(calm.skipped)}" if calm.skipped else ""
    return calm.summary + skipped


def _news_block(news, is_main):
    parts = [f"{BOLD}{news.headline}{BOLD_END}\n{news.details}", _cause_text(news.cause)]
    if is_main:
        # Ссылка нужна, когда дело — открыть карточку.
        link = f"\n{news.link}" if news.cause.maybe_outside and news.link else ""
        parts.append(f"{BOLD}Сделать сегодня:{BOLD_END} {news.cause.action}{link}")
    notes = [news.note] if news.note else []
    if news.checked:
        notes.append(f"Проверил: {', '.join(news.checked)}.")
    if news.skipped:
        notes.append(f"Не проверил: {', '.join(news.skipped)}.")
    return "\n\n".join([*parts, "\n".join(notes)]).strip()


def _cause_text(cause):
    return f"Возможная причина: {cause.text}" if cause.explains_fall else cause.text


def _unread_blocks(unread, will_retry):
    """Одинаковый сбой на обеих площадках описывает один раз."""
    shops = {}
    for each in unread:
        shops.setdefault((each.reason, each.action), []).append(each.shop)
    blocks = [
        f"{BOLD}{' и '.join(names)}: сегодня без сводки.{BOLD_END} {reason}\n\n{action}"
        for (reason, action), names in shops.items()
    ]
    if will_retry and any(each.helps_retry for each in unread):
        blocks.append("В течение дня попробую ещё.")
    return blocks


def rubles(amount):
    return f"{_grouped(amount)}{NBSP}₽"


def signed_rubles(amount):
    return f"{_sign(amount)}{rubles(abs(amount))}"


def signed_percent(percent):
    return f"{_sign(percent)}{abs(round(percent))}%"


def _sign(amount):
    # Округлённый до нуля процент знака не получает.
    rounded = round(amount)
    return "−" if rounded < 0 else "+" if rounded > 0 else ""


def _grouped(amount):
    return f"{round(amount):,}".replace(",", NBSP)


def number_text(amount):
    """Число для человека: разряды через пробел, дробная часть через запятую."""
    whole = round(amount)
    return _grouped(whole) if abs(amount - whole) < 0.05 else f"{amount:.1f}".replace(".", ",")


def plural(number, one, few, many):
    """Ставит слово рядом с числом: 1 день, 2 дня, 5 дней."""
    if number % 10 == 1 and number % 100 != 11:
        word = one
    elif number % 10 in (2, 3, 4) and number % 100 not in (12, 13, 14):
        word = few
    else:
        word = many
    return f"{_grouped(number)}{NBSP}{word}"


def days_text(number):
    return plural(number, "день", "дня", "дней")


def date_text(day):
    return f"{day.day}{NBSP}{MONTHS[day.month - 1]}"


def period_text(start, end):
    first = str(start.day) if start.month == end.month else f"{date_text(start)} "
    separator = "–" if start.month == end.month else "– "
    return f"{first}{separator}{date_text(end)}"


def short_title(title):
    title = " ".join(title.split())
    return title if len(title) <= MAX_TITLE else title[:MAX_TITLE].rsplit(" ", 1)[0] + "…"
