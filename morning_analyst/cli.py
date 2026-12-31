"""Команды: посмотреть пример, нанять, сводка сейчас, пауза, продолжить, уволить."""

import argparse
import logging
import shutil
import sys
from datetime import time
from getpass import getpass

import httpx

from morning_analyst import sales_drop, schedule, telegram
from morning_analyst.demo import training_brief
from morning_analyst.shift import KEY_OF_SHOP, Outcome, Trigger, work
from morning_analyst.workplace import WINDOW_END, BusyError, Settings, Workplace

EARLIEST_START = time(5, 0)
DEFAULT_START = "09:00"
CHAT_ATTEMPTS = 6
WB_KEYS = {"wb_token": "Токен Wildberries"}
OZON_KEYS = {"ozon_client_id": "Ozon, Client ID", "ozon_api_key": "Ozon, ключ Seller API"}
OZON_ADS_KEYS = {
    "ozon_ads_client_id": "Реклама Ozon, Client ID",
    "ozon_ads_client_secret": "Реклама Ozon, Client Secret",
}
NOT_HIRED = "Утренний аналитик ещё не нанят. Наймите его: morning-analyst hire"
MPDATA_KEY_URL = (
    "https://app.mpdata.dev/keys?new=1&utm_source=github&utm_medium=referral"
    "&utm_campaign=readme&utm_content=ozon-wildberries-ai-employees"
)


def main():
    parser = argparse.ArgumentParser(
        prog="morning-analyst",
        description="Утренний аналитик: пишет в Telegram, где упали заказы и что сделать сегодня.",
    )
    commands = parser.add_subparsers(dest="command", metavar="команда")
    for name, (action, help_text) in COMMANDS.items():
        commands.add_parser(name, help=help_text).set_defaults(action=action)
    commands.add_parser("run").set_defaults(action=run)
    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        return

    workplace = Workplace()
    if args.action not in (demo, hire) and not workplace.is_hired:
        sys.exit(NOT_HIRED)
    try:
        args.action(workplace)
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nОстановлено.")


def demo(_workplace):
    """Показывает на экране пример сводки. Ключи и Telegram не нужны."""
    try:
        message = training_brief()
    except httpx.HTTPError as error:
        sys.exit(
            f"Не удалось скачать пример с GitHub ({type(error).__name__})."
            " Проверьте подключение к интернету и попробуйте ещё раз."
        )
    print("Пример\n")
    print(message)
    print("\nПо вашему магазину такая сводка придёт в Telegram. Нанять: morning-analyst hire")


def hire(workplace):
    """Спрашивает ключи, шлёт пробную сводку и ставит расписание."""
    print("Нанимаем утреннего аналитика. Ключи останутся в файле на этом компьютере.\n")
    workplace.create()
    keys = _ask_shops(workplace.keys())
    settings = _ask_telegram(keys, workplace)
    _ask_extras(keys, settings, workplace)
    workplace.save_keys(keys)
    workplace.save_settings(settings)

    try:
        sales_drop.load(workplace.root)
    except httpx.HTTPError as error:
        sys.exit(
            f"Не удалось скачать расчёт с GitHub ({type(error).__name__})."
            " Проверьте подключение к интернету и запустите hire ещё раз."
        )
    print()
    send_now(workplace)
    try:
        schedule.install(settings.start_time, workplace.root / "run.log")
    except schedule.ScheduleError as error:
        sys.exit(f"Расписание не поставилось: {error}\nСводку можно получить: morning-analyst now")
    print(f"\nГотово. Сводка будет приходить каждый день в {settings.start}.")
    print("Если компьютер в это время спит или выключен, она придёт в течение часа")
    print(f"после включения, но не позже {WINDOW_END:%H:%M}.")


def send_now(workplace):
    """Готовит сводку сейчас и показывает её на экране."""
    print("Читаю кабинет. Wildberries отвечает за минуту, большой магазин Ozon до 15 минут.")
    try:
        outcome, message = work(workplace, Trigger.PERSON)
    except BusyError:
        sys.exit("Сводка уже готовится, подождите её в Telegram.")
    print(f"\n{message}\n")
    if outcome is Outcome.NOT_DELIVERED:
        reason = workplace.last_record()["notes"]
        sys.exit(
            f"{reason}.\nПроверьте токен бота и подключение к интернету, потом: morning-analyst now"
        )
    print("Отправлено в Telegram.")


def run(workplace):
    """Запуск по расписанию."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")
    # httpx пишет в журнал адреса запросов, а в адресе Telegram лежит токен.
    logging.getLogger("httpx").setLevel(logging.ERROR)
    try:
        work(workplace, Trigger.SCHEDULE)
    except BusyError:
        return


def pause(workplace):
    workplace.pause()
    print("Пауза. Сводок не будет, пока не напишете: morning-analyst resume")


def resume(workplace):
    workplace.resume()
    print(f"Работаю дальше. Сводка каждый день в {workplace.settings().start}.")


def fire(workplace):
    """Снимает расписание и удаляет папку с ключами и сводками."""
    print(f"Удалю расписание, ключи и сводки из папки {workplace.root}.")
    if input("Уволить? Напишите «да»: ").strip().lower() != "да":
        print("Ничего не изменилось.")
        return
    schedule.remove()
    shutil.rmtree(workplace.root)
    print("Уволен. Токен и ключи отзовите в кабинетах, бота удалите у @BotFather.")
    print("Удалить саму программу: uv tool uninstall ozon-wildberries-ai-employees")


def _ask_shops(old):
    print("Площадки. Где не продаёте, нажмите Enter.")
    keys = _ask_group(old, WB_KEYS)
    ozon = _ask_group(old, OZON_KEYS)
    keys |= ozon
    if ozon:
        print("Чтобы проверять рекламу Ozon, нужен отдельный ключ. Нет его, нажмите Enter.")
        keys |= _ask_group(old, OZON_ADS_KEYS)
    if not any(keys.get(name) for name in KEY_OF_SHOP.values()):
        sys.exit("Нужен токен Wildberries или ключ Ozon. Где их взять, написано в README.")
    return keys


def _ask_group(old, names):
    """Ключи одного сервиса нужны все вместе: первый пропущен — остальные не спрашивает."""
    answers = {}
    for name, title in names.items():
        value = _ask_secret(title, old.get(name))
        if not value:
            if answers:
                sys.exit(f"Без этого не подключиться: {title}. Запустите hire ещё раз.")
            return {}
        answers[name] = value
    return answers


def _ask_secret(title, old):
    """Ввод не показывается. Enter оставляет прежний ключ, минус его убирает."""
    hint = "Enter оставит прежний, «-» уберёт" if old else "ввод не виден"
    value = getpass(f"  {title} ({hint}): ").strip()
    if value == "-":
        return ""
    return value or old or ""


def _ask_telegram(keys, workplace):
    print("\nTelegram. Создайте бота у @BotFather командой /newbot, он пришлёт токен.")
    old_token = workplace.keys().get("telegram_token")
    keys["telegram_token"] = _ask_secret("Токен бота", old_token)
    if not keys["telegram_token"]:
        sys.exit("Без бота сводку некуда слать. Создайте его и запустите hire ещё раз.")
    old = workplace.settings() if workplace.is_hired else None
    if old and keys["telegram_token"] == old_token:
        return old
    try:
        return Settings(chat_id=_find_chat(keys["telegram_token"]))
    except telegram.TelegramError as error:
        sys.exit(f"Telegram не принял токен: {error}. Проверьте его и запустите hire ещё раз.")


def _find_chat(token):
    print(f"  Откройте https://t.me/{telegram.bot_name(token)} и напишите боту любое слово.")
    for _ in range(CHAT_ATTEMPTS):
        chat = telegram.newest_chat(token)
        if chat and _confirms(f"  Слать сводку сюда: {chat.get('first_name', 'чат')}?"):
            return chat["id"]
    sys.exit("Сообщения боту не видно. Напишите ему и запустите hire ещё раз.")


def _ask_extras(keys, settings, workplace):
    print("\nЦены конкурентов, по желанию. Данные даёт MPData.")
    print("Есть бесплатный тариф, без карты.")
    print("Расход: 1–3 кредита за одну проверку цен, за 30 проверок это от 30 до 90.")
    print("Цены смотрим, когда падение заказов может быть связано с конкурентами.")
    old = workplace.keys().get("mpdata_key")
    if not old:
        print("Согласны на такой расход, вставьте ключ:", MPDATA_KEY_URL)
        print("Не нужны, нажмите Enter.")
    keys["mpdata_key"] = _ask_secret("Ключ MPData", old)

    claude = shutil.which("claude")
    question = "\nЕсть Claude Code. Пусть поясняет сводку? Ему уйдут её числа и названия товаров."
    settings.claude = claude if claude and _confirms(question) else ""
    settings.start = _ask_start(settings.start)


def _ask_start(current):
    while True:
        answer = input(f"\nВо сколько присылать? Enter — {current}: ").strip() or current
        try:
            start = time.fromisoformat(answer.zfill(5))
        except ValueError:
            start = None
        if start and EARLIEST_START <= start and start.hour < WINDOW_END.hour:
            return f"{start:%H:%M}"
        print(f"Напишите время с {EARLIEST_START:%H:%M} до 20:59, например {DEFAULT_START}.")


def _confirms(question):
    return input(f"{question} Enter — да, «н» — нет: ").strip().lower() not in ("н", "нет", "n")


COMMANDS = {
    "demo": (demo, "показать пример сводки, без ключей"),
    "hire": (hire, "нанять или сменить ключи и время"),
    "now": (send_now, "прислать сводку сейчас"),
    "pause": (pause, "поставить на паузу"),
    "resume": (resume, "снять с паузы"),
    "fire": (fire, "уволить: убрать расписание, ключи и сводки"),
}
