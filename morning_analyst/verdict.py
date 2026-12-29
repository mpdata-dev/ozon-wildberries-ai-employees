"""Общее для обеих площадок: день спокойный или нет и о каком товаре писать.

Числа и вывод даёт расчёт sales-drop, здесь их переводят в сводку.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from morning_analyst.digest import (
    Calm,
    Cause,
    News,
    date_text,
    days_text,
    number_text,
    period_text,
    plural,
    rubles,
    short_title,
    signed_percent,
    signed_rubles,
)

DAYS = 7
FALL = "падение"
PRODUCT_FELL = "магазин почти на месте, просел товар"
USUAL_WEEK = "неделя обычная, прошлая была сильнее"
FEW_ORDERS = "данных мало"
URGENT_SUPPLY_DAYS = 7
# Меньше этого не «много товаров просело», а один или два.
MIN_WIDE_PRODUCTS = 3
WIDE_SHARE = 0.5
PRICE_RISE = 1.03
SOLD_OUT_ACTION = "узнайте, когда приедет поставка"
PROFIT_LIMIT = "новая цена выгоднее, только если со штуки по старой зарабатывали меньше, руб"


class EmptyReportError(Exception):
    """Кабинет ответил, но заказов в ответе нет ни у одного товара."""


@dataclass(frozen=True)
class Week:
    """Две недели, которые сравнивает сводка."""

    until: date

    @property
    def start(self):
        return self.until - timedelta(days=DAYS - 1)

    @property
    def past_until(self):
        return self.start - timedelta(days=1)

    @property
    def past_start(self):
        return self.past_until - timedelta(days=DAYS - 1)

    def compared(self):
        return (
            f"Сравнил {period_text(self.start, self.until)}"
            f" с {period_text(self.past_start, self.past_until)}."
        )


def check_not_empty(shop_weeks):
    """Ноль заказов за всю неделю похож на незагруженный отчёт, а не на спокойный день."""
    if not shop_weeks["сумма"][-1]:
        raise EmptyReportError


def is_fall(analysis):
    return analysis["вывод"] in (FALL, PRODUCT_FELL)


def is_wide(sales_drop, analysis, products):
    """Потерю размазало по магазину: два самых упавших товара дали меньше половины."""
    if analysis["все товары упали одинаково"]:
        return True
    losses = [sales_drop.decompose.loss_of(product) for product in products]
    falls = sorted((loss for loss in losses if loss > 0), reverse=True)
    return len(falls) >= MIN_WIDE_PRODUCTS and sum(falls[:2]) < sum(falls) * WIDE_SHARE


def wide_news(shop, analysis, week, skipped):
    """Просели многие товары: пишем о магазине, а не о самом упавшем товаре."""
    main, total = analysis["главные товары"][0], analysis["магазин"]
    lost = -total["изменение, руб"]
    return News(
        shop,
        lost,
        f"Магазин на {shop}: за неделю заказали на {rubles(lost)} меньше"
        f" ({signed_percent(total['изменение, %'])}).",
        f"Больше всех потерял товар {short_title(main['название'])}:"
        f" {signed_rubles(main['изменение, руб'])}. {week.compared()}",
        _wide_cause(analysis),
        checked=["все товары магазина"],
        skipped=skipped,
        facts={"магазин": total, "товаров": analysis["товаров"]},
    )


def _wide_cause(analysis):
    counts = analysis["товаров"]
    total = plural(counts["всего"], "товара", "товаров", "товаров")
    return Cause(
        f"просели сразу {counts['просело']} из {total}, поэтому дело вряд ли в одной карточке.",
        "проверьте в кабинете предупреждения, акции и срок доставки. Цены пока не меняйте:"
        " заказов могло стать меньше у всех.",
    )


def fall_news(shop, analysis, week, cause, **extra):
    """Сводка о падении. Главный товар в заголовке, магазин целиком строкой ниже."""
    main, total = analysis["главные товары"][0], analysis["магазин"]
    lost = -main["изменение, руб"]
    return News(
        shop=shop,
        lost=lost,
        headline=f"{short_title(main['название'])}: за неделю заказали на {rubles(lost)} меньше.",
        details=(
            f"Весь магазин на {shop}: {signed_rubles(total['изменение, руб'])}"
            f" ({signed_percent(total['изменение, %'])}). {week.compared()}"
        ),
        cause=cause,
        **extra,
    )


def supply_news(shop, analysis):
    """Заказы в норме, но товар уже кончился или кончится за неделю. Иначе None."""
    urgent = find_urgent_supply(analysis)
    if not urgent:
        return None
    row, title = urgent[0], short_title(urgent[0]["название"])
    demand = number_text(row["уходит в день"])
    if row["остаток"]:
        headline = (
            f"{title}: осталось {number_text(row['остаток'])} шт.,"
            f" примерно на {days_text(row['дней'])}."
        )
        cause = Cause(
            f"Уходит {demand} шт. в день, запас кончается.",
            "оформите поставку или проверьте, что она уже едет.",
            is_found=False,
        )
    else:
        headline = f"{title}: на складе 0 штук."
        cause = Cause(
            "Товар раскупили, поэтому завтра заказов может не быть.",
            f"{SOLD_OUT_ACTION}. Обычно заказывают {demand} шт. в день.",
            is_found=False,
        )
    summary = f"Заказы на {shop} в обычных пределах: {_shop_week(analysis)}."
    return News(shop, 0, headline, summary, cause)


def find_urgent_supply(analysis):
    """Товары, которые кончились или кончатся за неделю, самые срочные первыми."""
    supply = analysis["кончатся раньше чем через 30 дней"]
    # Остатки не прочитаны — вместо списка строка об этом.
    return [row for row in supply if isinstance(row, dict) and row["дней"] <= URGENT_SUPPLY_DAYS]


def calm(shop, analysis, skipped):
    verdict, total = analysis["вывод"], analysis["магазин"]
    if verdict == FEW_ORDERS:
        summary = "за прошлую неделю заказали меньше 30 штук, для выводов это мало"
    elif verdict == USUAL_WEEK:
        summary = (
            f"обычная неделя, {_shop_week(analysis)}, прошлая была сильнее"
            f" на {rubles(-total['изменение, руб'])}"
        )
    else:
        summary = f"заказы в обычных пределах, {_shop_week(analysis)}"
    return Calm(shop, summary, skipped)


def _shop_week(analysis):
    total = analysis["магазин"]
    change = total["изменение, %"]
    percent = f" ({signed_percent(change)})" if change is not None else ""
    return f"{rubles(total['по неделям']['сумма'][-1])} за неделю{percent}"


def sold_out_cause(days_found, empty_days):
    """Причина для товара, который кончился. Остаток 0 — факт, а день, когда кончился, — вывод."""
    lost_daily = lost_per_day(days_found)
    cost = ""
    if lost_daily:
        cost = f" Пока товара нет, заказывают примерно на {rubles(lost_daily)} в день меньше."
    without = f", без заказов {days_text(empty_days)}" if empty_days else ""
    return Cause(f"товар кончился. На складе 0 штук{without}.", f"{SOLD_OUT_ACTION}.{cost}")


def with_empty_stock(cause):
    """Причина в другом, но товара уже нет: первым делом поставка."""
    return Cause(
        cause.text, f"{SOLD_OUT_ACTION}. Сейчас на складе 0 штук.", is_found=cause.is_found
    )


def price_drop_cause(before, now):
    return Cause(
        f"товар подешевел. В среднем {rubles(now)} за штуку, было {rubles(before)}.",
        "узнайте, кто снизил цену: вы, акция или автоматическое правило.",
    )


def price_rise_cause(before, now, days_found):
    limit = (days_found or {}).get(PROFIT_LIMIT)
    action = "решите, оставить ли новую цену."
    if limit:
        action += (
            f" Она выгоднее, только если по старой вы зарабатывали со штуки меньше {rubles(limit)}."
        )
    return Cause(
        f"товар подорожал, и заказывать его стали реже. В среднем {rubles(now)} за штуку,"
        f" было {rubles(before)}.",
        action,
    )


def lost_per_day(days_found):
    return (days_found or {}).get("меньше в день на", {}).get("сумма")


def since_text(days_found):
    """День перелома словами или пустая строка, если его не видно."""
    try:
        day = date.fromisoformat((days_found or {}).get("перелом", ""))
    except ValueError:
        return ""
    # Перелом в первый день недели: он мог случиться и раньше, прошлую неделю по дням не читали.
    when = "не позже" if "когда началось" in days_found else "примерно"
    return f" Началось {when} {date_text(day)}."


def supply_note(analysis, main_title):
    """Другой товар, который кончился или скоро кончится: одной строкой, чтобы не потерялся."""
    others = [row for row in find_urgent_supply(analysis) if row["название"] != main_title]
    if not others:
        return ""
    title = short_title(others[0]["название"])
    if not others[0]["остаток"]:
        return f"Ещё кончился {title}."
    return f"Скоро кончится {title}: на {days_text(others[0]['дней'])}."
