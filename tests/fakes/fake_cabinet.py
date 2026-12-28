"""Учебные кабинеты вместо marketplaces-mcp-ru: папка tests/fakes стоит в PYTHONPATH первой.

Данные и ответы даёт tests/fake_servers.py из wb-ozon-seller-analyst. Случай задают переменные
FAKE_WILDBERRIES и FAKE_OZON: имя случая оттуда или код отказа, например 401.
"""

import os
import sys
from pathlib import Path

ERROR_TYPES = {"401": "auth", "403": "forbidden", "429": "rate_limit", "503": "server_error"}
EMPTY_SHOP = "zero"
EMPTIED = ("orderCount", "orderSum", "openCount", "cartCount")


def serve(server):
    sys.path.insert(0, os.environ["FAKE_SERVERS"])
    import fake_servers

    case = os.environ["FAKE_WILDBERRIES" if server == "wildberries" else "FAKE_OZON"]
    make_backend = fake_servers.BACKENDS[server]
    if case in ERROR_TYPES:
        fake_servers.BACKENDS[server] = lambda _args, code=case: Refusing(code)
    elif case == EMPTY_SHOP:
        fake_servers.BACKENDS[server] = lambda args: EmptyWeek(make_backend(args))
    known = fake_servers.CASES + fake_servers.OZON_CASES
    case = case if case in known else fake_servers.STABLE
    sys.argv = [server, server, "--case", case, "--log", str(Path(os.environ["FAKE_LOG"]))]
    fake_servers.main()


class Refusing:
    """Кабинет, который отвечает только отказом."""

    def __init__(self, code):
        self._answer = {
            "ok": False,
            "error_type": ERROR_TYPES[code],
            "code": int(code),
            "message": "отказ",
        }

    def call(self, _name, _arguments):
        return self._answer


class EmptyWeek:
    """Кабинет, в котором последняя неделя пришла нулями: отчёт не догрузился."""

    def __init__(self, backend):
        self._backend = backend

    def call(self, name, arguments):
        answer = self._backend.call(name, arguments)
        if arguments.get("operation_id") == "wb_analytics_funnel":
            for item in answer["data"]["data"]["products"]:
                item["statistic"]["selected"].update(dict.fromkeys(EMPTIED, 0))
        return answer
