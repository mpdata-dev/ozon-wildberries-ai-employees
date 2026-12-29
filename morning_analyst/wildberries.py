"""Сводка по Wildberries. Порядок вызовов и правила причин — из навыка seller-analyst, calls.md."""

import json
from dataclasses import dataclass
from datetime import timedelta

from morning_analyst.cabinet import CabinetError, Server, read_cabinet
from morning_analyst.digest import (
    Cause,
    News,
    Shop,
    days_text,
    number_text,
    plural,
    rubles,
    short_title,
)
from morning_analyst.verdict import (
    DAYS,
    PRICE_RISE,
    calm,
    check_not_empty,
    fall_news,
    is_fall,
    is_wide,
    price_drop_cause,
    price_rise_cause,
    since_text,
    sold_out_cause,
    supply_news,
    supply_note,
    wide_news,
    with_empty_stock,
)

PAGE = 1000
ANSWERS_WITH_TWO_WEEKS = 4
CAMPAIGN_STATUSES = "7,9,11"
CAMPAIGNS_PER_REQUEST = 50
ADS_HOST = "advert-api.wildberries.ru"
ADS_STATS = "/api/advert/v4/fullstats"
OWN_CLICKS = "direct"
# Коды WB в officeMissingTime.hours.
ABSENT_ALL_PERIOD, NOT_COUNTED = -4, -3
AVAILABILITY = ["deficient", "actual", "balanced", "nonActual", "nonLiquid", "invalidData"]
# Реклама причина, если пропавшие клики закрывают больше половины пропавших переходов.
ADS_SHARE = 0.5
OPENS, ORDERS_PER_OPEN, UNIT_PRICE = "переходы", "заказы на переход", "цена штуки"


@dataclass(frozen=True)
class Ads:
    """Клики рекламы товара за прошлую и последнюю неделю."""

    clicks: tuple[int, int]
    campaign: str

    @property
    def lost(self):
        return self.clicks[0] - self.clicks[1]


@dataclass
class Findings:
    """Что кабинет ответил о главном товаре. None — не прочитано."""

    days: dict | None = None
    empty_days: int = 0
    missing_days: int | None = None
    lost_sizes: list[str] | None = None
    on_wb: int = 0
    on_own: int = 0
    ads: Ads | None = None


def read(keys, home, sales_drop, week):
    """Читает кабинет и возвращает News или Calm.

    Raises:
        CabinetError: заказы прочитать не удалось.
        EmptyReportError: у всех товаров ноль заказов за неделю.
    """
    return read_cabinet(
        Server.WILDBERRIES,
        {"WB_API_TOKEN": keys["wb_token"]},
        home,
        sales_drop.allow_reads.is_allowed,
        lambda cabinet: read_shop(cabinet, sales_drop, week),
    )


async def read_shop(cabinet, sales_drop, week):
    """То же, что read, по уже подключённому кабинету."""
    skipped = []
    answers = await _read_funnel(cabinet, week, skipped)
    products = sales_drop.decompose.read_answers(map(json.dumps, answers))
    analysis = sales_drop.decompose.analyze(products)
    check_not_empty(analysis["магазин"]["по неделям"])

    if not is_fall(analysis):
        cancels = _cancels_news(analysis, week) if analysis["отмены выросли"] else None
        return (
            cancels
            or supply_news(Shop.WILDBERRIES, analysis)
            or calm(Shop.WILDBERRIES, analysis, skipped)
        )
    if is_wide(sales_drop, analysis, products):
        return wide_news(Shop.WILDBERRIES, analysis, week, skipped)

    row = analysis["главные товары"][0]
    findings = await _investigate(cabinet, sales_drop, week, row, _find_card(answers, row), skipped)
    supply = supply_note(analysis, row["название"])
    return _describe_fall(analysis, week, row, findings, skipped, supply)


def _describe_fall(analysis, week, row, findings, skipped, supply):
    checked = ["остатки", "цену", "рекламу", "отмены"]
    return fall_news(
        Shop.WILDBERRIES,
        analysis,
        week,
        find_cause(row, findings),
        checked=[each for each in checked if each not in skipped],
        skipped=skipped,
        title=row["название"],
        product_id=str(row["nmId"]),
        link=f"https://www.wildberries.ru/catalog/{row['nmId']}/detail.aspx",
        note=" ".join(filter(None, [_cancels_note(analysis), supply])),
        facts={
            "товар": row,
            "по дням": findings.days,
            "дней без товара на складах WB": findings.missing_days,
            "клики с рекламы": findings.ads and findings.ads.clicks,
        },
    )


async def _read_funnel(cabinet, week, skipped):
    """Восемь недель по две в ответе. Нужны последние две, остальные показывают обычную неделю."""
    answers = []
    for number in range(ANSWERS_WITH_TWO_WEEKS):
        shift = timedelta(days=2 * DAYS * number)
        try:
            answers += await _read_two_weeks(cabinet, week, shift)
        except CabinetError:
            if not number:
                raise
            skipped.append("прошлые недели")
            break
    return answers


async def _read_two_weeks(cabinet, week, shift):
    pages = []
    while not pages or len(pages[-1]["data"]["products"]) == PAGE:
        body = {
            "selectedPeriod": _period(week.start - shift, week.until - shift),
            "pastPeriod": _period(week.past_start - shift, week.past_until - shift),
            "nmIds": [],
            "skipDeletedNm": False,
            "orderBy": {"field": "orderSum", "mode": "desc"},
            "limit": PAGE,
            "offset": PAGE * len(pages),
        }
        pages.append(
            await cabinet.call("wb_call_method", operation_id="wb_analytics_funnel", body=body)
        )
    return pages


def _period(start, end):
    return {"start": start.isoformat(), "end": end.isoformat()}


def _find_card(answers, row):
    cards = (item["product"] for answer in answers for item in answer["data"]["products"])
    return next(card for card in cards if card["nmId"] == row["nmId"])


async def _investigate(cabinet, sales_drop, week, row, card, skipped):
    """Проверяет дни, наличие, размеры и рекламу. Чего не отдали, записывает в skipped."""
    nm_id = row["nmId"]
    findings = Findings(on_wb=card["stocks"]["wb"], on_own=card["stocks"]["mp"])

    async def attempt(name, reading):
        try:
            return await reading
        except CabinetError:
            skipped.append(name)
            return None

    days = await attempt("заказы по дням", _read_days(cabinet, nm_id, week))
    if days:
        findings.empty_days = sum(not day["units"] for day in days)
        findings.days = sales_drop.days.describe(_past_week(row), days, DAYS)
    findings.missing_days = await attempt(
        "был ли товар на складе всю неделю", _read_missing_days(cabinet, nm_id, week)
    )
    findings.lost_sizes = await attempt("размеры", _read_lost_sizes(cabinet, nm_id))
    findings.ads = await attempt("рекламу", _read_ads(cabinet, nm_id, week))
    return findings


def _past_week(row):
    weeks = row["по неделям"]
    names = {"opens": "переходы", "carts": "корзины", "units": "штуки", "money": "сумма"}
    return {key: weeks[name][-2] for key, name in names.items()}


async def _read_days(cabinet, nm_id, week):
    answer = await cabinet.call(
        "wb_call_method",
        operation_id="wb_post_api_analytics_sales_funnel_products_history",
        body={
            "selectedPeriod": _period(week.start, week.until),
            "nmIds": [nm_id],
            "aggregationLevel": "day",
        },
    )
    return [
        {
            "day": day["date"],
            "opens": day["openCount"],
            "carts": day["cartCount"],
            "units": day["orderCount"],
            "money": day["orderSum"],
        }
        for product in answer
        for day in product["history"]
    ]


async def _read_missing_days(cabinet, nm_id, week):
    """Сколько дней недели товара не было на складах WB."""
    answer = await cabinet.call(
        "wb_call_method",
        operation_id="wb_post_api_stocks_report_products_products",
        body={
            "nmIDs": [nm_id],
            "currentPeriod": _period(week.start, week.until),
            "stockType": "",
            "skipDeletedNm": False,
            "availabilityFilters": AVAILABILITY,
            "orderBy": {"field": "officeMissingTime", "mode": "desc"},
            "limit": 100,
            "offset": 0,
        },
    )
    missing = [item["metrics"]["officeMissingTime"] for item in answer["data"]["items"]]
    if not missing or missing[0]["hours"] == NOT_COUNTED:
        return None
    return DAYS if missing[0]["hours"] == ABSENT_ALL_PERIOD else missing[0]["days"]


async def _read_lost_sizes(cabinet, nm_id):
    """Размеры, которые есть в ценах, а на складах WB их нет."""
    prices = await cabinet.call("wb_get_prices", filter_nm_id=nm_id)
    stocks = await cabinet.call("wb_get_stocks", nm_ids=[nm_id])
    in_stock = {item["chrtId"] for item in stocks["data"]["items"] if item["quantity"] > 0}
    sizes = [size for goods in prices["data"]["listGoods"] for size in goods["sizes"]]
    lost = [size["techSizeName"] for size in sizes if size["sizeID"] not in in_stock]
    return lost if len(lost) < len(sizes) else []


async def _read_ads(cabinet, nm_id, week):
    answer = await cabinet.call(
        "wb_fetch_all",
        operation_id="wb_get_api_advert_adverts",
        query={"statuses": CAMPAIGN_STATUSES},
    )
    names = {
        campaign["advertId"]: campaign["settings"]["name"]
        for campaign in answer["items"]
        if nm_id in (item["nmId"] for item in campaign["nms"])
    }
    rows = []
    for ids in _in_portions(list(names), CAMPAIGNS_PER_REQUEST):
        stats = await cabinet.call(
            "wb_get_raw",
            host=ADS_HOST,
            path=ADS_STATS,
            query={
                "advertIds": ",".join(map(str, ids)),
                "beginDate": week.past_start.isoformat(),
                "endDate": week.until.isoformat(),
            },
        )
        rows += [
            row
            for row in stats["rows"]
            if row["nmId"] == nm_id and row["conversionType"] == OWN_CLICKS
        ]
    return _add_up_ads(rows, names, week.start.isoformat())


def _in_portions(items, size):
    return [items[start : start + size] for start in range(0, len(items), size)]


def _add_up_ads(rows, names, week_start):
    """Складывает клики по неделям и называет кампанию, которая потеряла больше всех."""
    clicks = {}
    for row in rows:
        weeks = clicks.setdefault(row["advertId"], [0, 0])
        weeks[row["date"][:10] >= week_start] += row["clicks"]
    past, last = (sum(weeks[number] for weeks in clicks.values()) for number in (0, 1))
    worst = max(clicks, key=lambda each: clicks[each][0] - clicks[each][1], default=None)
    return Ads((past, last), names.get(worst, ""))


def find_cause(row, findings):
    """Идёт по порядку навыка: наличие, потом показатель, который сломался, потом реклама."""
    supply = _supply_cause(row, findings)
    if supply:
        return supply
    cause = _broken_part_cause(row, findings)
    return cause if findings.on_wb + findings.on_own else with_empty_stock(cause)


def _broken_part_cause(row, findings):
    broken = row.get("причина", {}).get("части", [])
    if not broken:
        return Cause(
            "Одной причины не видно: упало сразу несколько показателей.",
            "откройте карточку как покупатель, проверьте цену, отзывы и срок доставки."
            " Цену пока не меняйте.",
            maybe_outside=True,
            explains_fall=False,
        )
    causes = {OPENS: _opens_cause, ORDERS_PER_OPEN: _orders_cause, UNIT_PRICE: _price_cause}
    return causes[broken[0]](row, findings)


def _last_two(row, name):
    return row["по неделям"][name][-2:]


def _supply_cause(row, findings):
    if findings.on_wb + findings.on_own == 0 and (findings.empty_days or findings.missing_days):
        return sold_out_cause(findings.days, findings.empty_days)
    if findings.on_wb == 0 and findings.on_own and findings.missing_days:
        before, now = _last_two(row, "штук на 100 корзин")
        return Cause(
            "на складах WB товара нет, он едет с вашего склада, и доставка могла стать дольше."
            f" На 100 корзин заказывают {number_text(now)} шт., было {number_text(before)}.",
            "проверьте срок доставки в карточке и решите, везти ли товар на склад WB.",
        )
    if findings.missing_days and findings.on_wb:
        return Cause(
            f"товара не было на складе WB {days_text(findings.missing_days)}."
            f" Сейчас он снова есть, {number_text(findings.on_wb)} шт.",
            "запланируйте следующую поставку раньше, чем товар кончится снова.",
        )
    return None


def _opens_cause(row, findings):
    before, now = _last_two(row, "переходы")
    text = (
        f"карточку реже открывают. {plural(round(now), 'переход', 'перехода', 'переходов')}"
        f" за неделю, было {number_text(before)}."
    )
    ads = findings.ads
    if ads and ads.lost > (before - now) * ADS_SHARE:
        return Cause(
            f"стало меньше кликов с рекламы, поэтому карточку реже открывают."
            f" За неделю {number_text(ads.clicks[1])}, было {number_text(ads.clicks[0])}.",
            f"откройте кампанию «{ads.campaign}», проверьте бюджет, баланс и ставку.",
        )
    return Cause(
        text + since_text(findings.days),
        "проверьте, не вышел ли товар из акции и на каком он месте в поиске.",
        maybe_outside=True,
    )


def _orders_cause(row, findings):
    price_before, price_now = _last_two(row, "цена штуки")
    if price_now and price_now >= price_before * PRICE_RISE:
        return price_rise_cause(price_before, price_now, findings.days)
    if findings.lost_sizes and not findings.on_own:
        sizes = ", ".join(findings.lost_sizes)
        return Cause(
            f"на складах WB кончились размеры {sizes}, и заказывать стали реже.",
            f"проверьте, едет ли поставка этих размеров: {sizes}.",
        )
    return _carts_cause(row, findings)


def _carts_cause(row, findings):
    carts_before, carts_now = _last_two(row, "корзин на 100 переходов")
    orders_before, orders_now = _last_two(row, "штук на 100 корзин")
    if _fell_more(carts_before, carts_now, orders_before, orders_now):
        return Cause(
            "товар реже кладут в корзину."
            f" На 100 переходов {number_text(carts_now)} раз, было {number_text(carts_before)}."
            + since_text(findings.days),
            "откройте карточку как покупатель, проверьте цену со скидкой WB и свежие отзывы.",
            maybe_outside=True,
        )
    return Cause(
        "из корзины реже заказывают."
        f" На 100 корзин {number_text(orders_now)} шт., было {number_text(orders_before)}."
        + since_text(findings.days),
        "проверьте срок доставки в карточке и свежие отзывы.",
        maybe_outside=True,
    )


def _fell_more(first_before, first_now, second_before, second_now):
    """Сравнивает, какая из двух долей упала сильнее."""
    if not (first_before and second_before):
        return True
    return (first_now or 0) / first_before <= (second_now or 0) / second_before


def _price_cause(row, _findings):
    return price_drop_cause(*_last_two(row, "цена штуки"))


def _cancels_news(analysis, week):
    """Заказов столько же, а отмен больше: денег придёт меньше."""
    worst, extra = analysis["у кого отмены выросли сильнее"][0], _extra_cancels(analysis)
    before, now = worst["отменено, штук"]
    return News(
        Shop.WILDBERRIES,
        extra,
        f"{short_title(worst['название'])}: отменили {number_text(now)} шт. за неделю,"
        f" было {number_text(before)}.",
        f"Весь магазин на Wildberries: отменили на {rubles(extra)} больше. {week.compared()}",
        Cause(
            "Почему отменяют, программам кабинет не показывает.",
            "посмотрите в кабинете причины отмен, срок доставки и свежие отзывы на товар.",
            explains_fall=False,
        ),
        checked=["заказы", "отмены"],
    )


def _extra_cancels(analysis):
    total = analysis["магазин"]
    return total["изменение, руб"] - total["изменение за вычетом отмен, руб"]


def _cancels_note(analysis):
    if not analysis["отмены выросли"]:
        return ""
    return f"Отмен тоже стало больше: на {rubles(_extra_cancels(analysis))} за неделю."
