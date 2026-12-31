"""Google Sheets REST API bằng Service Account."""
from __future__ import annotations

from urllib.parse import quote

import requests
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials

from app.config import settings, sheet_id

API = "https://sheets.googleapis.com/v4/spreadsheets"


class SheetError(RuntimeError):
    pass


def column_letter(index: int) -> str:
    """0 -> A, 26 -> AA"""
    out, index = "", index + 1
    while index:
        index, r = divmod(index - 1, 26)
        out = chr(65 + r) + out
    return out


class Spreadsheet:
    def __init__(self, env_key: str):
        self.id = sheet_id(settings.get(env_key))
        self.email = (settings.account or {}).get("client_email", "")
        creds = Credentials.from_service_account_info(settings.account,
                                                      scopes=["https://www.googleapis.com/auth/spreadsheets"])
        self.http = AuthorizedSession(creds)

    def _call(self, method: str, path: str, **kw) -> dict:
        try:
            res = self.http.request(method, f"{API}/{self.id}{path}", timeout=60, **kw)
        except (requests.exceptions.RequestException, GoogleAuthError):
            raise SheetError("Không kết nối được Google Sheets. Kiểm tra mạng Internet.") from None
        if res.status_code in (403, 404):
            raise SheetError(f"Không mở được Google Sheet. Kiểm tra link và chia sẻ quyền Editor cho {self.email}")
        if res.status_code >= 400:
            try:
                message = res.json()["error"]["message"]
            except (ValueError, KeyError):
                message = res.text[:200]
            raise SheetError(f"Google Sheets báo lỗi ({res.status_code}): {message}")
        return res.json()

    def tabs(self) -> dict[str, dict]:
        data = self._call("GET", "", params={"fields": "sheets.properties"})
        return {s["properties"]["title"]: s["properties"] for s in data["sheets"]}

    def read(self, tab: str) -> list[list]:
        name = quote("'" + tab.replace("'", "''") + "'", safe="")
        return self._call("GET", f"/values/{name}", params={
            "valueRenderOption": "UNFORMATTED_VALUE", "dateTimeRenderOption": "FORMATTED_STRING"}).get("values", [])

    def write(self, tab: str, cells: dict[tuple[int, int], object]) -> None:
        """Ghi từng ô (dòng, cột tính từ 0), gom các ô liền nhau trong 1 cột. RAW: chữ bắt đầu bằng "=" không thành công thức."""
        if not cells:
            return
        props = self.tabs()[tab]
        grid = props["gridProperties"]
        grow = [{"appendDimension": {"sheetId": props["sheetId"], "dimension": dim, "length": need - grid[key]}}
                for dim, key, need in (("ROWS", "rowCount", max(r for r, _ in cells) + 1),
                                       ("COLUMNS", "columnCount", max(c for _, c in cells) + 1)) if need > grid[key]]
        if grow:
            self._call("POST", ":batchUpdate", json={"requests": grow})
        name = "'" + tab.replace("'", "''") + "'"
        data, run = [], None
        for (row, col), value in sorted(cells.items(), key=lambda x: (x[0][1], x[0][0])):
            if run and run["col"] == col and run["next"] == row:
                run["values"].append([value])
                run["next"] += 1
                continue
            run = {"col": col, "next": row + 1, "values": [[value]]}
            data.append((f"{name}!{column_letter(col)}{row + 1}", run))
        self._call("POST", "/values:batchUpdate", json={
            "valueInputOption": "RAW", "data": [{"range": a1, "values": r["values"]} for a1, r in data]})

    def append(self, tab: str, rows: list[list]) -> None:
        name = quote("'" + tab.replace("'", "''") + "'!A1", safe="")
        self._call("POST", f"/values/{name}:append",
                   params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}, json={"values": rows})

    def ensure_tab(self, tab: str, header: list[str]) -> None:
        if tab not in self.tabs():
            self._call("POST", ":batchUpdate", json={"requests": [{"addSheet": {"properties": {"title": tab}}}]})
            self.write(tab, {(0, i): h for i, h in enumerate(header)})


def customer_sheet() -> Spreadsheet:
    return Spreadsheet("GOOGLE_SHEET_ID")


def system_sheet() -> Spreadsheet:
    return Spreadsheet("GOOGLE_SYSTEM_SHEET_ID")
