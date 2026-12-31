"""Cấu hình app.

- Máy người dùng: IT gửi file .zip (chứa .env + khoá Google Service Account); app nhập 1 lần rồi lưu vào config.dat trong
  %APPDATA%\\DebtLetter, mã hoá bằng Windows DPAPI (chỉ tài khoản Windows đó mở được).
- Chạy từ mã nguồn: chưa có config.dat thì đọc .env ở thư mục gốc dự án.
"""
from __future__ import annotations

import ctypes
import io
import json
import os
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_ID = "DebtLetter"
COMPANIES = ("GHA", "VHA", "IMV")  # thứ tự ưu tiên phân loại: khách có ở nhiều công ty thuộc công ty đứng trước
REQUIRED = ("SAP_SL_URL", "SAP_USER", "SAP_PASSWORD", "GOOGLE_SHEET_ID", "GOOGLE_SYSTEM_SHEET_ID")
MAX_FILE = 1024 * 1024


class ConfigError(ValueError):
    pass


def data_dir() -> Path:
    custom = os.environ.get("DEBTLETTER_DATA_DIR")
    if custom:
        path = Path(custom)
    elif getattr(sys, "frozen", False):
        path = Path(os.environ.get("APPDATA") or Path.home()) / APP_ID
    else:
        path = ROOT / ".data"
    path.mkdir(parents=True, exist_ok=True)
    return path


# ---------------------------------------------------------------- mã hoá theo tài khoản Windows (DPAPI)
class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _dpapi(name: str, raw: bytes) -> bytes:
    if sys.platform != "win32":
        return raw  # chỉ khi chạy test ngoài Windows
    buf = ctypes.create_string_buffer(raw, len(raw))
    src, dst = _Blob(len(raw), ctypes.cast(buf, ctypes.c_void_p)), _Blob()
    if not getattr(ctypes.windll.crypt32, name)(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise ConfigError("Không mở được cấu hình đã lưu trên máy này - hãy nhập lại file cấu hình do IT gửi")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dst.data))


def save_secret(name: str, value) -> None:
    path = data_dir() / name
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(_dpapi("CryptProtectData", json.dumps(value, ensure_ascii=False).encode("utf-8")))
    os.replace(tmp, path)


def load_secret(name: str):
    path = data_dir() / name
    return json.loads(_dpapi("CryptUnprotectData", path.read_bytes())) if path.exists() else None


def session_key() -> str:
    key = load_secret("session.dat")
    if not key:
        key = secrets.token_hex(32)
        save_secret("session.dat", key)
    return key


# ---------------------------------------------------------------- đọc .env / .zip
def parse_env(text: str) -> dict[str, str]:
    out = {}
    for line in text.lstrip("\ufeff").splitlines():
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if m:
            value = m[2]
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            out[m[1]] = value
    return out


def sheet_id(value: str) -> str:
    """Nhận cả link Google Sheet đầy đủ lẫn ID."""
    m = re.search(r"/spreadsheets/d/([\w-]+)", value or "")
    return m[1] if m else (value or "").strip()


def validate(env: dict, account: dict | None) -> None:
    missing = [k for k in REQUIRED if not env.get(k)]
    if missing:
        raise ConfigError("Cấu hình thiếu: " + ", ".join(missing))
    if not account or account.get("type") != "service_account" or not account.get("private_key"):
        raise ConfigError("Cấu hình thiếu file khoá Google Service Account (.json)")
    if sheet_id(env["GOOGLE_SHEET_ID"]) == sheet_id(env["GOOGLE_SYSTEM_SHEET_ID"]):
        raise ConfigError("GOOGLE_SYSTEM_SHEET_ID phải là file riêng của IT, khác file danh sách khách hàng")


def import_zip(raw: bytes, password: str = "") -> None:
    import pyzipper

    env, account = None, None
    try:
        with pyzipper.AESZipFile(io.BytesIO(raw)) as z:
            if password:
                z.setpassword(password.encode("utf-8"))
            for info in z.infolist():
                name = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                if info.is_dir() or info.file_size > MAX_FILE:
                    continue
                if name == ".env" or name.endswith(".env"):
                    env = parse_env(z.read(info).decode("utf-8"))
                elif name.endswith(".json"):
                    data = json.loads(z.read(info).decode("utf-8"))
                    if isinstance(data, dict) and data.get("type") == "service_account":
                        account = data
    except (pyzipper.BadZipFile, ValueError) as exc:
        raise ConfigError("File cấu hình không hợp lệ hoặc bị hỏng") from exc
    except RuntimeError as exc:  # thiếu / sai mật khẩu
        raise ConfigError("Sai mật khẩu giải nén" if password else "File cấu hình có mật khẩu - hãy nhập mật khẩu") from exc
    if env is None:
        raise ConfigError("Trong file .zip không có file .env")
    validate(env, account)
    save_secret("config.dat", {"env": env, "account": account})
    settings.reload()


class Settings:
    def __init__(self):
        self.env: dict[str, str] = {}
        self.account: dict | None = None
        self.error = ""

    def reload(self) -> None:
        self.env, self.account, self.error = {}, None, ""
        try:
            saved = load_secret("config.dat")
            if saved:
                self.env, self.account = saved["env"], saved["account"]
            elif not getattr(sys, "frozen", False) and (ROOT / ".env").exists():
                self.env = parse_env((ROOT / ".env").read_text(encoding="utf-8"))
                key = ROOT / (self.env.get("GOOGLE_CREDENTIALS_FILE") or "service_account.json")
                self.account = json.loads(key.read_text(encoding="utf-8")) if key.exists() else None
            else:
                self.error = "Máy này chưa có cấu hình"
                return
            validate(self.env, self.account)
        except (ConfigError, KeyError, TypeError, ValueError) as exc:
            self.error = str(exc) if isinstance(exc, ConfigError) else "Cấu hình đã lưu bị hỏng - hãy nhập lại file cấu hình"

    @property
    def ready(self) -> bool:
        return not self.error and bool(self.env)

    def get(self, key: str, default: str = "") -> str:
        return self.env.get(key) or default

    def sap_login(self, company: str) -> tuple[str, str, str]:
        """(CompanyDB, user, password). User / mật khẩu dùng chung, hoặc riêng từng công ty bằng hậu tố _GHA, _VHA, _IMV."""
        return (self.get(f"SAP_DB_{company}", company), self.get(f"SAP_USER_{company}", self.get("SAP_USER")),
                self.get(f"SAP_PASSWORD_{company}", self.get("SAP_PASSWORD")))


settings = Settings()
