"""Отправка в Telegram. Взято из нашего ozon-wb-price-watch, pricewatch/notify.py."""

import os

import httpx

DEFAULT_URL = "https://api.telegram.org"
TIMEOUT = 15
LONG_POLL_SECONDS = 25


class TelegramError(Exception):
    """Telegram не принял запрос. В тексте только причина, без адреса с токеном."""


def send(token, chat_id, text):
    """Отправляет сообщение с разметкой HTML, без предпросмотра ссылок.

    Raises:
        TelegramError: сообщение не принято.
    """
    preview = {"is_disabled": True}
    _call(
        token,
        "sendMessage",
        chat_id=chat_id,
        text=text,
        parse_mode="HTML",
        link_preview_options=preview,
    )


def bot_name(token):
    return _call(token, "getMe")["username"]


def newest_chat(token):
    """Ждёт сообщение боту и возвращает личный чат, из которого писали последним, или None."""
    updates = _call(token, "getUpdates", timeout=LONG_POLL_SECONDS, allowed_updates=["message"])
    chats = [update["message"]["chat"] for update in updates if "message" in update]
    private = [chat for chat in chats if chat["type"] == "private"]
    return private[-1] if private else None


def _call(token, method, **fields):
    base = os.environ.get("TELEGRAM_API_URL", DEFAULT_URL)
    timeout = TIMEOUT + fields.get("timeout", 0)
    try:
        answer = httpx.post(f"{base}/bot{token}/{method}", json=fields, timeout=timeout)
    except (httpx.RequestError, httpx.InvalidURL) as error:
        # Текст самого исключения не показываем: в нём бывает адрес с токеном.
        raise TelegramError(f"нет связи ({type(error).__name__})") from None
    if not answer.is_success:
        raise TelegramError(f"ответ {answer.status_code}")
    return answer.json()["result"]
