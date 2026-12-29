"""Сводка по Ozon. Порядок вызовов и правила причин — из навыка seller-analyst, ozon.md."""

import asyncio
import json
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from morning_analyst.cabinet import CabinetError, Failure, Server, read_cabinet
from morning_analyst.digest import Cause, Shop, date_text, number_text, plural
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
# Страницы перекрываются, как в sales-drop: расчёт сам убирает повторы.
PAGE_STEP = 700
MAX_PAGES = 15
# Ozon отдаёт один отчёт в минуту.
REPORT_PAUSE_SECONDS = 61
REPORT_ATTEMPTS = 3
ADS_HOST = "api-performance.ozon.ru"
ADS_STATS = "/api/client/statistics/daily/json"
PAID_PER_CLICK = "SKU"
MAX_CAMPAIGNS = 10
STOPPED_REASONS = {
    "CAMPAIGN_STATE_STOPPED": "остановилась, не хватило бюджета",
    "CAMPAIGN_STATE_INACTIVE": "остановлена вручную",
}
ADS_SHARE = 0.5
UNITS, UNIT_PRICE = "штуки", "цена штуки"
FULL_STOCKS, FULL_LIST = "прочитаны у всех", "полный"
NEEDS_PREMIUM = "переходы, корзины и отмены (Ozon отдаёт их только с Premium Plus)"


@dataclass(frozen=True)
class Ads:
    """Клики и заказы с рекламы товара за прошлую и последнюю неделю."""

    clicks: tuple[int, int]
    orders: tuple[int, int]
    campaign: str
    state: str


@dataclass
class Orders:
    """Прочитанный магазин: расчёт, товары и акции главного товара."""

    analysis: dict
    products: list
    sale: str = ""


class Reports:
    """Отчёты Ozon: по одному в минуту, ответы складывает в файлы для расчёта."""

    def __init__(self, cabinet, folder):
        self._cabinet = cabinet
        self._folder = folder
        self._requests = 0
        self._files = 0

    async def read(self, dates, dimension, max_pages=MAX_PAGES, sku=None):
        """Листает отчёт до страницы короче тысячи строк."""
        body = {
            **dates,
            "dimension": dimension,
            "metrics": ["revenue", "ordered_units"],
            "sort": [{"key": "revenue", "order": "DESC"}],
            "limit": PAGE,
        }
        if sku:
            body["filters"] = [{"key": "sku", "op": "EQ", "value": sku}]
        files, rows = [], PAGE
        while rows == PAGE and len(files) < max_pages:
            page = await self._request(body | {"offset": PAGE_STEP * len(files)})
            rows = len(page["result"]["data"])
            files.append(self.save(page))
        return files

    async def _request(self, body):
        for attempt in range(REPORT_ATTEMPTS):
            if self._requests:
                await asyncio.sleep(REPORT_PAUSE_SECONDS)
            self._requests += 1
            try:
                return await self._cabinet.call(
                    "ozon_call_method", operation_id="ozon_analytics_data", body=body
                )
            except CabinetError as error:
                is_last = attempt == REPORT_ATTEMPTS - 1
                if error.failure != Failure.TOO_MANY_REQUESTS or is_last:
                    raise

    def save(self, answer):
        self._files += 1
        path = self._folder / f"{self._files}.json"
        path.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8")
        return path


def read(keys, home, sales_drop, week):
    """Читает кабинет и возвращает News или Calm.

    Raises:
        CabinetError: заказы прочитать не удалось.
        EmptyReportError: у всех товаров ноль заказов за неделю.
    """
    is_allowed = sales_drop.allow_reads.is_allowed
    orders = read_cabinet(
        Server.OZON,
        {"OZON_CLIENT_ID": keys["ozon_client_id"], "OZON_API_KEY": keys["ozon_api_key"]},
        home,
        is_allowed,
        lambda cabinet: _read_orders(cabinet, sales_drop, week),
    )
    analysis, products = orders.analysis, orders.products
    check_not_empty(analysis["магазин"]["по неделям"])
    skipped = _find_skipped(analysis)

    if not is_fall(analysis):
        urgent = supply_news(Shop.OZON, analysis)
        return urgent or calm(Shop.OZON, analysis, skipped)
    if is_wide(sales_drop, analysis, products):
        return wide_news(Shop.OZON, analysis, week, [*skipped, NEEDS_PREMIUM])
    row = analysis["главные товары"][0]
    ads = _try_ads(keys, home, is_allowed, row["sku"], week, skipped)
    checked = ["остатки"] * ("остатки" not in skipped) + ["цену"] + ["рекламу"] * bool(ads)
    return fall_news(
        Shop.OZON,
        analysis,
        week,
        find_cause(row, ads, orders.sale),
        checked=checked,
        skipped=[*skipped, NEEDS_PREMIUM],
        title=row["название"],
        product_id=row["sku"],
        link=f"https://www.ozon.ru/product/{row['sku']}/",
        note=supply_note(analysis, row["название"]),
        facts={"товар": row, "клики с рекламы": ads and ads.clicks, "акция": orders.sale},
    )


def _find_skipped(analysis):
    skipped = []
    if analysis["остатки"] != FULL_STOCKS:
        skipped.append("остатки")
    if not analysis["список товаров"].startswith(FULL_LIST):
        skipped.append("часть товаров, их слишком много")
    if len(analysis["магазин"]["по неделям"]["сумма"]) == 2:
        skipped.append("прошлые недели")
    return skipped


async def _read_orders(cabinet, sales_drop, week):
    ozon_sales = sales_drop.ozon_sales
    period = ozon_sales.Period(week.until, DAYS)
    with tempfile.TemporaryDirectory() as folder:
        reports, sales = Reports(cabinet, Path(folder)), ozon_sales.Sales()
        await _add_stocks(cabinet, reports, sales)
        dates = period.requests()
        daily = await reports.read(dates["по дням"], ["sku", "day"], max_pages=1)
        if _is_full(daily[0]):
            products = await _read_big_shop(reports, sales, ozon_sales, period)
        else:
            sales.add_report(daily, sales.daily)
            await _add_earlier_weeks(reports, sales, dates["по неделям"], ["sku", "week"])
            products = ozon_sales.build_products(sales, period)
        sales.check(period)
        analysis = ozon_sales.analyze(sales, period)
        sale = await _find_sale(cabinet, analysis, week) if is_fall(analysis) else ""
        return Orders(analysis, products, sale)


def _is_full(page):
    return len(json.loads(page.read_text(encoding="utf-8"))["result"]["data"]) == PAGE


async def _add_stocks(cabinet, reports, sales):
    try:
        answer = await cabinet.call(
            "ozon_fetch_all",
            operation_id="ozon_stocks_info",
            body={"filter": {"visibility": "ALL"}},
        )
    except CabinetError:
        return
    sales.add_stocks([reports.save(answer)])


async def _add_earlier_weeks(reports, sales, dates, dimension):
    """Без прошлых недель сводка будет, но не скажет, обычная ли эта неделя."""
    try:
        sales.add_report(await reports.read(dates, dimension), sales.weekly)
    except CabinetError:
        return


async def _read_big_shop(reports, sales, ozon_sales, period):
    """Итоги по товарам за две недели, а дни только у тех, кто потерял больше всех."""
    dates = period.requests()["большой магазин"]
    for name in (ozon_sales.PAST, ozon_sales.LAST):
        sales.add_totals(await reports.read(dates[name], ["sku"]), name)
    await _add_earlier_weeks(reports, sales, period.requests()["по неделям"], ["week"])

    pages = []
    for row in ozon_sales.analyze(sales, period)["главные товары"]:
        pages += await reports.read(dates["дни одного товара"], ["sku", "day"], sku=row["sku"])
    sales.add_report(pages, sales.daily)
    products, _ = ozon_sales.build_products_of_big_shop(sales, period)
    return products


async def _find_sale(cabinet, analysis, week):
    """Акция главного товара, которая началась на этой неделе. Пусто, если такой нет."""
    offer = analysis["главные товары"][0]["артикул"]
    try:
        answer = await cabinet.call(
            "ozon_call_method",
            operation_id="ozon_prices_get",
            body={"filter": {"offer_id": [offer], "visibility": "ALL"}, "limit": 100},
        )
    except CabinetError:
        return ""
    actions = [
        action
        for item in answer["items"]
        for action in (item.get("marketing_actions") or {}).get("actions") or []
        if str(week.start) <= action["date_from"][:10] <= str(week.until + timedelta(days=1))
    ]
    return actions[0]["title"] if actions else ""


def _try_ads(keys, home, is_allowed, sku, week, skipped):
    """Реклама Ozon живёт под отдельным ключом. Нет ключа или ответа — так и пишем."""
    if not keys.get("ozon_ads_client_id"):
        skipped.append("рекламу (для неё нужен отдельный ключ)")
        return None
    try:
        return read_cabinet(
            Server.OZON_ADS,
            {
                "OZON_PERF_CLIENT_ID": keys["ozon_ads_client_id"],
                "OZON_PERF_CLIENT_SECRET": keys["ozon_ads_client_secret"],
            },
            home,
            is_allowed,
            lambda cabinet: _read_ads(cabinet, sku, week),
        )
    except CabinetError:
        skipped.append("рекламу")
        return None


async def _read_ads(cabinet, sku, week):
    campaigns = await cabinet.call(
        "ozon_perf_call_method", operation_id="ozonperf_get_api_client_campaign"
    )
    stats = await cabinet.call(
        "ozon_perf_get_raw",
        host=ADS_HOST,
        path=ADS_STATS,
        query={"dateFrom": str(week.past_start), "dateTo": str(week.until)},
    )
    clicks, orders = (_add_up_weeks(stats["rows"], key, week) for key in ("clicks", "orders"))
    paid = [each for each in campaigns["list"] if each["advObjectType"] == PAID_PER_CLICK]
    paid = [each for each in paid if str(each["id"]) in clicks]
    paid.sort(key=lambda each: _lost(clicks[str(each["id"])]), reverse=True)

    own = []
    for campaign in paid[:MAX_CAMPAIGNS]:
        objects = await cabinet.call(
            "ozon_perf_call_method",
            operation_id="ozonperf_get_api_client_campaign_campaignid_objects",
            path_values={"campaignId": str(campaign["id"])},
        )
        # Кликов кампании с несколькими товарами между ними не разделить.
        if [str(each["id"]) for each in objects["list"]] == [str(sku)]:
            own.append(campaign)
    if not own:
        return Ads((0, 0), (0, 0), "", "")
    ids = [str(each["id"]) for each in own]
    return Ads(_sum_weeks(clicks, ids), _sum_weeks(orders, ids), own[0]["title"], own[0]["state"])


def _add_up_weeks(rows, key, week):
    weeks = {}
    for row in rows:
        pair = weeks.setdefault(str(row["id"]), [0, 0])
        pair[row["date"] >= str(week.start)] += int(row[key])
    return weeks


def _sum_weeks(weeks, ids):
    return tuple(sum(weeks[each][number] for each in ids) for number in (0, 1))


def _lost(pair):
    return pair[0] - pair[1]


def find_cause(row, ads, sale):
    """Идёт по порядку навыка: наличие, возврат заказов, цена, реклама."""
    days = row.get("по дням") or {}
    stock = row["остаток сейчас"]
    # Остаток не прочитан — вместо чисел строка об этом.
    is_sold_out = isinstance(stock, dict) and not sum(stock.values())
    empty_days = sum(not units for units in list(row.get("штуки по дням", {}).values())[-DAYS:])
    if is_sold_out and empty_days:
        return sold_out_cause(days, empty_days)
    cause = _cause_with_stock(row, days, ads, sale)
    return with_empty_stock(cause) if is_sold_out else cause


def _cause_with_stock(row, days, ads, sale):
    if "заказы вернулись" in days:
        return _returned_cause(days)

    broken = row.get("причина", {}).get("части", [])
    price_before, price_now = row["по неделям"][UNIT_PRICE][-2:]
    if broken[:1] == [UNIT_PRICE]:
        return _sale_cause(sale, price_before, price_now) or price_drop_cause(
            price_before, price_now
        )
    if price_now and price_now >= price_before * PRICE_RISE:
        return price_rise_cause(price_before, price_now, days)
    return _ads_cause(row, ads) or _unknown_cause(row, days)


def _returned_cause(days):
    start, end = (date.fromisoformat(days[key]) for key in ("перелом", "заказы вернулись"))
    return Cause(
        f"с {date_text(start)} заказывали меньше обычного."
        f" С {date_text(end)} заказы снова обычные.",
        f"узнайте, что было с {date_text(start)}. Товар мог кончиться, карточку могли скрыть."
        " Срочного тут нет.",
    )


def _sale_cause(sale, before, now):
    if not sale:
        return None
    drop = price_drop_cause(before, now)
    return Cause(
        f"{drop.text} На этой неделе у товара началась акция «{sale}».",
        f"решите, оставлять ли товар в акции «{sale}», сначала посмотрите условия выхода.",
    )


def _ads_cause(row, ads):
    """Реклама причина, если с ней пропало больше половины пропавших штук."""
    before, now = row["по неделям"][UNITS][-2:]
    if not ads or _lost(ads.clicks) <= 0 or _lost(ads.orders) <= (before - now) * ADS_SHARE:
        return None
    counts = f"{number_text(ads.orders[1])} за неделю, было {number_text(ads.orders[0])}"
    campaign, reason = f"«{ads.campaign}»", STOPPED_REASONS.get(ads.state)
    if reason:
        return Cause(
            f"рекламная кампания {campaign} {reason}. Заказов с рекламы {counts}.",
            f"откройте кампанию {campaign} и решите, запускать ли её снова.",
        )
    return Cause(
        f"стало меньше заказов с рекламы: {counts}.",
        f"откройте кампанию {campaign}, проверьте бюджет и ставку.",
    )


def _unknown_cause(row, days):
    before, now = row["по неделям"][UNITS][-2:]
    units = plural(round(now), "штуку", "штуки", "штук")
    return Cause(
        f"Причины по кабинету не видно. Заказали {units} за неделю, было {number_text(before)}."
        + since_text(days),
        "откройте карточку как покупатель, проверьте цену, свежие отзывы и срок доставки."
        " Цену пока не меняйте.",
        maybe_outside=True,
        explains_fall=False,
    )
