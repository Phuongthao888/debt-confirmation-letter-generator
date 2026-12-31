"""IT đóng gói cấu hình cho máy người dùng: .env + khoá Google -> 1 file .zip.

    python tools/pack_config.py            file cho người dùng (bỏ ADMIN_* và token phát hành)
    python tools/pack_config.py --admin    file cho máy IT cài đầu tiên (giữ ADMIN_* để tạo tài khoản quản trị)
"""
import getpass
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pyzipper  # noqa: E402

from app.config import ConfigError, parse_env, validate  # noqa: E402

ADMIN_ONLY = ("ADMIN_USERNAME", "ADMIN_PASSWORD", "GITHUB_RELEASE_TOKEN")


def pack(root: Path, admin: bool, password: str) -> Path:
    if not (root / ".env").exists():
        raise ConfigError("Chưa có file .env (chép từ .env.example)")
    env = parse_env((root / ".env").read_text(encoding="utf-8"))
    key = root / (env.get("GOOGLE_CREDENTIALS_FILE") or "service_account.json")
    account = json.loads(key.read_text(encoding="utf-8")) if key.exists() else None
    validate(env, account)
    if not admin:
        env = {k: v for k, v in env.items() if k not in ADMIN_ONLY}
    out = root / "dist" / f"cau-hinh-{'admin' if admin else 'nguoi-dung'}.zip"
    out.parent.mkdir(exist_ok=True)
    with pyzipper.AESZipFile(out, "w", compression=pyzipper.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as z:
        z.setpassword(password.encode("utf-8"))
        z.writestr(".env", "".join(f'{k}="{v}"\n' for k, v in env.items()))
        z.writestr("service_account.json", json.dumps(account))
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        secret = getpass.getpass("Đặt mật khẩu cho file .zip (ít nhất 8 ký tự): ")
        if len(secret) < 8:
            raise ConfigError("Mật khẩu quá ngắn")
        print("Đã tạo", pack(ROOT, "--admin" in sys.argv, secret))
    except ConfigError as exc:
        sys.exit(f"Lỗi: {exc}")
