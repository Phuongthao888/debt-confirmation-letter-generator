# PyInstaller: python -m PyInstaller --noconfirm --clean packaging/app.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "web"), "web"), (str(ROOT / "VERSION"), "."), (str(ROOT / "build_version.txt"), ".")]
templates = list(ROOT.glob("*.docx"))
if len(templates) != 6:
    raise SystemExit(f"Cần đúng 6 file Word mẫu ở thư mục gốc, đang có {len(templates)}")
datas += [(str(p), ".") for p in templates]
extra, binaries, hidden = collect_all("webview")
a = Analysis([str(ROOT / "desktop.py")], pathex=[str(ROOT)], datas=datas + extra, binaries=binaries,
             hiddenimports=hidden, excludes=["tkinter", "pytest", "PyQt5", "PyQt6", "PySide6"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="DebtLetter", console=False, upx=False,
          icon=str(ROOT / "assets" / "app.ico"))
COLLECT(exe, a.binaries, a.datas, name="DebtLetter", upx=False)
