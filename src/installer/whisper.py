"""Собирает whisper.zip для кнопки «Скачать» в настройках: библиотеки Whisper и модель small.

Запуск: python whisper.py куда.zip. Потом впиши SHA и размер в update.py и выложи архив в новый релиз whisper-N.
"""
import hashlib
import re
import sys
import zipfile
from pathlib import Path

here = Path(__file__).resolve().parent
app = here.parent / "Jarvis" / "app"
# То, что уже есть в установщике, второй раз не кладём.
keep = re.search(r"\$keep = '(.+)'", (here / "build.ps1").read_text(encoding="utf-8-sig")).group(1)
installed = re.compile(rf"^({keep}|nvidia.*|__pycache__)([-_.]|$)")
packages = app / "runtime/Lib/site-packages"
out = Path(sys.argv[1])
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as z:
    for item in sorted(packages.iterdir()):
        if installed.match(item.name):
            continue
        for f in [item] if item.is_file() else item.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts:
                z.write(f, Path("packages") / f.relative_to(packages))
    for f in (app / "models/small").iterdir():
        z.write(f, Path("small") / f.name)
with open(out, "rb") as f:
    print(hashlib.file_digest(f, "sha256").hexdigest(), round(out.stat().st_size / 1e6), "МБ")
