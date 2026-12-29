"""Команда demo: сводка учебного магазина до найма."""

import httpx
import pytest
from conftest import at

from morning_analyst import cli, sales_drop
from morning_analyst.digest import plain_text
from morning_analyst.shift import Trigger, work


def run_demo(monkeypatch, home):
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setattr("sys.argv", ["morning-analyst", "demo"])
    cli.main()


def test_demo_shows_what_hired_analyst_sends(shop, monkeypatch, tmp_path, capsys):
    shop.connect(wildberries="stockout")
    work(shop.workplace, Trigger.SCHEDULE, at(9))
    (sent,) = shop.messages

    home = tmp_path / "home"
    home.mkdir()
    run_demo(monkeypatch, home)

    shown = capsys.readouterr().out
    assert plain_text(sent) in shown
    assert shown.startswith("Пример\n")
    assert len(shop.messages) == 1
    assert list(home.iterdir()) == []


def test_demo_without_internet_says_what_to_do(monkeypatch, tmp_path):
    def refuse(_root):
        raise httpx.ConnectError("нет связи")

    monkeypatch.setattr(sales_drop, "load", refuse)
    with pytest.raises(SystemExit, match="Проверьте подключение к интернету"):
        run_demo(monkeypatch, tmp_path)
