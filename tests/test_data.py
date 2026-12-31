import io
from datetime import date

import pytest
import pyzipper

from app import config, customers, sap, sheets, store
from tests.fakes import bp, install, line

D = date(2026, 12, 31)


def sample():
    return {
        "IMV": ([bp("A", "Khách A"), bp("B", "Khách B"), bp("C", "Khách C", "USD"), bp("OLD", "Đã khoá", Valid="tNO")],
                [line("A", 100), line("B", 500, 200), line("C", 9000, 0, "USD", 10.5), line("C", 77, 0)]),
        "GHA": ([bp("A", "Khách A")], [line("A", 1000)]),
        "VHA": ([bp("D", "Khách D", "##")], [line("D", 50), line("D", 1, 0, "EUR", 3), line("D", 1, 0, "JPY", 8)]),
    }


def test_balances_by_currency():
    rows = [line("x", 100, 30), line("x", 2500, 0, "USD", 1.25, 0.25)]
    assert sap.balances("VND", rows) == {"VND": 2570}
    assert sap.balances("USD", rows) == {"USD": 1.0}
    assert sap.balances("##", rows) == {"VND": 70, "USD": 1.0}
    assert sap.balances("VND", [line("x", 5, 5)]) == {}


def test_sync_into_empty_sheet(monkeypatch):
    fake, _, _ = install(monkeypatch.setattr, sample())
    result = customers.sync(D, date(2025, 12, 31))
    assert [a["code"] for a in result["added"]] == ["A", "B", "C", "D"]  # khách đã khoá, hết nợ: bỏ qua
    got = {c["code"]: c for c in customers.load()}
    assert (got["A"]["company"], got["A"]["VND"]) == ("IMV", 100)  # có ở cả IMV và GHA -> mặc định IMV
    assert got["A"]["note"] == "Còn số dư ở GHA"
    assert (got["B"]["company"], got["B"]["VND"]) == ("IMV", 300)
    assert (got["C"]["USD"], got["C"]["VND"]) == (10.5, 0)
    assert (got["D"]["company"], got["D"]["VND"], got["D"]["EUR"]) == ("VHA", 50, 3)
    assert got["D"]["note"] == "Có số dư JPY"
    assert got["A"]["balance_date"] == "2026-12-31" and got["A"]["prior_date"] == "2025-12-31"
    params = [c[3]["json"]["ParamList"] for c in fake.calls if "/List" in c[2] and c[1] == "POST" and c[0] == "GHA"]
    assert params == ["asOf='20261231'", "asOf='20251231'"]
    again = customers.sync(D, date(2025, 12, 31))
    assert not again["added"] and not again["changed"]


def test_sync_keeps_accountant_data(monkeypatch):
    sheet = [["DANH SÁCH KHÁCH HÀNG"], ["STT", "MÃ KH", "Tên KH", "Địa chỉ", "Phân loại", "Kế toán ghi"],
             [1, "a", "Khách A (đã sửa)", "", "IMV", "giữ nguyên"], [2, "ZZZ", "Khách tay", "x", "", ""]]
    _, book, _ = install(monkeypatch.setattr, sample(), {"KH": sheet})
    customers.sync(D, None)
    rows = book.data["KH"]
    assert rows[1][:6] == ["STT", "MÃ KH", "Tên KH", "Địa chỉ", "Phân loại", "Kế toán ghi"]
    assert rows[2][:6] == [1, "a", "Khách A (đã sửa)", "Số 1 đường A", "IMV", "giữ nguyên"]
    assert rows[3][:6] == [2, "ZZZ", "Khách tay", "x", "", ""]
    assert rows[4][1] == "B"
    assert "Tên trên SAP: Khách A" in {c["code"]: c for c in customers.load()}["a"]["note"]


def test_real_sheet_layout(monkeypatch):
    sheet = [[], ["", "DANH SÁCH THÔNG TIN KHÁCH HÀNG"],
             ["", "STT", "MÃ", "TÊN KHÁCH HÀNG", "ĐỊA CHỈ", "NGƯỜI NHẬN", "PHÂN LOẠI"], ["", 1, "A", "Khách A", "", "", "IMV"]]
    _, book, _ = install(monkeypatch.setattr, sample(), {"KH": sheet})
    customers.sync(D, None)
    rows = book.data["KH"]
    assert rows[3][:7] == ["", 1, "A", "Khách A", "Số 1 đường A", "", "IMV"]
    assert [r[1:4] for r in rows[4:]] == [[2, "B", "Khách B"], [3, "C", "Khách C"], [4, "D", "Khách D"]]
    assert rows[2][7] == "Tên tiếng Anh"  # cột app thêm nằm sau cột cuối của kế toán


def test_one_company_down_writes_nothing(monkeypatch):
    fake, book, _ = install(monkeypatch.setattr, sample())
    fake.down.add("GHA")
    with pytest.raises(sap.SAPError):
        customers.sync(D, None)
    assert book.data["KH"] == []


def test_accountant_decides_company(monkeypatch):
    sheet = [["Mã", "Tên khách hàng", "Phân loại"], ["A", "Khách A", "GHA"], ["B", "Khách B", "VH"]]
    _, book, _ = install(monkeypatch.setattr, sample(), {"KH": sheet})
    customers.sync(D, None)
    got = {c["code"]: c for c in customers.load()}
    assert (got["A"]["company"], got["A"]["VND"], got["A"]["note"]) == ("GHA", 1000, "Còn số dư ở IMV")
    # B không có trên SAP VHA: giữ phân loại, không lấy số dư của IMV, không tạo được thư
    assert (got["B"]["company"], got["B"]["VND"], got["B"]["balance_company"]) == ("VHA", 0, "")
    assert "Không có khách này trên SAP VHA" in got["B"]["note"]
    customers.update("A", {"company": "IMV"})
    a = {c["code"]: c for c in customers.load()}["A"]
    assert (a["company"], a["balance_company"]) == ("IMV", "GHA")  # chờ đồng bộ lại
    with pytest.raises(ValueError):
        customers.update("A", {"company": "XYZ"})


def test_new_customer_needs_balance(monkeypatch):
    install(monkeypatch.setattr, {"IMV": ([bp("N", "Không nợ"), bp("G", "Nợ GHA")], []), "GHA": ([bp("G", "Nợ GHA")], [line("G", 7)]),
                                  "VHA": ([], [])})
    customers.sync(D, None)
    assert [(c["code"], c["company"], c["note"]) for c in customers.load()] == [("G", "IMV", "Còn số dư ở GHA")]


def test_priority_and_contacts(monkeypatch):
    both = ([bp("X", "Khách X")], [line("X", 5)])
    install(monkeypatch.setattr, {"IMV": ([], []), "VHA": both, "GHA": ([], [])})
    store.save_contacts({"VHA": {"phone": "nhập tay", "email": ""}})
    customers.sync(D, None)
    assert customers.load()[0]["company"] == "VHA"
    # VHA không đọc được hồ sơ công ty: đồng bộ vẫn chạy, giữ giá trị nhập tay
    assert store.contacts() == {"VHA": {"phone": "nhập tay", "email": ""}, "GHA": {"phone": "028 GHA", "email": "gha@example.com"},
                                "IMV": {"phone": "028 IMV", "email": "imv@example.com"}}


def test_sheet_without_code_column():
    with pytest.raises(sheets.SheetError):
        customers.Table([["Tên", "Tuổi"], ["a", 1]])


def test_update_only_editable(monkeypatch):
    install(monkeypatch.setattr, sample())
    customers.sync(D, None)
    customers.update("B", {"name_en": "Customer B", "VND": 0})
    b = {c["code"]: c for c in customers.load()}["B"]
    assert (b["name_en"], b["company"], b["VND"]) == ("Customer B", "IMV", 300)


def test_column_letter():
    assert [sheets.column_letter(i) for i in (0, 25, 26, 701, 702)] == ["A", "Z", "AA", "ZZ", "AAA"]


def test_users(monkeypatch):
    install(monkeypatch.setattr, sample())
    assert store.authenticate("admin", "sai") is None
    assert store.authenticate("admin", "admin-pass")["must_change"] == "1"
    store.change_password("admin", "admin-pass", "mat-khau-moi")
    assert store.authenticate("Admin", "mat-khau-moi")["must_change"] == "0"
    with pytest.raises(ValueError):  # admin cuối cùng
        store.save_user({"username": "admin", "role": "viewer"}, "admin")
    store.save_user({"username": "ketoan", "role": "accountant", "password": "12345678", "new": True}, "admin")
    assert store.authenticate("ketoan", "12345678")
    with pytest.raises(ValueError):
        store.save_user({"username": "KeToan", "role": "viewer", "password": "12345678", "new": True}, "admin")
    store.save_user({"username": "ketoan", "role": "accountant", "active": False}, "admin")
    assert store.authenticate("ketoan", "12345678") is None


def test_numbers(monkeypatch):
    install(monkeypatch.setattr, sample())
    def item(code, company):
        return {"code": code, "company": company, "name": code, "langs": ["vi"], "VND": 1, "USD": 0, "EUR": 0}
    first = store.reserve_numbers([item("A", "GHA"), item("B", "IMV"), item("E", "IMV")], D, "u")
    assert first == {"A": "001/2026/TXN", "B": "001/2026/TXN", "E": "002/2026/TXN"}
    assert store.reserve_numbers([item("E", "IMV"), item("F", "IMV")], D, "u") == {"E": "002/2026/TXN", "F": "003/2026/TXN"}
    assert store.reserve_numbers([item("E", "IMV")], date(2027, 6, 30), "u") == {"E": "001/2027/TXN"}


ENV = "# c\nSAP_SL_URL=https://x\nSAP_USER='u'\nSAP_PASSWORD=p#1=\nGOOGLE_SHEET_ID=https://docs.google.com/spreadsheets/d/abc_1/edit\nGOOGLE_SYSTEM_SHEET_ID=sys\n"
KEY = '{"type": "service_account", "private_key": "k", "client_email": "e"}'


def make_zip(files, password=None):
    buf = io.BytesIO()
    with pyzipper.AESZipFile(buf, "w", encryption=pyzipper.WZ_AES if password else None) as z:
        if password:
            z.setpassword(password)
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


def test_import_zip(monkeypatch, tmp_path):
    monkeypatch.setenv("DEBTLETTER_DATA_DIR", str(tmp_path))
    raw = make_zip({"cfg/.env": ENV, "cfg/key.json": KEY}, b"bi-mat")
    for bad in ("", "sai"):
        with pytest.raises(config.ConfigError):
            config.import_zip(raw, bad)
    config.import_zip(raw, "bi-mat")
    assert config.settings.ready and config.settings.get("SAP_PASSWORD") == "p#1="
    assert config.sheet_id(config.settings.get("GOOGLE_SHEET_ID")) == "abc_1"
    assert config.settings.sap_login("GHA") == ("GHA", "u", "p#1=")
    assert b"p#1=" not in (tmp_path / "config.dat").read_bytes()  # đã mã hoá
    with pytest.raises(config.ConfigError):
        config.import_zip(make_zip({".env": ENV}))
    with pytest.raises(config.ConfigError):
        config.import_zip(b"khong phai zip")


def test_pack_config_roundtrip(monkeypatch, tmp_path):
    from tools.pack_config import pack
    monkeypatch.setenv("DEBTLETTER_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / ".env").write_text(ENV + "ADMIN_PASSWORD=x\n", encoding="utf-8")
    (tmp_path / "service_account.json").write_text(KEY, encoding="utf-8")
    config.import_zip(pack(tmp_path, False, "12345678").read_bytes(), "12345678")
    assert config.settings.get("SAP_PASSWORD") == "p#1=" and not config.settings.get("ADMIN_PASSWORD")
    config.import_zip(pack(tmp_path, True, "12345678").read_bytes(), "12345678")
    assert config.settings.get("ADMIN_PASSWORD") == "x"


def test_roles(monkeypatch):
    install(monkeypatch.setattr, sample())
    store.users()
    assert [r["id"] for r in store.roles()] == ["admin", "accountant", "viewer"]
    store.save_role({"name": "Trợ lý", "permissions": ["letters", "bịa"]})
    new = store.roles()[-1]
    assert (new["name"], new["permissions"]) == ("Trợ lý", ["letters"])
    store.save_user({"username": "troly", "role": new["id"], "password": "12345678", "new": True}, "admin")
    assert store.public(store.find("troly"))["permissions"] == ["letters"]
    store.save_role({"id": new["id"], "name": "Trợ lý 2", "permissions": ["sync"]})
    assert store.public(store.find("troly"))["permissions"] == ["sync"]
    for bad in (lambda: store.delete_role(new["id"]), lambda: store.delete_role("admin"), lambda: store.save_role({"name": "kế toán"}),
                lambda: store.save_role({"id": "admin", "name": "x y"}),
                lambda: store.save_user({"username": "abc", "role": "la", "password": "12345678"}, "admin")):
        with pytest.raises(ValueError):
            bad()
    store.save_user({"username": "troly", "role": "viewer"}, "admin")
    store.delete_role(new["id"])
    assert [r["id"] for r in store.roles()] == ["admin", "accountant", "viewer"]
