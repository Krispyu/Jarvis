"""Ярлыки запуска: Jarvis.lnk в папке программы и (по желанию) в «Автозагрузке»."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from .paths import LAUNCHER, PORTABLE, PROJECT_DIR

log = logging.getLogger(__name__)
ICON_PATH = PROJECT_DIR / "jarvis.ico"
PNG_PATH = PROJECT_DIR / "jarvis.png"   # для уведомлений Windows


def startup_shortcut_path() -> Path:
    appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Jarvis.lnk"


def launch_command() -> tuple[Path, list[str]]:
    """Настоящий (оконный) pythonw.exe базового Python + стартовый файл Jarvis.pyw.

    pythonw.exe из .venv не годится: uv делает его консольным лаунчером, и появляется терминал.
    """
    if PORTABLE:
        return LAUNCHER, []
    return Path(sys.base_prefix) / "pythonw.exe", [str(PROJECT_DIR / "Jarvis.pyw")]


def create_shortcut(lnk: Path) -> None:
    exe, args = launch_command()
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
        "$s.TargetPath=$env:J_TARGET;$s.Arguments=$env:J_ARGS;"
        "$s.WorkingDirectory=$env:J_DIR;$s.Description='Jarvis — голосовой ввод';"
        "if (Test-Path -LiteralPath $env:J_ICON) { $s.IconLocation=$env:J_ICON + ',0' };$s.Save()"
    )
    env = dict(os.environ, J_LNK=str(lnk), J_TARGET=str(exe),
               J_ARGS=" ".join(f'"{a}"' for a in args), J_DIR=str(PROJECT_DIR), J_ICON=str(ICON_PATH))
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        env=env, check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )


def set_autostart(enabled: bool) -> None:
    lnk = startup_shortcut_path()
    if not enabled:
        lnk.unlink(missing_ok=True)
        return
    create_shortcut(lnk)
    log.info("автозапуск включён: %s", lnk)
