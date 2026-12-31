"""Dữ liệu dùng chung giữa các máy, nằm ở Google Sheet riêng của IT: người dùng và lịch sử thư (để đánh số)."""
from __future__ import annotations

import re
import threading
import time
from datetime import date, datetime

from werkzeug.security import check_password_hash, generate_password_hash

from app import sheets
from app.config import settings

PERMISSIONS = {"sync": "Đồng bộ SAP", "customers": "Sửa khách hàng", "letters": "Tạo thư"}
ADMIN = {"id": "admin", "name": "Quản trị (IT)", "permissions": list(PERMISSIONS)}  # luôn đủ quyền, không sửa / xoá được
DEFAULT_ROLES = [["accountant", "Kế toán", "sync,customers,letters"], ["viewer", "Chỉ xem", ""]]
USERS_TAB, ROLES_TAB, HISTORY_TAB, CONTACTS_TAB = "NguoiDung", "VaiTro", "LichSuThu", "LienHeCongTy"
USER_FIELDS = ["username", "full_name", "role", "password_hash", "active", "must_change", "updated_at", "updated_by"]
HISTORY_FIELDS = ["time", "user", "number", "company", "code", "name", "cutoff", "langs", "VND", "USD", "EUR"]
ROLE_FIELDS = ["id", "name", "permissions"]
CONTACT_FIELDS = ["company", "phone", "email"]
CACHE_SECONDS = 60
STALE_SECONDS = 600
MIN_PASSWORD = 8

_lock = threading.RLock()
_cache: dict = {"at": 0.0, "users": None, "roles": None, "contacts": None}


def _now() -> str:
    return f"{datetime.now():%Y-%m-%d %H:%M:%S}"


def _records(rows: list[list], fields: list[str]) -> list[dict]:
    return [{f: str(r[i]).strip() if i < len(r) else "" for i, f in enumerate(fields)} for r in rows[1:]]


# ---------------------------------------------------------------- người dùng
def users(fresh: bool = False) -> list[dict]:
    """Quá 60 giây thì đọc lại ở nền, thao tác đang bấm không phải chờ. Khoá tài khoản có hiệu lực ở máy khác sau ~1 phút."""
    known, age = _cache["users"], time.time() - _cache["at"]
    if not fresh and known is not None and age < STALE_SECONDS:
        if age > CACHE_SECONDS and not _cache.get("loading"):
            _cache["loading"] = True
            threading.Thread(target=_reload, daemon=True).start()
        return known
    with _lock:
        book = sheets.system_sheet()
        book.ensure_tab(USERS_TAB, USER_FIELDS)
        found = [{**u, "row": i + 1} for i, u in enumerate(_records(book.read(USERS_TAB), USER_FIELDS)) if u["username"]]
        if not found:
            found = [_first_admin(book)]
        _cache.update(at=time.time(), users=found, roles=_read_roles(book))
        return found


def _reload() -> None:
    try:
        users(fresh=True)
    except (sheets.SheetError, ValueError):
        pass  # mất mạng: giữ dữ liệu cũ, quá STALE_SECONDS sẽ báo lỗi
    finally:
        _cache["loading"] = False


def _read_roles(book) -> list[dict]:
    if not book.has_tab(ROLES_TAB):
        book.ensure_tab(ROLES_TAB, ROLE_FIELDS)
        book.append(ROLES_TAB, DEFAULT_ROLES)
    found = [{"id": r["id"], "name": r["name"], "permissions": [p for p in PERMISSIONS if p in r["permissions"].split(",")], "row": i}
             for i, r in enumerate(_records(book.read(ROLES_TAB), ROLE_FIELDS), 1) if r["id"] and r["id"] != "admin"]
    return [ADMIN, *found]


def roles() -> list[dict]:
    if _cache["roles"] is None:
        users(fresh=True)
    return _cache["roles"]


def role(role_id: str) -> dict | None:
    return next((r for r in roles() if r["id"] == role_id), None)


def save_role(data: dict) -> None:
    name = " ".join(str(data.get("name") or "").split())
    if not 2 <= len(name) <= 40:
        raise ValueError("Tên vai trò dài 2-40 ký tự")
    allowed = ",".join(p for p in PERMISSIONS if p in (data.get("permissions") or []))
    with _lock:
        users(fresh=True)
        old = role(str(data.get("id") or "")) if data.get("id") else None
        if data.get("id") and (not old or old is ADMIN):
            raise ValueError("Không sửa được vai trò này")
        if any(r["name"].lower() == name.lower() and r is not old for r in roles()):
            raise ValueError(f"Đã có vai trò {name}")
        book = sheets.system_sheet()
        if old:
            book.write(ROLES_TAB, {(old["row"], 1): name, (old["row"], 2): allowed})
        else:
            book.append(ROLES_TAB, [[f"r{int(time.time() * 1000)}", name, allowed]])
        users(fresh=True)


def delete_role(role_id: str) -> None:
    with _lock:
        everyone = users(fresh=True)
        old = role(role_id)
        if not old or old is ADMIN:
            raise ValueError("Không xoá được vai trò này")
        if any(u["role"] == role_id for u in everyone):
            raise ValueError("Còn người dùng mang vai trò này. Hãy đổi vai trò cho họ trước.")
        sheets.system_sheet().write(ROLES_TAB, {(old["row"], i): "" for i in range(len(ROLE_FIELDS))})
        users(fresh=True)


def _first_admin(book) -> dict:
    """Lần chạy đầu tiên (chưa có ai): tạo admin từ ADMIN_USERNAME / ADMIN_PASSWORD trong .env."""
    name, password = settings.get("ADMIN_USERNAME"), settings.get("ADMIN_PASSWORD")
    if not name or not password:
        raise ValueError("Chưa có tài khoản nào. IT cần mở app lần đầu bằng cấu hình có ADMIN_USERNAME và ADMIN_PASSWORD.")
    user = {"username": name, "full_name": "Quản trị", "role": "admin",
            "password_hash": generate_password_hash(password), "active": "1", "must_change": "1",
            "updated_at": _now(), "updated_by": "system"}
    book.append(USERS_TAB, [[user[f] for f in USER_FIELDS]])
    return {**user, "row": 1}


def find(username: str, fresh: bool = False) -> dict | None:
    return next((u for u in users(fresh) if u["username"].lower() == username.strip().lower()), None)


def clear_cache() -> None:
    _cache.update(at=0.0, users=None, roles=None, contacts=None)


def public(user: dict) -> dict:
    return {"username": user["username"], "full_name": user["full_name"], "role": user["role"],
            "role_label": (role(user["role"]) or {"name": "Vai trò đã xoá"})["name"],
            "permissions": (role(user["role"]) or {"permissions": []})["permissions"], "active": user["active"] == "1",
            "must_change": user["must_change"] == "1"}


_DUMMY = generate_password_hash("x")


def authenticate(username: str, password: str) -> dict | None:
    user = find(username, fresh=True)
    ok = check_password_hash(user["password_hash"] if user else _DUMMY, password)  # tài khoản sai cũng tốn thời gian như nhau
    return user if user and ok and user["active"] == "1" and role(user["role"]) else None


def _check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Mật khẩu cần ít nhất {MIN_PASSWORD} ký tự")


def save_user(data: dict, by: str) -> None:
    """Thêm hoặc sửa. Mật khẩu trống = giữ mật khẩu cũ; đặt mật khẩu mới = người dùng phải đổi ở lần đăng nhập sau."""
    username = str(data.get("username") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._@-]{3,60}", username):
        raise ValueError("Tên đăng nhập dài 3-60 ký tự, chỉ gồm chữ không dấu, số và . _ @ -")
    if not role(str(data.get("role") or "")):
        raise ValueError("Vai trò không hợp lệ")
    password = str(data.get("password") or "")
    with _lock:
        everyone = users(fresh=True)
        old = find(username)
        if data.get("new") and old:
            raise ValueError(f"Đã có tài khoản {username}")
        if not old or password:
            _check_password(password)
        user = {**(old or {}), "username": old["username"] if old else username,
                "full_name": " ".join(str(data.get("full_name") or "").split()) or username,
                "role": data["role"], "active": "1" if data.get("active", True) else "0"}
        admins = [u for u in everyone if u["role"] == "admin" and u["active"] == "1" and u is not old]
        if not admins and (user["role"] != "admin" or user["active"] != "1"):
            raise ValueError("Phải còn ít nhất một tài khoản quản trị đang hoạt động")
        if password:
            user.update(password_hash=generate_password_hash(password), must_change="1")
        _write_user(user, by)


def change_password(username: str, current: str, new: str) -> None:
    _check_password(new)
    with _lock:
        user = authenticate(username, current)
        if not user:
            raise ValueError("Mật khẩu hiện tại không đúng")
        if current == new:
            raise ValueError("Mật khẩu mới phải khác mật khẩu hiện tại")
        _write_user({**user, "password_hash": generate_password_hash(new), "must_change": "0"}, username)


def _write_user(user: dict, by: str) -> None:
    user.update(updated_at=_now(), updated_by=by)
    row = [user.get(f, "") for f in USER_FIELDS]
    book = sheets.system_sheet()
    if user.get("row"):
        book.write(USERS_TAB, {(user["row"], i): v for i, v in enumerate(row)})
    else:
        book.append(USERS_TAB, [row])
    users(fresh=True)


# ---------------------------------------------------------------- liên hệ của đơn vị gửi thư (lấy từ SAP khi đồng bộ)
def contacts(fresh: bool = False) -> dict[str, dict]:
    if _cache["contacts"] is None or fresh:
        _cache["contacts"] = _read_contacts()
    return _cache["contacts"]


def _read_contacts() -> dict[str, dict]:
    book = sheets.system_sheet()
    book.ensure_tab(CONTACTS_TAB, CONTACT_FIELDS)
    return {r["company"]: {"phone": r["phone"], "email": r["email"]}
            for r in _records(book.read(CONTACTS_TAB), CONTACT_FIELDS) if r["company"]}


def save_contacts(found: dict[str, dict]) -> None:
    """Ô trống trên SAP không xoá giá trị đang có (IT có thể điền tay vào tab này)."""
    old = contacts(fresh=True)
    rows = list(dict.fromkeys([*old, *found]))
    cells = {}
    for i, company in enumerate(rows, 1):
        now = {k: found.get(company, {}).get(k) or old.get(company, {}).get(k, "") for k in ("phone", "email")}
        if now != old.get(company):
            cells.update({(i, 0): company, (i, 1): now["phone"], (i, 2): now["email"]})
    sheets.system_sheet().write(CONTACTS_TAB, cells)
    _cache["contacts"] = None


# ---------------------------------------------------------------- lịch sử thư + đánh số
def history() -> list[dict]:
    book = sheets.system_sheet()
    book.ensure_tab(HISTORY_TAB, HISTORY_FIELDS)
    return _records(book.read(HISTORY_TAB), HISTORY_FIELDS)


def assign_numbers(past: list[dict], items: list[dict], cutoff: date) -> dict[str, str]:
    """Số thư theo từng công ty và năm chốt: 001/2026/TXN, 002/... Tạo lại thư cho cùng khách, cùng ngày chốt thì giữ số
    cũ; bản tiếng Việt và tiếng Anh dùng chung số."""
    used: dict[str, int] = {}
    known: dict[tuple, str] = {}
    for h in past:
        m = re.fullmatch(r"(\d+)/(\d{4})/TXN", h["number"])
        if not m:
            continue
        if int(m[2]) == cutoff.year:
            used[h["company"]] = max(used.get(h["company"], 0), int(m[1]))
        known[(h["company"], h["code"], h["cutoff"])] = h["number"]
    out = {}
    for item in items:
        number = known.get((item["company"], item["code"], cutoff.isoformat()))
        if not number:
            used[item["company"]] = used.get(item["company"], 0) + 1
            number = f"{used[item['company']]:03d}/{cutoff.year}/TXN"
        out[item["code"]] = number
    return out


def reserve_numbers(items: list[dict], cutoff: date, user: str) -> dict[str, str]:
    """Ghi lịch sử trước khi tạo file: lỗi giữa chừng thì bỏ trống số, không cấp lại số đã dùng."""
    with _lock:
        numbers = assign_numbers(history(), items, cutoff)
        rows = [[_now(), user, numbers[i["code"]], i["company"], i["code"], i["name"], cutoff.isoformat(),
                 "+".join(i["langs"]), i["VND"], i["USD"], i["EUR"]] for i in items]
        sheets.system_sheet().append(HISTORY_TAB, rows)
    return numbers
