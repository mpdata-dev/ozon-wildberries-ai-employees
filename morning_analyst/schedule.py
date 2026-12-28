"""Расписание в планировщике системы: launchd, cron или Планировщик заданий Windows.

Запуск раз в час от выбранного времени до вечера. Лишние запуски безвредны: сотрудник видит, что
сводка уже ушла. Зато сводка придёт, даже если в нужный час компьютер спал или был выключен.
"""

import os
import plistlib
import subprocess
import sys
from pathlib import Path

from morning_analyst.workplace import WINDOW_END

NAME = "morning-analyst"
LABEL = f"dev.mpdata.{NAME}"
COMMAND = [sys.executable, "-m", "morning_analyst", "run"]


class ScheduleError(Exception):
    """Планировщик системы не принял задание."""


def install(start, log):
    """Ставит ежедневный запуск на место прежнего."""
    if sys.platform == "darwin":
        _install_launchd(start, log)
    elif os.name == "nt":
        _run(["powershell", "-NoProfile", "-Command", windows_script(start)])
    else:
        _write_crontab([*_other_cron_lines(), cron_line(start, log)])


def remove():
    """Снимает запуск. Его нет — ничего не делает."""
    if sys.platform == "darwin":
        _stop_launchd()
        _plist_path().unlink(missing_ok=True)
    elif os.name == "nt":
        script = f"Unregister-ScheduledTask -TaskName {NAME} -Confirm:$false -ErrorAction Ignore"
        _run(["powershell", "-NoProfile", "-Command", script])
    else:
        _write_crontab(_other_cron_lines())


def hours(start):
    return range(start.hour, WINDOW_END.hour)


def launchd_job(start, log):
    return {
        "Label": LABEL,
        "ProgramArguments": COMMAND,
        "StartCalendarInterval": [{"Hour": hour, "Minute": start.minute} for hour in hours(start)],
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
    }


def cron_line(start, log):
    first, last = hours(start)[0], hours(start)[-1]
    command = " ".join(f'"{part}"' for part in COMMAND)
    return f'{start.minute} {first}-{last} * * * {command} >> "{log}" 2>&1 # {LABEL}'


def windows_script(start):
    """Команда PowerShell. У schtasks нет запуска после сна и от батареи."""
    program = Path(COMMAND[0]).with_name("pythonw.exe")
    duration = len(hours(start)) - 1
    at = f"{start:%H:%M}"
    return "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            f"$trigger = New-ScheduledTaskTrigger -Daily -At {at}",
            f"$hourly = New-ScheduledTaskTrigger -Once -At {at}"
            " -RepetitionInterval (New-TimeSpan -Hours 1)"
            f" -RepetitionDuration (New-TimeSpan -Hours {duration})",
            "$trigger.Repetition = $hourly.Repetition",
            f"$action = New-ScheduledTaskAction -Execute '{program}'"
            f" -Argument '{' '.join(COMMAND[1:])}'",
            "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable"
            " -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
            f"Register-ScheduledTask -Force -TaskName {NAME} -Trigger $trigger"
            " -Action $action -Settings $settings",
        ]
    )


def _plist_path():
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def _install_launchd(start, log):
    _stop_launchd()
    path = _plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(launchd_job(start, log)))
    _run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)])


def _stop_launchd():
    # Не был запущен — launchctl вернёт ошибку, это не сбой.
    target = f"gui/{os.getuid()}/{LABEL}"
    subprocess.run(["launchctl", "bootout", target], capture_output=True, check=False)


def _other_cron_lines():
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
    return [line for line in current.stdout.splitlines() if LABEL not in line]


def _write_crontab(lines):
    _run(["crontab", "-"], "".join(f"{line}\n" for line in lines))


def _run(command, text=None):
    try:
        subprocess.run(command, input=text, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as error:
        reason = getattr(error, "stderr", None) or error
        raise ScheduleError(str(reason).strip()) from error
