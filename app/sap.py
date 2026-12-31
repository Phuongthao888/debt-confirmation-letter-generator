"""Đọc khách hàng và số dư phải thu từ SAP Business One (Service Layer).

Số dư tại ngày chốt = tổng Nợ - Có của các bút toán (JDT1) có ngày hạch toán <= ngày chốt, nên chọn ngày chốt trong quá
khứ vẫn đúng (khác với CurrentAccountBalance của SAP, chỉ là số dư hiện tại).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

import requests

from app.config import settings

log = logging.getLogger("debtletter")
LOCAL = "VND"
QUERY_CODE = "IMV_DebtLetter_Balance"
# Service Layer chỉ chạy SQL đã lưu: app tạo truy vấn chỉ đọc này trên SAP ở lần đồng bộ đầu tiên
QUERY_SQL = (
    'SELECT T0."ShortName", T0."FCCurrency", SUM(T0."Debit") AS "Debit", SUM(T0."Credit") AS "Credit", '
    'SUM(T0."FCDebit") AS "FCDebit", SUM(T0."FCCredit") AS "FCCredit" '
    'FROM JDT1 T0 INNER JOIN OCRD T1 ON T0."ShortName" = T1."CardCode" '
    'WHERE T1."CardType" = \'C\' AND T0."RefDate" <= :asOf GROUP BY T0."ShortName", T0."FCCurrency"')
BP_FIELDS = ("CardCode,CardName,CardForeignName,FederalTaxID,Address,Phone1,Phone2,Cellular,EmailAddress,ContactPerson,"
             "Currency,Valid,Frozen,BilltoDefault,BPAddresses")


class SAPError(RuntimeError):
    pass


@dataclass
class Partner:
    code: str
    name: str = ""
    name_en: str = ""
    tax_code: str = ""
    address: str = ""
    attention: str = ""
    phone: str = ""
    email: str = ""
    currency: str = LOCAL
    active: bool = True
    balance: dict = field(default_factory=dict)
    prior: dict = field(default_factory=dict)


def _text(value) -> str:
    return " ".join(str(value or "").split())


def parse_partner(row: dict) -> Partner:
    bill_to = [a for a in row.get("BPAddresses") or [] if a.get("AddressType") == "bo_BillTo"]
    default = _text(row.get("BilltoDefault"))
    addr = next((a for a in bill_to if _text(a.get("AddressName")) == default), bill_to[0] if bill_to else {})
    return Partner(
        code=_text(row.get("CardCode")), name=_text(row.get("CardName")), name_en=_text(row.get("CardForeignName")),
        tax_code=_text(row.get("FederalTaxID")),
        address=_text(addr.get("Street")) or _text(addr.get("U_BPAddress")) or _text(row.get("Address")),
        attention=_text(row.get("ContactPerson")),
        phone=_text(row.get("Phone1")) or _text(row.get("Phone2")) or _text(row.get("Cellular")),
        email=_text(row.get("EmailAddress")), currency=_text(row.get("Currency")).upper() or LOCAL,
        active=row.get("Valid") != "tNO" and row.get("Frozen") != "tYES")


def balances(partner_currency: str, rows: list[dict]) -> dict[str, float]:
    """Số dư theo nguyên tệ. Khách một loại tiền: chỉ lấy đúng loại tiền đó (chênh lệch tỷ giá bằng VND của khách ngoại
    tệ không phải là nợ VND). Khách nhiều loại tiền ("##"): tách theo loại tiền của từng bút toán."""
    out: dict[str, float] = {}
    for row in rows:
        fc = _text(row.get("FCCurrency")).upper()
        local = float(row.get("Debit") or 0) - float(row.get("Credit") or 0)
        foreign = float(row.get("FCDebit") or 0) - float(row.get("FCCredit") or 0)
        if partner_currency == LOCAL:
            currency, amount = LOCAL, local
        elif not fc or fc == LOCAL:
            if partner_currency != "##":
                continue
            currency, amount = LOCAL, local
        else:
            if partner_currency not in ("##", fc):
                continue
            currency, amount = fc, foreign
        out[currency] = out.get(currency, 0) + amount
    rounded = {c: round(v, 0 if c == LOCAL else 2) for c, v in out.items()}
    return {c: v for c, v in rounded.items() if v}


class ServiceLayer:
    """`with ServiceLayer("GHA") as sl:` phiên đăng nhập SAP của 1 công ty."""

    def __init__(self, company: str):
        self.company = company
        base = settings.get("SAP_SL_URL").strip().rstrip("/")
        self.base = base if "/b1s/" in base else base + "/b1s/v1"
        self.db, self.user, self.password = settings.sap_login(company)
        verify = settings.get("SAP_SSL_VERIFY", "1")
        self.http = requests.Session()
        self.http.verify = {"0": False, "1": True}.get(verify, verify)
        if verify == "0":
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        self.timeout = int(settings.get("SAP_TIMEOUT", "120"))

    def _call(self, method: str, path: str, ok=(200, 201, 204), **kw):
        try:
            res = self.http.request(method, f"{self.base}/{path}", timeout=self.timeout, **kw)
        except requests.exceptions.SSLError:
            raise SAPError("Chứng chỉ bảo mật của SAP không hợp lệ. Nếu SAP dùng chứng chỉ nội bộ, IT đặt "
                           "SAP_SSL_VERIFY=0 trong file cấu hình.") from None
        except requests.exceptions.Timeout:
            raise SAPError(f"SAP {self.company} không phản hồi sau {self.timeout} giây") from None
        except requests.exceptions.RequestException:
            raise SAPError(f"Không kết nối được SAP {self.company}. Kiểm tra mạng nội bộ / VPN.") from None
        if res.status_code not in ok:
            try:
                message = res.json()["error"]["message"]
                message = message.get("value") if isinstance(message, dict) else message
            except (ValueError, KeyError, TypeError):
                message = res.text[:200]
            raise SAPError(f"SAP {self.company} báo lỗi (HTTP {res.status_code}): {message}")
        return res

    def __enter__(self):
        self._call("POST", "Login", json={"CompanyDB": self.db, "UserName": self.user, "Password": self.password})
        return self

    def __exit__(self, *exc):
        try:
            self._call("POST", "Logout")
        except SAPError:
            pass
        self.http.close()

    def _pages(self, method: str, path: str, size: int, **kw) -> list[dict]:
        rows = []
        while path:
            data = self._call(method, path, headers={"Prefer": f"odata.maxpagesize={size}"}, **kw).json()
            rows += data.get("value", [])
            path = data.get("odata.nextLink") or data.get("@odata.nextLink") or ""
            path = path.split("/b1s/v1/")[-1].split("/b1s/v2/")[-1].lstrip("/")
            method, kw = "GET", {}  # link trang sau đã kèm sẵn điều kiện
        return rows

    def customers(self) -> list[Partner]:
        rows = self._pages("GET", "BusinessPartners", 500,
                           params={"$select": BP_FIELDS, "$filter": "CardType eq 'cCustomer'"})
        return [p for p in map(parse_partner, rows) if p.code]

    def contact(self) -> dict[str, str] | None:
        """Điện thoại, email của chính công ty (Company Details trên SAP). Không đọc được thì None: thông tin phụ, không
        làm hỏng cả lần đồng bộ."""
        try:
            data = self._call("POST", "CompanyService_GetAdminInfo").json()
        except (SAPError, ValueError) as exc:
            log.warning("Không đọc được thông tin công ty %s: %s", self.company, exc)
            return None
        return {"phone": _text(data.get("PhoneNumber1")) or _text(data.get("PhoneNumber2")), "email": _text(data.get("EMail"))}

    def _ensure_query(self) -> None:
        res = self._call("GET", f"SQLQueries('{QUERY_CODE}')", ok=(200, 404))
        if res.status_code == 404:
            self._call("POST", "SQLQueries", json={"SqlCode": QUERY_CODE, "SqlName": QUERY_CODE, "SqlText": QUERY_SQL})
        elif (res.json().get("SqlText") or "").strip() != QUERY_SQL:
            self._call("PATCH", f"SQLQueries('{QUERY_CODE}')", json={"SqlText": QUERY_SQL})

    def balance_rows(self, as_of: date) -> dict[str, list[dict]]:
        rows = self._pages("POST", f"SQLQueries('{QUERY_CODE}')/List", 5000,
                           json={"ParamList": f"asOf='{as_of:%Y%m%d}'"})
        out: dict[str, list[dict]] = {}
        for row in rows:
            out.setdefault(_text(row.get("ShortName")), []).append(row)
        return out

    def load(self, cutoff: date, prior: date | None) -> dict[str, Partner]:
        partners = {p.code: p for p in self.customers()}
        self._ensure_query()
        for day, attr in ((cutoff, "balance"), (prior, "prior")):
            if day:
                rows = self.balance_rows(day)
                for code, partner in partners.items():
                    setattr(partner, attr, balances(partner.currency, rows.get(code, [])))
        return partners
