"""Оконная точка входа для исходников и для переносимой сборки."""
import ctypes
import os
import site
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHECK = "--check" in sys.argv


def run() -> int:
    os.chdir(ROOT)
    if Path(sys.executable).resolve().parent == ROOT / "runtime":
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    else:
        # Локальный ярлык использует базовый pythonw.exe и библиотеки проекта.
        venv = ROOT / ".venv"
        if (venv / "pyvenv.cfg").exists():
            cfg = dict(line.split(" = ", 1) for line in (venv / "pyvenv.cfg").read_text(
                encoding="utf-8").splitlines() if " = " in line)
            version = cfg.get("version_info", cfg.get("version"))
            if version and version.split(".")[:2] != list(map(str, sys.version_info[:2])):
                raise RuntimeError("Версия Python отличается от .venv. Используй Jarvis.exe из архива.")
            site.addsitedir(str(venv / "Lib/site-packages"))
        sys.path.insert(0, str(ROOT))
    from jarvis.paths import DATA_DIR
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if CHECK:
        from jarvis.diagnostics import check
        check()
        return 0
    from jarvis.__main__ import main
    return main()


try:
    sys.exit(run())
except Exception as exc:
    msg = f"Не удалось запустить Jarvis.\n{exc}"
    try:
        from jarvis.paths import DATA_DIR
        report = DATA_DIR / ("check.txt" if CHECK else "startup-error.txt")
        report.write_text(traceback.format_exc(), encoding="utf-8")
        msg += f"\n\nПодробности в {report}"
    except Exception:
        pass
    if not CHECK:
        ctypes.windll.user32.MessageBoxW(None, msg, "Jarvis", 0x10)
    sys.exit(1)
