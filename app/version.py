"""Phiên bản app: build_version.txt (nhúng khi build) hoặc VERSION + "-dev" khi chạy từ mã nguồn."""
import re
import sys
from pathlib import Path

ROOT = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent)


def _detect() -> str:
    built = ROOT / "build_version.txt"
    if built.exists():
        return built.read_text(encoding="utf-8").strip()
    return (ROOT / "VERSION").read_text(encoding="utf-8").strip() + "-dev"


APP_VERSION = _detect()


def parse_version(value) -> tuple[int, int, int]:
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", str(value or ""))
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def is_newer(candidate, current) -> bool:
    return parse_version(candidate) > parse_version(current)
