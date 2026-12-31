import time

import docx
import pytest

from app import server, store, updater
from tests.fakes import install, line
from tests.test_data import sample

H = {"X-App": "1"}


@pytest.fixture
def ctx(monkeypatch, tmp_path):
    monkeypatch.setenv("DEBTLETTER_DATA_DIR", str(tmp_path / "data"))
    data = sample()
    data["VHA"][1].append(line("D", 0, 9999))  # khách D: số dư âm
    fakes = install(monkeypatch.setattr, data)
    server.app.secret_key = "test"
    server._failures.clear()
    store.save_user({"username": "admin", "role": "admin", "password": "admin-pass"}, "t")
    store.change_password("admin", "admin-pass", "admin-pass-2")
    for name, role in (("ketoan", "accountant"), ("xem", "viewer")):
        store.save_user({"username": name, "role": role, "password": "tam-thoi-1", "new": True}, "admin")
        store.change_password(name, "tam-thoi-1", "mat-khau-1")
    return fakes, tmp_path


def wait(c):
    for _ in range(200):
        status = c.get("/api/job").json
        if status["state"] != "running":
            return status
        time.sleep(0.02)
    raise AssertionError("việc nền chạy quá lâu")


def client(name=None, password="mat-khau-1"):
    c = server.app.test_client()
    if name:
        assert c.post("/api/login", json={"username": name, "password": password}, headers=H).status_code == 200
    return c


BODY = {"cutoff": "2026-12-31", "sent": "2026-12-31", "deadline": "2027-01-15",
        "reply": {"own_address": True, "attention": "Phòng Kế toán", "attention_en": "Accounting Department"}}


def test_guards(ctx):
    c = client()
    assert c.get("/api/customers").status_code == 401
    assert c.post("/api/login", json={}).status_code == 403  # thiếu X-App
    assert c.get("/api/me", headers={"Host": "evil.com"}).status_code == 403
    viewer = client("xem")
    assert viewer.get("/api/customers").status_code == 200
    for path in ("/api/customers/sync", "/api/letters", "/api/users", "/api/version/promote", "/api/version/token"):
        assert viewer.post(path, json={}, headers=H).status_code == 403
    acc = client("ketoan")
    assert acc.get("/api/users").status_code == 403
    assert acc.post("/api/version/update", json={"channel": "beta"}, headers=H).status_code == 403


def test_role_permissions(ctx):
    admin = client("admin", "admin-pass-2")
    assert admin.post("/api/roles", json={"name": "Chỉ đồng bộ", "permissions": ["sync"]}, headers=H).status_code == 200
    role = admin.get("/api/users").json["roles"][-1]["id"]
    store.save_user({"username": "ketoan", "role": role}, "admin")
    c = client("ketoan")
    assert c.post("/api/letters", json={}, headers=H).status_code == 403
    assert c.put("/api/customers/A", json={}, headers=H).status_code == 403
    assert c.post("/api/customers/sync", json={"cutoff": "2026-12-31"}, headers=H).status_code == 200
    assert wait(c)["state"] == "done"
    assert c.post("/api/roles", json={"name": "Hack", "permissions": []}, headers=H).status_code == 403
    assert c.delete(f"/api/roles/{role}", headers=H).status_code == 403


def test_must_change_and_deactivate(ctx):
    store.save_user({"username": "moi", "role": "accountant", "password": "tam-thoi-1", "new": True}, "admin")
    c = client("moi", "tam-thoi-1")
    assert c.get("/api/customers").status_code == 403
    assert c.post("/api/password", json={"current": "tam-thoi-1", "new": "mat-khau-9"}, headers=H).status_code == 200
    assert c.get("/api/customers").status_code == 200
    store.save_user({"username": "moi", "role": "accountant", "active": False}, "admin")
    assert c.get("/api/customers").status_code == 401


def test_lockout(ctx):
    c = client()
    codes = [c.post("/api/login", json={"username": "xem", "password": "x"}, headers=H).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


def test_sync_then_generate(ctx):
    _, tmp = ctx
    c, out = client("ketoan"), tmp / "thu"
    items = [{"code": "A", "langs": ["vi", "en"]}, {"code": "B", "langs": ["en"]}, {"code": "D", "langs": ["vi"]}]
    assert c.post("/api/customers/sync", json={"cutoff": "2026-12-31"}, headers=H).status_code == 200
    assert wait(c)["state"] == "done"
    res = c.post("/api/letters", json={**BODY, "items": items, "folder": str(out)}, headers=H)
    assert res.status_code == 200, res.json
    result = wait(c)["result"]
    assert (result["created"], [s["code"] for s in result["skipped"]]) == (3, ["D"])
    assert [p.name for p in out.iterdir()] == ["Thư xác nhận công nợ_31-12-2026"]
    first = out / "Thư xác nhận công nợ_31-12-2026"
    names = sorted(p.name for p in first.iterdir())
    assert names == ["Thư xác nhận công nợ_A - Khách A_IMV.docx", "Thư xác nhận công nợ_A - Khách A_IMV_ENG.docx",
                     "Thư xác nhận công nợ_B - Khách B_IMV_ENG.docx"]
    assert docx.Document(first / names[0]).paragraphs[3].text == "Số: 001/2026/TXN"
    contact = [t for t in docx.Document(first / names[0]).tables if len(t.rows) == 4][0].cell(3, 1).text
    assert contact == ": 028 IMV – imv@example.com"
    # tạo lại: giữ số, không ghi đè file cũ
    c.post("/api/letters", json={**BODY, "items": items[:1], "folder": str(out)}, headers=H)
    assert wait(c)["state"] == "done"
    again = out / "Thư xác nhận công nợ_31-12-2026 (2)" / "Thư xác nhận công nợ_A - Khách A_IMV.docx"
    assert docx.Document(again).paragraphs[3].text == "Số: 001/2026/TXN"
    # đổi phân loại mà chưa đồng bộ lại: không được lấy số dư của IMV cho thư GHA
    assert c.put("/api/customers/A", json={"company": "GHA"}, headers=H).status_code == 200
    c.post("/api/letters", json={**BODY, "items": items[:1], "folder": str(out)}, headers=H)
    assert "theo GHA" in wait(c)["result"]["skipped"][0]["reason"]
    # ngày chốt khác với lần đồng bộ: không được tạo thư bằng số dư cũ
    c.post("/api/letters", json={**BODY, "cutoff": "2026-11-30", "items": items, "folder": str(out)}, headers=H)
    result = wait(c)["result"]
    assert result["created"] == 0 and len(result["skipped"]) == 3 and len(list(out.iterdir())) == 2


@pytest.mark.parametrize("change", [{"deadline": "2026-12-31"}, {"cutoff": "x"}, {"items": []}, {"folder": "abc"},
                                    {"prior": "2027-01-01"}, {"reply": {"attention": "A", "own_address": False}}])
def test_letter_validation(ctx, change):
    payload = {**BODY, "items": [{"code": "A", "langs": ["vi"]}], "folder": str(ctx[1]), **change}
    assert client("ketoan").post("/api/letters", json=payload, headers=H).status_code == 400


def rel(v):
    return {"version": v, "sha256": "0", "notes": "", "published_at": ""}


def test_versions(ctx, monkeypatch):
    monkeypatch.setattr(updater, "APP_VERSION", "1.0.5")
    monkeypatch.setattr(updater, "stable", lambda force=False: rel("1.0.4"))
    monkeypatch.setattr(updater, "_cached", lambda name, load, force: rel("1.0.5"))
    admin = client("admin", "admin-pass-2").get("/api/version").json
    assert admin["can_promote"] and not admin["beta_update"] and not admin["update"]
    assert "beta" not in client("ketoan").get("/api/version").json
    with pytest.raises(updater.UpdateError):
        updater.promote("1.0.6")
    monkeypatch.setattr(updater, "APP_VERSION", "1.0.3")
    assert client("ketoan").get("/api/version").json["update"]
