"""Mở app với SAP và Google Sheets giả lập để xem giao diện: python -m tests.demo -> http://127.0.0.1:5077
Đăng nhập: admin / admin-pass"""
import os
import random
import tempfile

os.environ.setdefault("DEBTLETTER_DATA_DIR", tempfile.mkdtemp())

from app import server, store  # noqa: E402
from tests.fakes import bp, install, line  # noqa: E402


def data():
    rnd = random.Random(1)
    names = ["Công ty TNHH Nhựa Ánh Dương", "Công ty CP Bao bì Sài Gòn", "Siêu thị Mẹ và Bé Hoa Mai", "Pacific Trading Pte Ltd",
             "Cửa hàng Thiên Ân", "Công ty TNHH TM DV Phú Quý"]
    out = {}
    for company, start, count in (("IMV", 1, 120), ("GHA", 90, 40), ("VHA", 200, 12)):
        partners, rows = [], []
        for i in range(start, start + count):
            code, cur = f"KH{i:04d}", "USD" if i % 6 == 4 else "VND"
            partners.append(bp(code, f"{names[i % 6]} {i}", cur, ContactPerson="Phòng Kế toán"))
            amount = rnd.choice([0, 1, 1, 1, -1 if i % 9 == 0 else 1]) * rnd.randint(1, 900) * 100000
            rows.append(line(code, amount, 0, cur if cur == "USD" else None, amount / 25000))
        out[company] = (partners, rows)
    return out


if __name__ == "__main__":
    install(setattr, data())
    store.save_user({"username": "admin", "full_name": "Quản trị IT", "role": "admin"}, "demo")
    store.find("admin", fresh=True)
    store._write_user({**store.find("admin"), "must_change": "0"}, "demo")
    server.app.secret_key = "demo"
    server.app.run("127.0.0.1", 5077, threaded=True)
