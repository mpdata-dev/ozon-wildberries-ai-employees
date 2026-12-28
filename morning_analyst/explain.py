"""Пояснение от Claude Code. Сводка уходит и без него: числа и вывод ставит программа."""

import json
import logging
import re
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

ROLE = Path(__file__).with_name("ROLE.md")
MODEL = "sonnet"
TIMEOUT_SECONDS = 120
MAX_LENGTH = 400
NOTHING_TO_ADD = "нет"
# Без инструментов, чужих настроек и подключений: Claude видит только текст запроса.
ISOLATED = [
    "--tools",
    "",
    "--strict-mcp-config",
    "--setting-sources",
    "",
    "--disable-slash-commands",
    "--no-session-persistence",
]


def explain(claude, message, facts):
    """Возвращает пояснение или пустую строку, если его нет или в нём выдуманные числа."""
    request = json.dumps({"сводка": message, "данные": facts}, ensure_ascii=False, default=str)
    command = [claude, "-p", "--model", MODEL, "--system-prompt", ROLE.read_text(encoding="utf-8")]
    try:
        done = subprocess.run(
            [*command, *ISOLATED],
            input=request,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT_SECONDS,
            cwd=tempfile.gettempdir(),
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("Claude Code не ответил: %s", getattr(error, "stdout", None) or error)
        return ""
    text = " ".join(done.stdout.split())
    is_useful = text.lower().rstrip(".") != NOTHING_TO_ADD and len(text) <= MAX_LENGTH
    return text if is_useful and _numbers(text) <= _numbers(request) else ""


def _numbers(text):
    """Числа без пробелов между разрядами, дробная часть через точку."""
    joined = re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3}(?!\d))", "", text)
    return {
        number.replace(",", ".").removesuffix(".0")
        for number in re.findall(r"\d+(?:[.,]\d+)?", joined)
    }
