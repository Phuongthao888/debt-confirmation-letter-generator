"""Google Sheets và SAP giả lập trong bộ nhớ (dùng cho test và tests/demo.py)."""
from app import sap, sheets


class FakeBook:
    def __init__(self, tabs=None):
        self.data = tabs or {}

    def tabs(self):
        return {t: {} for t in self.data}

    def has_tab(self, tab):
        return tab in self.data

    def first_tab(self):
        return next(iter(self.data))

    def read(self, tab):
        return [list(r) for r in self.data[tab]]

    def write(self, tab, cells):
        rows = self.data[tab]
        for (r, c), v in cells.items():
            while len(rows) <= r:
                rows.append([])
            while len(rows[r]) <= c:
                rows[r].append("")
            rows[r][c] = v

    def append(self, tab, rows):
        self.data[tab] += [list(r) for r in rows]

    def ensure_tab(self, tab, header):
        self.data.setdefault(tab, [list(header)])


def bp(code, name, currency="VND", **kw):
    return {"CardCode": code, "CardName": name, "Currency": currency, "Valid": "tYES", "Frozen": "tNO",
            "BPAddresses": [{"AddressType": "bo_BillTo", "AddressName": "B", "Street": f"Số 1 đường {code}"}], **kw}


def line(code, debit=0, credit=0, fc=None, fc_debit=0, fc_credit=0):
    return {"ShortName": code, "FCCurrency": fc, "Debit": debit, "Credit": credit, "FCDebit": fc_debit,
            "FCCredit": fc_credit}


class Response:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.text = body, status, str(body)

    def json(self):
        return self.body


class FakeSAP:
    """data = {công ty: (danh sách BP, danh sách dòng số dư)}; mỗi trang 2 dòng để kiểm tra phân trang."""

    def __init__(self, data):
        self.data, self.calls, self.down = data, [], set()

    def request(self, sl, method, path, ok=(200, 201, 204), **kw):
        self.calls.append((sl.company, method, path, kw))
        if sl.company in self.down:
            raise sap.SAPError(f"Không kết nối được SAP {sl.company}")
        partners, rows = self.data[sl.company]
        if path == "CompanyService_GetAdminInfo":
            if sl.company == "VHA":
                raise sap.SAPError("không có quyền")
            return Response({"PhoneNumber1": f"028 {sl.company}", "EMail": f"{sl.company.lower()}@example.com"})
        if path.startswith("SQLQueries('") and method == "GET" and "/List" not in path:
            return Response({}, 404)
        source = partners if path.startswith("BusinessPartners") else rows if "/List" in path else None
        if source is None:
            return Response({})
        base, _, skip = path.partition("?$skip=")
        start = int(skip or 0)
        body = {"value": source[start:start + 2]}
        if start + 2 < len(source):
            body["odata.nextLink"] = f"/b1s/v1/{base}?$skip={start + 2}"
        return Response(body)


def install(set_attr, sap_data, customers=None, system=None):
    """set_attr = monkeypatch.setattr hoặc setattr."""
    from app import store
    from app.config import settings
    fake = FakeSAP(sap_data)
    book, sysbook = FakeBook(customers if customers is not None else {"KH": []}), FakeBook(system or {})
    set_attr(sap.ServiceLayer, "_call", lambda self, *a, **kw: fake.request(self, *a, **kw))
    set_attr(sheets, "customer_sheet", lambda: book)
    set_attr(sheets, "system_sheet", lambda: sysbook)
    set_attr(settings, "error", "")
    set_attr(settings, "env", {"SAP_SL_URL": "https://sap", "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "admin-pass"})
    store.clear_cache()
    return fake, book, sysbook
