"""Переводит сотрудника на другой коммит расчёта wb-ozon-seller-analyst и проверяет его.

    uv run scripts/pin_calculation.py            последний коммит main на GitHub
    uv run scripts/pin_calculation.py <коммит>   названный коммит, все 40 знаков

Расчёт скачивается с GitHub заново, потом идут все тесты. Не прошли — остаётся прежний коммит.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

from morning_analyst.sales_drop import COMMIT, COMMIT_FILE, REPOSITORY

ROOT = Path(__file__).resolve().parent.parent


def main():
    commit = sys.argv[1] if len(sys.argv) > 1 else latest_commit()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        sys.exit(f"Нужен полный номер коммита, 40 знаков: {commit}")

    # Копия из прошлых тестов скрыла бы, что на GitHub такого коммита нет.
    shutil.rmtree(ROOT / ".test-cache" / f"sales-drop-{commit}", ignore_errors=True)
    COMMIT_FILE.write_text(f"{commit}\n", encoding="utf-8")
    try:
        tests = subprocess.run([sys.executable, "-m", "pytest", "-x"], cwd=ROOT, check=False)
        passed = tests.returncode == 0
    except BaseException:
        COMMIT_FILE.write_text(f"{COMMIT}\n", encoding="utf-8")
        raise
    if not passed:
        COMMIT_FILE.write_text(f"{COMMIT}\n", encoding="utf-8")
        sys.exit(f"Расчёт из {commit} не подошёл, остался прежний: {COMMIT}")
    print(f"Готово: {COMMIT} → {commit}. Закоммитьте {COMMIT_FILE.relative_to(ROOT)}.")


def latest_commit():
    address = f"https://github.com/{REPOSITORY}"
    answer = subprocess.run(
        ["git", "ls-remote", address, "refs/heads/main"], capture_output=True, text=True, check=True
    )
    if not answer.stdout:
        sys.exit(f"В {address} нет ветки main.")
    return answer.stdout.split()[0]


if __name__ == "__main__":
    main()
