"""Цены конкурентов в поиске из MPData, нашего сервиса. Только если в кабинете причины не видно."""

import os

import httpx

from morning_analyst.digest import Shop, number_text, rubles, short_title

DEFAULT_URL = "https://api.mpdata.dev"
FIRST_PRODUCTS = 10
TIMEOUT = 90
MARKETPLACES = {Shop.WILDBERRIES: "wb", Shop.OZON: "ozon"}
# На Ozon поиск показывает только цену с картой, поэтому и свою берём такую же.
PRICES = {Shop.WILDBERRIES: "price", Shop.OZON: "special_price"}
PRICE_NOTE = {Shop.WILDBERRIES: "", Shop.OZON: " с картой"}


def compare(shop, title, product_id, key):
    """Говорит, сколько товаров из первых в поиске дешевле вашего. None, если сравнить не с чем.

    Raises:
        httpx.HTTPError: MPData не ответил или отказал.
    """
    query = short_title(title).rstrip("…")
    found = _get(shop, "products", key, query=query, limit=FIRST_PRODUCTS)["products"]
    own = next((each for each in found if each["id"] == product_id), None)
    if own is None:
        answer = _get(shop, "prices", key, product_ids=product_id)
        own = next(iter(answer["products"]), None)
    price = PRICES[shop]
    if own is None or not own.get(price):
        return None
    rivals = [each for each in found if _is_rival(each, own) and each.get(price)]
    if not rivals:
        return None
    return _describe(shop, query, own[price], [each[price] for each in rivals])


def _get(shop, path, key, **params):
    base = os.environ.get("MPDATA_BASE_URL", DEFAULT_URL)
    answer = httpx.get(
        f"{base}/v1/{MARKETPLACES[shop]}/{path}",
        params=params,
        headers={"Authorization": f"Bearer {key}"},
        timeout=TIMEOUT,
    )
    answer.raise_for_status()
    return answer.json()


def _is_rival(product, own):
    """Другой товар другого продавца, и сама площадка считает его подходящим."""
    if product["id"] == own["id"] or product.get("matches_query") is False:
        return False
    seller = (product.get("seller") or {}).get("id")
    return seller is None or seller != (own.get("seller") or {}).get("id")


def _describe(shop, query, own_price, prices):
    cheaper = [price for price in prices if price < own_price]
    place = f"В поиске «{query}»"
    if not cheaper:
        return f"{place} среди первых {len(prices)} чужих товаров дешевле вашего нет."
    return (
        f"{place} дешевле вашего {len(cheaper)} из первых {len(prices)} чужих товаров:"
        f" от {rubles(min(cheaper))}{PRICE_NOTE[shop]}, ваш {number_text(own_price)}\u00a0₽."
        " С какого дня так, неизвестно."
    )
