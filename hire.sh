#!/usr/bin/env bash
# Нанять утреннего аналитика на macOS и Linux:
#   curl -fsSL https://raw.githubusercontent.com/mpdata-dev/ozon-wildberries-ai-employees/main/hire.sh | bash
# Посмотреть сводку учебного магазина, без ключей:
#   curl -fsSL https://raw.githubusercontent.com/mpdata-dev/ozon-wildberries-ai-employees/main/hire.sh | bash -s demo
#
# Что делает:
#   1. Ставит uv, если его нет: https://docs.astral.sh/uv/
#   2. Ставит программу morning-analyst.
#   3. Запускает наём: спрашивает ключи, шлёт пробную сводку, ставит расписание.
#      С demo вместо этого печатает учебную сводку и ничего не настраивает.
set -euo pipefail

GITHUB="${GITHUB_SERVER_URL:-https://github.com}"
export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
  echo "Ставлю uv…"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi

echo "Ставлю утреннего аналитика…"
uv tool install --quiet --force --refresh --python 3.12 \
  "ozon-wildberries-ai-employees @ $GITHUB/mpdata-dev/ozon-wildberries-ai-employees/archive/refs/heads/main.tar.gz"
uv tool update-shell --quiet || true

ANALYST="$(uv tool dir --bin)/morning-analyst"
if [ "${1:-hire}" = demo ]; then
  "$ANALYST" demo
else
  # Скрипт пришёл через stdin, а ответы нужны с клавиатуры.
  "$ANALYST" hire </dev/tty
fi
