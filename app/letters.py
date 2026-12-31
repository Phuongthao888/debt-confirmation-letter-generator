"""Tạo thư xác nhận công nợ (.docx) từ file Word mẫu của kế toán.

Điền thẳng vào file mẫu gốc (không cần đặt mã thay thế): tìm đúng đoạn văn rồi thay phần ngày / số tiền, giữ nguyên
font và bố cục. Mẫu bị sửa khác cấu trúc -> báo TemplateError thay vì tạo ra thư sai.
"""
from __future__ import annotations

import copy
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import docx
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.words import CURRENCIES, amounts_in_words, format_money

TEMPLATE_DIR = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent)
FILE_PREFIX = "Thư xác nhận công nợ"
# Mã phân loại -> tên công ty ở cuối tên file (theo tên file mẫu của kế toán)
COMPANY_SUFFIX = {"IMV": "IMV", "GHA": "GHA", "VHA": "VH"}
LANGS = ("vi", "en")
MONTHS_EN = ("January February March April May June July August September October November December").split()

DATE_VI = r"ngày\s+\d{1,2}\s+tháng\s+\d{1,2}\s+năm\s+\d{4}"
DATE_EN = rf"\d{{1,2}} (?:{'|'.join(MONTHS_EN)}) \d{{4}}"
DATE_NUM = r"\d{2}/\d{2}/\d{4}"


class TemplateError(ValueError):
    pass


@dataclass
class Reply:
    """Nơi nhận thư phản hồi. Địa chỉ trống = địa chỉ đơn vị gửi thư in sẵn trong mẫu."""
    attention: str = "Phòng Kế toán"
    attention_en: str = "Accounting Department"
    phone: str = ""
    email: str = ""
    address: str = ""
    address_en: str = ""


@dataclass
class Letter:
    company: str
    lang: str
    number: str
    cutoff: date
    sent: date
    deadline: date
    name: str
    address: str = ""
    attention: str = ""
    amounts: dict = field(default_factory=dict)
    prior_date: date | None = None
    prior_amounts: dict = field(default_factory=dict)
    reply: Reply = field(default_factory=Reply)


def date_vi(d: date) -> str:
    return f"ngày {d.day:02d} tháng {d.month:02d} năm {d.year}"


def date_en(d: date) -> str:
    return f"{d.day} {MONTHS_EN[d.month - 1]} {d.year}"


def date_num(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def template_path(company: str, lang: str, folder: Path | None = None) -> Path:
    if company not in COMPANY_SUFFIX or lang not in LANGS:
        raise TemplateError(f"Không có mẫu thư cho {company} / {lang}")
    want = f"{FILE_PREFIX}_{COMPANY_SUFFIX[company]}{'_ENG' if lang == 'en' else ''}.docx"
    for path in (folder or TEMPLATE_DIR).glob("*.docx"):
        if unicodedata.normalize("NFC", path.name) == unicodedata.normalize("NFC", want):
            return path
    raise TemplateError(f"Thiếu file mẫu {want}")


def output_name(company: str, lang: str, code: str, name: str) -> str:
    """Tên file: ... _<mã> - <tên khách>_<công ty>[_ENG].docx, bỏ ký tự Windows không cho phép."""
    who = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", f"{code} - {name}")
    who = re.sub(r"\s+", " ", who).strip()[:90].strip(" .")
    return f"{FILE_PREFIX}_{who}_{COMPANY_SUFFIX[company]}{'_ENG' if lang == 'en' else ''}.docx"


# ---------------------------------------------------------------- thay chữ, giữ định dạng
def _norm(text: str) -> str:
    return text.replace("\xa0", " ")


def _replace(par: Paragraph, pattern: str, value: str) -> None:
    """Thay lần khớp đầu tiên của pattern. Chữ mới nhận định dạng của run chứa ký tự đầu bị thay."""
    runs = par.runs
    m = re.search(pattern, _norm("".join(r.text for r in runs)))
    if not m:
        raise TemplateError(f'File mẫu đã thay đổi: không thấy "{pattern}" trong đoạn "{par.text[:60]}"')
    start, end = m.span()
    pos, done = 0, False
    for run in runs:
        text = run.text
        a, b = max(start - pos, 0), min(end - pos, len(text))
        pos += len(text)
        if a >= len(text) or b <= a:
            continue
        run.text = text[:a] + ("" if done else value) + text[b:]
        done = True


def _append(par: Paragraph, value: str) -> None:
    if not value:
        return
    if not par.runs:
        raise TemplateError("File mẫu đã thay đổi: ô cần điền không có định dạng chữ")
    last = par.runs[-1]
    last.text = last.text.rstrip(" ") + " " + value


def _find(paragraphs, start: str) -> Paragraph:
    for par in paragraphs:
        if _norm(par.text).strip().startswith(start):
            return par
    raise TemplateError(f'File mẫu đã thay đổi: không thấy đoạn "{start}"')


def _find_table(doc, first_cell: str) -> Table:
    for table in doc.tables:
        if _norm(table.cell(0, 0).text).strip().startswith(first_cell):
            return table
    raise TemplateError(f'File mẫu đã thay đổi: không thấy bảng "{first_cell}"')


def _amount_cell(cell, text: str, like) -> None:
    par = cell.paragraphs[0]
    run = par.add_run(text)
    if like._r.rPr is not None:
        run._r.insert(0, copy.deepcopy(like._r.rPr))
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def _fill_balances(table: Table, letter: Letter) -> None:
    vi = letter.lang == "vi"
    header, row = table.rows[0], table.rows[1]
    if len(header.cells) != 4:
        raise TemplateError("File mẫu đã thay đổi: bảng số dư phải có 4 cột")
    for cell, currency in zip(header.cells[1:], CURRENCIES):
        if currency not in cell.text:
            raise TemplateError(f"File mẫu đã thay đổi: cột {currency} không đúng vị trí")

    prior = None
    if letter.prior_date:
        prior_tr = copy.deepcopy(row._tr)
        row._tr.addnext(prior_tr)
        prior = table.rows[2]

    if prior is None:
        for cell in header.cells[1:]:
            _replace(next(p for p in cell.paragraphs if re.search(DATE_NUM, p.text)), DATE_NUM, date_num(letter.cutoff))
    else:
        # Hai thời điểm: ngày chuyển từ tiêu đề cột sang từng dòng
        for cell in header.cells[1:]:
            par = next(p for p in cell.paragraphs if re.search(DATE_NUM, p.text))
            _replace(par, rf"(?:Tại|As at) {DATE_NUM}", "Số dư" if vi else "Balance")

    def fill(target, amounts: dict, day: date | None) -> None:
        cell = target.cells[0]
        label = "Số tiền chúng tôi phải thu Quý vị" if vi else "Amount receivable from your company"
        if day:
            _replace(_find(cell.paragraphs, label), re.escape(label),
                     f"{label} tại {date_num(day)}" if vi else f"{label} as at {date_num(day)}")
        words = "Bằng chữ:" if vi else "In words:"
        par = next((p for p in cell.paragraphs if words in _norm(p.text)), None)
        if par is None:
            raise TemplateError(f'File mẫu đã thay đổi: không thấy "{words}"')
        _replace(par, re.escape(words) + r"\s*\)", f"{words} {amounts_in_words(amounts, letter.lang)})")
        like = next(r for r in cell.paragraphs[0].runs if r.text.strip())
        for c, currency in zip(target.cells[1:], CURRENCIES):
            value = amounts.get(currency) or 0
            # Loại tiền không có số dư: để trống như mẫu. Không nợ loại nào: ghi 0 ở cột VND
            if value or (currency == "VND" and not any(amounts.get(x) for x in CURRENCIES)):
                _amount_cell(c, format_money(value, currency, letter.lang), like)

    fill(row, letter.amounts, letter.cutoff if prior is not None else None)
    if prior is not None:
        fill(prior, letter.prior_amounts, letter.prior_date)


def _autofit_window(doc, table: Table) -> None:
    """AutoFit to Window: bảng rộng đúng bằng vùng chữ, giữ tỉ lệ các cột. Mẫu tiếng Việt để bảng rộng 115%, tràn 2 lề."""
    section = doc.sections[0]
    width = (section.page_width - section.left_margin - section.right_margin) // 635  # EMU -> 1/20 pt
    props = table._tbl.tblPr
    for tag in ("w:tblInd", "w:jc"):
        for el in props.findall(qn(tag)):
            props.remove(el)
    size = props.find(qn("w:tblW"))
    size.set(qn("w:type"), "pct")
    size.set(qn("w:w"), "5000")
    cols = table._tbl.tblGrid.gridCol_lst
    old = [int(c.w) for c in cols]
    new = [round(w * width / sum(old)) for w in old]
    for col, w in zip(cols, new):
        col.w = w * 635
    for row in table.rows:
        for cell, w in zip(row.cells, new):
            cell.width = w * 635


def _keep_confirmation_together(doc, confirm_start: str) -> None:
    """Giữ nguyên khổ giấy, lề, font của mẫu. Thư dài hơn 1 trang thì phần khách ký xác nhận sang trang 2 nguyên khối,
    không bị cắt đôi."""
    body = doc.paragraphs
    last = body[-1]
    if not last.text.strip():  # đoạn trống cuối mẫu tiếng Việt: đủ để đẩy ra 1 trang trắng
        last.paragraph_format.space_before = last.paragraph_format.space_after = Pt(0)
        last.paragraph_format.line_spacing = Pt(1)
    start = _find(body, confirm_start)
    tail = [p for p in start._p.itersiblings() if p.tag == start._p.tag]
    for p in [start._p] + tail[:-1]:
        Paragraph(p, start._parent).paragraph_format.keep_with_next = True
    for tbl in (t for t in start._p.itersiblings() if t.tag.endswith("}tbl")):
        for row in Table(tbl, start._parent).rows:
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))


def build(letter: Letter, folder: Path | None = None):
    doc = docx.Document(str(template_path(letter.company, letter.lang, folder)))
    contact = " – ".join(x for x in (letter.reply.phone.strip(), letter.reply.email.strip()) if x)
    body = doc.paragraphs
    if letter.lang == "vi":
        _replace(_find(body, "Số:"), r"\d+/\d{4}/TXN", letter.number)
        _replace(_find(body, "Thành phố Hồ Chí Minh,"), DATE_VI, date_vi(letter.sent))
        _replace(_find(body, "Số dư tại ngày"), DATE_VI, date_vi(letter.cutoff))
        _replace(_find(body, "Để phục vụ việc khóa sổ"), DATE_VI, date_vi(letter.cutoff))
        _replace(_find(body, "Kính đề nghị Quý vị ký"), DATE_VI, date_vi(letter.deadline))
        to = _find_table(doc, "Kính gửi")
        reply = next((t for t in doc.tables if len(t.rows) == 4 and _norm(t.cell(3, 0).text).strip() == "Liên hệ"), None)
        if reply is None:
            raise TemplateError("File mẫu đã thay đổi: không thấy bảng nơi nhận phản hồi")
        if letter.reply.address:
            _replace(reply.cell(1, 1).paragraphs[0], r"(?<=:).*", f" {letter.reply.address}")
        _replace(reply.cell(2, 1).paragraphs[0], r"(?<=:).*", f" {letter.reply.attention}")
        _append(reply.cell(3, 1).paragraphs[0], contact)
        balances = _find_table(doc, "Nội dung")
    else:
        _replace(_find(body, "Ref. No.:"), r"\d+/\d{4}/TXN", letter.number)
        _replace(_find(body, "Ho Chi Minh City,"), DATE_EN, date_en(letter.sent))
        _replace(_find(body, "Balance as at"), DATE_EN, date_en(letter.cutoff))
        _replace(_find(body, "For the purpose of closing"), DATE_EN, date_en(letter.cutoff))
        please = _find(body, "Please sign the confirmation")
        _replace(please, DATE_EN, date_en(letter.deadline))
        to = _find_table(doc, "To")
        after = body[next(i for i, p in enumerate(body) if p._p is please._p) + 1:]
        if letter.reply.address or letter.reply.address_en:
            _replace(_find(after, "Address:"), r"(?<=Address:).*", f" {letter.reply.address_en or letter.reply.address}")
        _replace(_find(after, "Attention:"), r"(?<=Attention:).*", f" {letter.reply.attention_en}")
        _append(_find(after, "Contact:"), contact)
        balances = _find_table(doc, "Description")
    for i, value in enumerate((letter.name, letter.address, letter.attention)):
        _append(to.cell(i, 1).paragraphs[0], value)
    _fill_balances(balances, letter)
    _autofit_window(doc, balances)
    _keep_confirmation_together(doc, "Phần xác nhận của Công ty" if letter.lang == "vi" else "CONFIRMATION BY THE COMPANY")
    return doc
