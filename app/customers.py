"""Danh sách khách hàng trên Google Sheet của kế toán và đồng bộ từ SAP.

Nguyên tắc ghi: tìm cột theo tên tiêu đề, thiếu cột nào thì thêm vào cuối; không đụng tới cột khác của kế toán. Khách mới
thêm xuống cuối. Khách đã có: số dư luôn cập nhật; phân loại, tên, địa chỉ, liên hệ chỉ điền khi ô đang trống.
"""
from __future__ import annotations

import re
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

from app import sheets, store
from app.config import COMPANIES, settings
from app.sap import Partner, ServiceLayer
from app.words import CURRENCIES

# trường -> (tiêu đề khi phải tạo cột, các tên khác được nhận)
COLUMNS = {
    "code": ("Mã khách hàng", ["Mã", "Mã KH", "CardCode", "Customer code", "BP Code"]),
    "name": ("Tên khách hàng", ["Tên KH", "Khách hàng", "CardName", "Customer name"]),
    "name_en": ("Tên tiếng Anh", ["Tên KH tiếng Anh", "Tên khách hàng tiếng Anh", "English name"]),
    "company": ("Phân loại", ["Phân loại công ty", "Thuộc công ty"]),
    "tax_code": ("Mã số thuế", ["MST", "Tax code"]),
    "address": ("Địa chỉ", ["Address"]),
    "address_en": ("Địa chỉ tiếng Anh", ["English address"]),
    "attention": ("Người nhận", ["Người liên hệ", "Attention", "Contact person"]),
    "phone": ("Điện thoại", ["Số điện thoại", "SĐT", "Phone"]),
    "email": ("Email", ["E-mail"]),
    "VND": ("Số dư VND", ["Công nợ VND"]),
    "USD": ("Số dư USD", ["Công nợ USD"]),
    "EUR": ("Số dư EUR", ["Công nợ EUR"]),
    "balance_company": ("Số dư của công ty", []),
    "balance_date": ("Ngày chốt số dư", ["Ngày chốt"]),
    "prior_VND": ("Kỳ trước VND", []),
    "prior_USD": ("Kỳ trước USD", []),
    "prior_EUR": ("Kỳ trước EUR", []),
    "prior_date": ("Ngày chốt kỳ trước", []),
    "note": ("Ghi chú đồng bộ", []),
    "synced_at": ("Đồng bộ lúc", []),
}
EDITABLE = ("company", "name", "name_en", "address", "address_en", "attention", "phone", "email")
FILL_IF_BLANK = ("name", "name_en", "tax_code", "address", "attention", "phone", "email")
NUMBERS = tuple(CURRENCIES) + tuple(f"prior_{c}" for c in CURRENCIES)

lock = threading.Lock()  # một thao tác ghi sheet mỗi lúc


def _key(text) -> str:
    text = unicodedata.normalize("NFD", str(text).lower().replace("đ", "d"))
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in text if not unicodedata.combining(c)))


_HEADERS = {_key(alias): f for f, (title, aliases) in COLUMNS.items() for alias in [title, *aliases]}


def _str(value) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value if value is not None else "").strip()


def _num(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(_str(value) or 0)
    except ValueError:
        raise sheets.SheetError(f'Ô số dư trên sheet không phải là số: "{value}"') from None


class Table:
    """Nội dung 1 tab: vị trí dòng tiêu đề, cột của từng trường, các dòng khách hàng."""

    def __init__(self, rows: list[list]):
        self.rows = rows
        self.columns: dict[str, int] = {}
        self.header = 0
        for i, row in enumerate(rows[:10]):
            found: dict[str, int] = {}
            for j, cell in enumerate(row):
                name = _HEADERS.get(_key(cell))
                if name and name not in found:
                    found[name] = j
            if "code" in found and len(found) > len(self.columns):
                self.header, self.columns = i, found
        if not self.columns and any(_str(c) for row in rows for c in row):
            raise sheets.SheetError('Không thấy cột "Mã khách hàng" trong 10 dòng đầu của sheet khách hàng')

    def cell(self, row: int, name: str):
        col = self.columns.get(name)
        data = self.rows[row] if row < len(self.rows) else []
        return data[col] if col is not None and col < len(data) else ""

    def index(self) -> dict[str, int]:
        """mã khách -> dòng đầu tiên có mã đó"""
        out: dict[str, int] = {}
        for i in range(self.header + 1, len(self.rows)):
            code = _str(self.cell(i, "code"))
            if code:
                out.setdefault(code.upper(), i)
        return out

    def missing_columns(self) -> dict[tuple[int, int], str]:
        """Thêm các cột còn thiếu vào sau cột cuối cùng đang có dữ liệu."""
        end = max((len(r) for r in self.rows), default=0)
        cells = {}
        for name, (title, _) in COLUMNS.items():
            if name not in self.columns:
                self.columns[name] = end
                cells[(self.header, end)] = title
                end += 1
        return cells

    def customers(self) -> list[dict]:
        out = []
        for i in self.index().values():
            c = {n: (_num if n in NUMBERS else _str)(self.cell(i, n)) for n in COLUMNS}
            c["company"] = company_code(c["company"])
            out.append(c)
        return out


def company_code(value) -> str:
    code = _str(value).upper()
    return {"VH": "VHA"}.get(code, code)


def classify(by_company: dict[str, dict[str, Partner]], chosen: dict[str, str]) -> dict[str, dict]:
    """Công ty gửi thư của từng khách. chosen = phân loại đang có trên sheet (kế toán quyết định, luôn được giữ); chưa có
    thì mặc định IMV, khách không có ở IMV thì lấy công ty có khách đó. Số dư luôn là của đúng công ty được chọn."""
    data = {c: {code.upper(): p for code, p in partners.items()} for c, partners in by_company.items()}
    out = {}
    for code in dict.fromkeys(code for c in COMPANIES for code in data[c]):
        default = next(c for c in COMPANIES if code in data[c])
        company = chosen.get(code) or default
        partner = data.get(company, {}).get(code)
        others = [c for c in COMPANIES if c != company and code in data[c] and data[c][code].balance]
        notes = [f"Còn số dư ở {', '.join(others)}"] if others else []
        if not partner:
            notes.insert(0, f"Không có khách này trên SAP {company}")
        extra = sorted(set(partner.balance) - set(CURRENCIES)) if partner else []
        if extra:
            notes.append(f"Có số dư {', '.join(extra)}")
        out[code] = {"company": company, "partner": partner or data[default][code], "found": bool(partner), "note": "; ".join(notes),
                     "owing": bool(others or (partner and partner.balance))}
    return out


def plan(table: Table, records: dict, cutoff: date, prior: date | None, now: str):
    """Các ô cần ghi và thống kê. Chỉ ghi ô thực sự thay đổi."""
    cells: dict = dict(table.missing_columns())
    index = table.index()
    last = max([table.header, *(i for i, r in enumerate(table.rows) if any(_str(c) for c in r))])
    added, changed = [], 0
    header = table.rows[table.header] if table.rows else []
    stt = next((j for j, h in enumerate(header) if _key(h) == "stt"), None)  # cột STT của kế toán: đánh tiếp cho khách mới
    used = [r[stt] for r in table.rows[table.header + 1:] if stt is not None and stt < len(r)]
    order = max((int(v) for v in used if isinstance(v, (int, float))), default=0)
    for key, r in sorted(records.items()):
        company, p, note, code = r["company"], r["partner"], r["note"], r["partner"].code
        row = index.get(key)
        new = row is None
        if new:
            if not r["owing"]:
                continue  # khách mới chỉ thêm khi có số dư ở ít nhất một công ty
            last += 1
            row = last
            order += 1
            if stt is not None:
                cells[(row, stt)] = order
            added.append({"code": code, "name": p.name, "company": company})
        elif _str(table.cell(row, "name")) and p.name and " ".join(_str(table.cell(row, "name")).split()) != p.name:
            note = "; ".join(x for x in (note, f"Tên trên SAP: {p.name}") if x)
        values = {"code": code, "note": note, "balance_company": company if r["found"] else "",
                  "balance_date": cutoff.isoformat()}
        if new or not _str(table.cell(row, "company")):
            values["company"] = company
        values.update({c: p.balance.get(c, 0) if r["found"] else 0 for c in CURRENCIES})
        if prior:
            values["prior_date"] = prior.isoformat()
            values.update({f"prior_{c}": p.prior.get(c, 0) if r["found"] else 0 for c in CURRENCIES})
        values.update({n: getattr(p, n) for n in FILL_IF_BLANK if new or not _str(table.cell(row, n))})
        if not new:
            values.pop("code")
        diff = {n: v for n, v in values.items()
                if (new and v != "") or (not new and (table.cell(row, n) if n in NUMBERS else _str(table.cell(row, n))) != v)}
        if diff:
            diff["synced_at"] = now
            changed += not new
        cells.update({(row, table.columns[n]): v for n, v in diff.items()})
    return cells, {"added": added, "changed": changed, "total": len(records)}


def _tab(book) -> str:
    tabs = book.tabs()
    want = settings.get("GOOGLE_SHEET_TAB")
    if want and want not in tabs:
        raise sheets.SheetError(f'Google Sheet không có tab "{want}"')
    return want or next(iter(tabs))


def load() -> list[dict]:
    book = sheets.customer_sheet()
    return Table(book.read(_tab(book))).customers()


def _load_company(company: str, cutoff: date, prior: date | None):
    with ServiceLayer(company) as sl:
        return sl.load(cutoff, prior), sl.contact()


def sync(cutoff: date, prior: date | None) -> dict:
    """Đọc cả 3 công ty rồi mới ghi. Một công ty lỗi thì dừng, không ghi gì, để sheet không lẫn số dư cũ và mới."""
    with lock:
        with ThreadPoolExecutor(len(COMPANIES)) as pool:
            jobs = {c: pool.submit(_load_company, c, cutoff, prior) for c in COMPANIES}
            loaded = {c: job.result() for c, job in jobs.items()}
        by_company = {c: partners for c, (partners, _) in loaded.items()}
        book = sheets.customer_sheet()
        tab = _tab(book)
        table = Table(book.read(tab))  # đọc sheet sau SAP để khoảng hở giữa đọc và ghi ngắn nhất
        chosen = {code: company_code(table.cell(row, "company")) for code, row in table.index().items()}
        cells, result = plan(table, classify(by_company, chosen), cutoff, prior, f"{datetime.now():%Y-%m-%d %H:%M}")
        book.write(tab, cells)
        store.save_contacts({c: contact for c, (_, contact) in loaded.items() if contact})
    result["companies"] = {c: len(p) for c, p in by_company.items()}
    return result


def update(code: str, changes: dict) -> None:
    changes = {k: " ".join(str(v or "").split()) for k, v in changes.items() if k in EDITABLE}
    if "name" in changes and not changes["name"]:
        raise ValueError("Tên khách hàng không được để trống")
    if "company" in changes and changes["company"] not in COMPANIES:
        raise ValueError("Phân loại phải là IMV, GHA hoặc VHA")
    with lock:
        book = sheets.customer_sheet()
        tab = _tab(book)
        table = Table(book.read(tab))
        row = table.index().get(code.upper())
        if row is None:
            raise ValueError(f"Không còn khách hàng {code} trên sheet")
        cells = dict(table.missing_columns())
        cells.update({(row, table.columns[k]): v for k, v in changes.items() if _str(table.cell(row, k)) != v})
        book.write(tab, cells)
