"""Расчёт падения из нашего wb-ozon-seller-analyst. Здесь его только скачивают и подключают."""

import importlib
import io
import os
import shutil
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import httpx

REPOSITORY = "mpdata-dev/wb-ozon-seller-analyst"
# Меняет только scripts/pin_calculation.py: он проверяет, что с новым коммитом всё работает.
COMMIT_FILE = Path(__file__).with_name("CALCULATION_COMMIT")
COMMIT = COMMIT_FILE.read_text(encoding="utf-8").strip()
DOWNLOAD_TIMEOUT = 60


@dataclass(frozen=True)
class SalesDrop:
    """Модули расчёта, список разрешённых вызовов кабинета и папка, откуда они взяты."""

    source: Path
    decompose: ModuleType
    days: ModuleType
    ozon_sales: ModuleType
    allow_reads: ModuleType


def load(root):
    """Подключает расчёт, при первом запуске скачивает его в папку сотрудника.

    Raises:
        httpx.HTTPError: GitHub недоступен.
    """
    source = root / f"sales-drop-{COMMIT}"
    if not source.exists():
        _download(source)
    for folder in (source / "skills" / "seller-analyst" / "scripts", source / "hooks"):
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
    names = ("decompose", "days", "ozon_sales", "allow_reads")
    return SalesDrop(source, *map(importlib.import_module, names))


def _download(source):
    github = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    answer = httpx.get(
        f"{github}/{REPOSITORY}/archive/{COMMIT}.tar.gz",
        follow_redirects=True,
        timeout=DOWNLOAD_TIMEOUT,
    )
    answer.raise_for_status()
    with tempfile.TemporaryDirectory(dir=source.parent) as draft:
        with tarfile.open(fileobj=io.BytesIO(answer.content)) as archive:
            archive.extractall(draft, filter="data")
        (unpacked,) = Path(draft).iterdir()
        shutil.move(unpacked, source)
