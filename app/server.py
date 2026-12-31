"""API nội bộ (127.0.0.1) cho giao diện."""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import wraps
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory, session

from app import config, customers, letters, sheets, store, updater
from app.config import settings
from app.sap import SAPError
from app.sheets import SheetError
from app.version import APP_VERSION
from app.words import CURRENCIES

log = logging.getLogger("debtletter")
WEB = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent) / "web"
app = Flask(__name__, static_folder=None)
app.config.update(MAX_CONTENT_LENGTH=5 * 1024 * 1024, SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True)

job = {"state": "idle", "kind": "", "done": 0, "total": 0, "message": "", "result": None}
_job_lock = threading.Lock()
_failures: dict[str, list[float]] = {}


def busy() -> bool:
    return job["state"] == "running"


# ---------------------------------------------------------------- bảo vệ
@app.before_request
def _local_only():
    # Chặn trang web lạ mở trong trình duyệt gọi vào app (DNS rebinding / CSRF)
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        return jsonify(error="Không hợp lệ"), 403
    if request.method != "GET" and request.headers.get("X-App") != "1":
        return jsonify(error="Không hợp lệ"), 403


@app.after_request
def _headers(res):
    res.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    res.headers["X-Content-Type-Options"] = "nosniff"
    if request.path.startswith("/api/"):
        res.headers["Cache-Control"] = "no-store"
    return res


@app.errorhandler(ValueError)
@app.errorhandler(SAPError)
@app.errorhandler(SheetError)
@app.errorhandler(updater.UpdateError)
def _known_error(exc):
    return jsonify(error=str(exc)), 400


@app.errorhandler(500)
def _unknown_error(exc):
    log.error("Lỗi không lường trước", exc_info=getattr(exc, "original_exception", exc))
    return jsonify(error="App gặp lỗi. Gửi file nhật ký (app.log) cho IT."), 500


def login(*roles, permission=None, allow_must_change=False):
    """roles: chỉ các vai trò này (quản trị). permission: vai trò phải có quyền này."""
    def wrap(fn):
        @wraps(fn)
        def inner(*a, **kw):
            user = store.find(session.get("user") or "") if settings.ready and session.get("user") else None
            if not user or user["active"] != "1":
                session.clear()
                return jsonify(error="Phiên đăng nhập đã hết, hãy đăng nhập lại", login=True), 401
            if user["must_change"] == "1" and not allow_must_change:
                return jsonify(error="Hãy đổi mật khẩu trước khi sử dụng"), 403
            granted = (store.role(user["role"]) or {"permissions": []})["permissions"]
            if (roles and user["role"] not in roles) or (permission and permission not in granted):
                return jsonify(error="Tài khoản của bạn không có quyền làm việc này"), 403
            g.user = user
            return fn(*a, **kw)
        return inner
    return wrap


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _date(value, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ValueError(f"{label} không hợp lệ") from None


# ---------------------------------------------------------------- trang + phiên đăng nhập
@app.get("/")
def index():
    return send_from_directory(WEB, "index.html")


@app.get("/web/<path:name>")
def web(name):
    return send_from_directory(WEB, name)


@app.get("/api/me")
def me():
    user = None
    if settings.ready and session.get("user"):
        user = store.find(session["user"])
    return jsonify(app="DebtLetter", version=APP_VERSION, ready=settings.ready, setup_error=settings.error,
                   user=store.public(user) if user and user["active"] == "1" else None)


@app.post("/api/setup")
def setup():
    file = request.files.get("file")
    if not file:
        raise ValueError("Chưa chọn file cấu hình (.zip)")
    config.import_zip(file.read(), request.form.get("password", ""))
    store.clear_cache()
    sheets.reset()
    session.clear()
    return jsonify(ok=True)


@app.post("/api/login")
def do_login():
    if not settings.ready:
        raise ValueError(settings.error)
    name = str(body().get("username") or "").strip()
    recent = [t for t in _failures.get(name.lower(), []) if time.time() - t < 300]
    if len(recent) >= 5:
        return jsonify(error="Sai mật khẩu quá nhiều lần. Thử lại sau 5 phút."), 429
    user = store.authenticate(name, str(body().get("password") or ""))
    if not user:
        _failures[name.lower()] = recent + [time.time()]
        return jsonify(error="Sai tên đăng nhập hoặc mật khẩu"), 401
    _failures.pop(name.lower(), None)
    session["user"] = user["username"]
    return jsonify(user=store.public(user))


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify(ok=True)


@app.post("/api/password")
@login(allow_must_change=True)
def password():
    store.change_password(g.user["username"], str(body().get("current") or ""), str(body().get("new") or ""))
    return jsonify(ok=True)


# ---------------------------------------------------------------- việc chạy nền (đồng bộ, tạo thư)
def _start(kind: str, fn, *args) -> None:
    with _job_lock:
        if busy():
            raise ValueError("Đang có việc khác chạy, vui lòng chờ")
        job.update(state="running", kind=kind, done=0, total=0, message="", result=None)

    def run():
        try:
            result = fn(*args)
            job.update(state="done", result=result)
        except (ValueError, SAPError, SheetError, OSError) as exc:
            log.warning("%s: %s", kind, exc)
            job.update(state="error", message=str(exc))
        except Exception:
            log.exception("%s lỗi", kind)
            job.update(state="error", message="App gặp lỗi. Gửi file nhật ký (app.log) cho IT.")
    threading.Thread(target=run, daemon=True).start()


@app.get("/api/job")
@login()
def job_status():
    return jsonify(job)


# ---------------------------------------------------------------- khách hàng
@app.get("/api/customers")
@login()
def customer_list():
    with ThreadPoolExecutor(1) as pool:  # hai file Google khác nhau: đọc cùng lúc
        contacts = pool.submit(store.contacts, True)
        return jsonify(customers=customers.load(), contacts=contacts.result())


@app.post("/api/customers/sync")
@login(permission="sync")
def customer_sync():
    cutoff = _date(body().get("cutoff"), "Ngày chốt số dư")
    prior = _date(body()["prior"], "Ngày chốt kỳ trước") if body().get("prior") else None
    if prior and prior >= cutoff:
        raise ValueError("Ngày chốt kỳ trước phải trước ngày chốt số dư")
    _start("sync", customers.sync, cutoff, prior)
    return jsonify(ok=True)


@app.put("/api/customers/<path:code>")
@login(permission="customers")
def customer_update(code):
    customers.update(code, body())
    return jsonify(ok=True)


# ---------------------------------------------------------------- tạo thư
def _problem(c: dict, cutoff: date, prior: date | None) -> str:
    """Lý do không được tạo thư cho khách này ("" = được)."""
    if c["company"] not in letters.COMPANY_SUFFIX:
        return "chưa phân loại IMV / GHA / VHA"
    if c["balance_date"] != cutoff.isoformat():
        return f"số dư chưa đồng bộ cho ngày {cutoff:%d/%m/%Y}"
    if c["balance_company"] != c["company"]:
        return f"số dư chưa đồng bộ theo {c['company']}"
    if prior and c["prior_date"] != prior.isoformat():
        return f"số dư kỳ trước chưa đồng bộ cho ngày {prior:%d/%m/%Y}"
    values = [c[x] for x in CURRENCIES] + ([c[f"prior_{x}"] for x in CURRENCIES] if prior else [])
    return "số dư âm (khách trả trước), mẫu thư chỉ có phần phải thu" if min(values) < 0 else ""


def _new_folder(parent: Path, cutoff: date) -> Path:
    """Mỗi lần tạo thư là 1 thư mục mới, nên không ghi đè thư cũ (kế toán có thể đã sửa tay)."""
    base = parent / f"{letters.FILE_PREFIX}_{cutoff:%d-%m-%Y}"
    out, n = base, 2
    while out.exists():
        out, n = parent / f"{base.name} ({n})", n + 1
    out.mkdir(parents=True)
    return out


def _generate(data: dict, folder: Path, user: str) -> dict:
    by_code = {c["code"]: c for c in customers.load()}
    todo, skipped = [], []
    for item in data["items"]:
        c = by_code.get(item["code"])
        reason = _problem(c, data["cutoff"], data["prior"]) if c else "không còn trên sheet"
        if reason:
            skipped.append({"code": item["code"], "name": c["name"] if c else "", "reason": reason})
        else:
            todo.append({**c, "langs": item["langs"]})
    if not todo:
        return {"created": 0, "customers": 0, "skipped": skipped, "folder": str(folder)}
    job["total"] = sum(len(c["langs"]) for c in todo)
    folder = _new_folder(folder, data["cutoff"])
    numbers = store.reserve_numbers(todo, data["cutoff"], user)
    contacts, reply = store.contacts(), data["reply"]
    created = 0
    for c in todo:
        own = contacts.get(c["company"], {})  # để trống trên màn hình = dùng liên hệ của đơn vị gửi thư
        c_reply = dataclasses.replace(reply, phone=reply.phone or own.get("phone", ""), email=reply.email or own.get("email", ""))
        for lang in c["langs"]:
            en = lang == "en"
            doc = letters.build(letters.Letter(
                company=c["company"], lang=lang, number=numbers[c["code"]], cutoff=data["cutoff"], sent=data["sent"],
                deadline=data["deadline"], name=(en and c["name_en"]) or c["name"],
                address=(en and c["address_en"]) or c["address"], attention=c["attention"],
                amounts={x: c[x] for x in CURRENCIES}, prior_date=data["prior"],
                prior_amounts={x: c[f"prior_{x}"] for x in CURRENCIES}, reply=c_reply))
            doc.save(folder / letters.output_name(c["company"], lang, c["code"], c["name"]))
            created += 1
            job["done"] = created
    return {"created": created, "customers": len(todo), "skipped": skipped, "folder": str(folder)}


@app.post("/api/letters")
@login(permission="letters")
def letters_create():
    b = body()
    data = {"cutoff": _date(b.get("cutoff"), "Ngày chốt số dư"), "sent": _date(b.get("sent"), "Ngày gửi thư"),
            "deadline": _date(b.get("deadline"), "Hạn phản hồi"),
            "prior": _date(b["prior"], "Ngày chốt kỳ trước") if b.get("prior") else None}
    if data["deadline"] <= data["sent"]:
        raise ValueError("Hạn phản hồi phải sau ngày gửi thư")
    if data["prior"] and data["prior"] >= data["cutoff"]:
        raise ValueError("Ngày chốt kỳ trước phải trước ngày chốt số dư")
    r = b.get("reply") or {}
    data["reply"] = letters.Reply(**{k: " ".join(str(r.get(k) or "").split()) for k in letters.Reply.__dataclass_fields__})
    if not data["reply"].attention:
        raise ValueError("Hãy điền người, bộ phận nhận thư phản hồi")
    if r.get("own_address") is False and not data["reply"].address:
        raise ValueError("Hãy điền địa chỉ nhận thư phản hồi")
    items = {}
    for i in b.get("items") or []:
        langs = [x for x in letters.LANGS if x in (i.get("langs") or [])]
        if langs:
            items[str(i.get("code"))] = {"code": str(i.get("code")), "langs": langs}
    if not items:
        raise ValueError("Hãy tick chọn ít nhất một thư cần tạo")
    data["items"] = list(items.values())
    folder = Path(str(b.get("folder") or ""))
    if not folder.is_absolute():
        raise ValueError("Hãy chọn thư mục lưu")
    _start("letters", _generate, data, folder, g.user["username"])
    return jsonify(ok=True)


@app.post("/api/open-folder")
@login()
def open_folder():
    folder = Path(str(body().get("folder") or ""))
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("Không thấy thư mục")
    os.startfile(folder)
    return jsonify(ok=True)


# ---------------------------------------------------------------- lựa chọn gần nhất của người dùng trên máy này
def _prefs_path() -> Path:
    return config.data_dir() / f"prefs-{re.sub(r'[^a-z0-9]', '_', g.user['username'].lower())}.json"


@app.get("/api/prefs")
@login()
def prefs():
    today = date.today()
    cutoff = date(today.year, 12, 31) if today.month == 12 else date(today.year - 1, 12, 31)
    sent = max(today, cutoff)
    out = {"cutoff": cutoff.isoformat(), "sent": sent.isoformat(), "deadline": (sent + timedelta(days=15)).isoformat(),
           "prior_default": date(cutoff.year - 1, 12, 31).isoformat(),
           "folder": str(Path.home() / "Documents" / "Thu xac nhan cong no"), "reply": {}}
    try:
        saved = json.loads(_prefs_path().read_text(encoding="utf-8"))
        out.update({k: saved[k] for k in ("folder", "reply") if saved.get(k)})
    except (OSError, ValueError, AttributeError):
        pass
    return jsonify(out)


@app.put("/api/prefs")
@login()
def prefs_save():
    data = {k: body().get(k) for k in ("folder", "reply")}
    _prefs_path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return jsonify(ok=True)


# ---------------------------------------------------------------- người dùng (admin)
@app.get("/api/users")
@login("admin")
def user_list():
    return jsonify(users=[store.public(u) for u in store.users(fresh=True)],
                   roles=[{**r, "users": sum(u["role"] == r["id"] for u in store.users())} for r in store.roles()],
                   permissions=store.PERMISSIONS)


@app.post("/api/users")
@login("admin")
def user_save():
    store.save_user(body(), g.user["username"])
    return jsonify(ok=True)


@app.post("/api/roles")
@login("admin")
def role_save():
    store.save_role(body())
    return jsonify(ok=True)


@app.delete("/api/roles/<role_id>")
@login("admin")
def role_delete(role_id):
    store.delete_role(role_id)
    return jsonify(ok=True)


# ---------------------------------------------------------------- phiên bản
@app.get("/api/version")
@login()
def version_info():
    return jsonify(updater.info(g.user["role"] == "admin", request.args.get("force") == "1"))


@app.get("/api/version/progress")
@login()
def version_progress():
    return jsonify(updater.state)


@app.post("/api/version/update")
@login()
def version_update():
    channel = "beta" if body().get("channel") == "beta" else "stable"
    if channel == "beta" and g.user["role"] != "admin":
        return jsonify(error="Chỉ quản trị được cài bản thử nghiệm"), 403
    if busy():
        raise ValueError("Đang đồng bộ hoặc tạo thư, hãy chờ xong rồi cập nhật")
    return jsonify(version=updater.start(channel))


@app.post("/api/version/promote")
@login("admin")
def version_promote():
    updater.promote(str(body().get("version") or ""))
    log.info("%s phát hành %s", g.user["username"], body().get("version"))
    return jsonify(ok=True)


@app.post("/api/version/token")
@login("admin")
def version_token():
    updater.save_token(str(body().get("token") or ""))
    return jsonify(ok=True)
