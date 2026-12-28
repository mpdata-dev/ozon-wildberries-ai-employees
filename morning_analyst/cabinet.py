"""Чтение кабинета продавца через marketplaces-mcp-ru.

Каждый вызов сверяется со списком разрешённых из wb-ozon-seller-analyst: в нём только чтение.
"""

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from enum import StrEnum

from mcp import ClientSession, McpError, StdioServerParameters
from mcp.client.stdio import stdio_client

CALL_TIMEOUT = timedelta(minutes=6)


class Server(StrEnum):
    WILDBERRIES = "wb_mcp.server"
    OZON = "ozon_mcp.server"
    OZON_ADS = "ozon_perf_mcp.server"


class Failure(StrEnum):
    """Почему кабинет не ответил. Первые три названия — как у marketplaces-mcp-ru."""

    BAD_KEY = "auth"
    NO_RIGHTS = "forbidden"
    TOO_MANY_REQUESTS = "rate_limit"
    NO_ANSWER = "no_answer"


FAILURE_BY_CODE = {
    401: Failure.BAD_KEY,
    403: Failure.NO_RIGHTS,
    429: Failure.TOO_MANY_REQUESTS,
}


class CabinetError(Exception):
    """Кабинет не отдал данные."""

    def __init__(self, failure, message=""):
        super().__init__(message)
        self.failure = failure


class Cabinet:
    """Подключённый кабинет. Умеет только то, что разрешает список."""

    def __init__(self, session, is_allowed):
        self._session = session
        self._is_allowed = is_allowed

    async def call(self, tool, **arguments):
        """Вызывает инструмент и возвращает ответ площадки.

        Raises:
            CabinetError: площадка отказала или не ответила.
        """
        if not self._is_allowed(tool, arguments):
            raise PermissionError(f"Вызова нет в списке чтения: {tool}")
        try:
            result = await self._session.call_tool(tool, arguments)
        except McpError as error:
            raise CabinetError(Failure.NO_ANSWER, str(error)) from error
        answer = json.loads(result.content[0].text)
        if not answer.get("ok"):
            raise CabinetError(_classify(answer), answer.get("message", ""))
        return answer["data"] if "data" in answer else answer


def read_cabinet(server, keys, home, is_allowed, reading):
    """Подключается к кабинету, выполняет reading(cabinet) и возвращает его результат."""
    return asyncio.run(_read(server, keys, home, is_allowed, reading))


async def _read(server, keys, home, is_allowed, reading):
    failure = None
    async with _connect(server, keys, home) as session:
        # Из-под mcp исключение вышло бы завёрнутым в ExceptionGroup.
        try:
            return await reading(Cabinet(session, is_allowed))
        except (Exception, SystemExit) as error:
            failure = error
    raise failure


@asynccontextmanager
async def _connect(server, keys, home):
    environment = os.environ | keys | {"MARKETPLACE_MCP_HOME": str(home)}
    command = StdioServerParameters(
        command=sys.executable, args=["-m", server.value], env=environment
    )
    with open(os.devnull, "w") as quiet:
        async with (
            stdio_client(command, errlog=quiet) as (reader, writer),
            ClientSession(reader, writer, read_timeout_seconds=CALL_TIMEOUT) as session,
        ):
            await session.initialize()
            yield session


def _classify(answer):
    by_code = FAILURE_BY_CODE.get(answer.get("code"))
    known = answer.get("error_type") in list(Failure)
    return by_code or (Failure(answer["error_type"]) if known else Failure.NO_ANSWER)
