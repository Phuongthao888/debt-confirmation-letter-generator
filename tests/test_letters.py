from datetime import date

import docx
import pytest
from lxml import etree

from app import letters, words
from app.letters import Letter, Reply


@pytest.mark.parametrize("n,text", [
    (0, "không"), (5, "năm"), (10, "mười"), (15, "mười lăm"), (21, "hai mươi mốt"), (25, "hai mươi lăm"),
    (105, "một trăm lẻ năm"), (1005, "một nghìn không trăm lẻ năm"), (1_000_000, "một triệu"),
    (1_234_567, "một triệu hai trăm ba mươi bốn nghìn năm trăm sáu mươi bảy"),
    (2_000_000_015, "hai tỷ không trăm mười lăm"), (1_000_001_000, "một tỷ không trăm lẻ một nghìn"),
])
def test_vi_words(n, text):
    assert words.int_to_vi(n) == text


@pytest.mark.parametrize("n,text", [
    (0, "zero"), (21, "twenty-one"), (105, "one hundred and five"), (1005, "one thousand and five"),
    (1_234_567, "one million two hundred and thirty-four thousand five hundred and sixty-seven"),
])
def test_en_words(n, text):
    assert words.int_to_en(n) == text


def test_amounts():
    assert words.format_money(1234567.4, "VND", "vi") == "1.234.567"
    assert words.format_money(1234.5, "USD", "vi") == "1.234,50"
    assert words.format_money(1234.5, "USD", "en") == "1,234.50"
    assert words.amounts_in_words({"USD": 10.05}, "vi") == "Mười đô la Mỹ và năm xu"
    assert words.amounts_in_words({"VND": 1000, "EUR": 1}, "en") == "One thousand Vietnamese dong; One euro"
    assert words.amounts_in_words({}, "vi") == "Không đồng"


def text_of(doc):
    cells = [c.text for t in doc.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in doc.paragraphs] + cells).replace("\xa0", " ")


def make(company, lang, **kw):
    base = dict(company=company, lang=lang, number="007/2027/TXN", cutoff=date(2027, 6, 30), sent=date(2027, 7, 2),
                deadline=date(2027, 7, 16), name="Khách A", address="1 Lê Lợi", attention="Chị B",
                amounts={"VND": 1500000, "USD": 20.5}, reply=Reply(phone="028 1234", email="kt@example.com"))
    return letters.build(Letter(**{**base, **kw}))


@pytest.mark.parametrize("company", ["IMV", "GHA", "VHA"])
@pytest.mark.parametrize("lang", ["vi", "en"])
@pytest.mark.parametrize("prior", [None, date(2026, 12, 31)])
def test_every_template_is_filled(company, lang, prior):
    text = text_of(make(company, lang, prior_date=prior, prior_amounts={"EUR": 9}))
    for want in ("007/2027/TXN", "Khách A", "1 Lê Lợi", "Chị B", "028 1234 – kt@example.com", "30/06/2027"):
        assert want in text
    if lang == "vi":
        assert "ngày 02 tháng 07 năm 2027" in text and "trước ngày 16 tháng 07 năm 2027" in text
        assert text.count("ngày 30 tháng 06 năm 2027") == 2
        assert "1.500.000" in text and "20,50" in text and "Một triệu năm trăm nghìn đồng" in text
    else:
        assert "2 July 2027" in text and "by 16 July 2027" in text and text.count("30 June 2027") == 2
        assert "1,500,000" in text and "20.50" in text
    # Không còn sót ngày / số thư in sẵn trong mẫu
    assert "001/2026" not in text and "15 tháng 01" not in text and "15 January" not in text
    assert ("2026" in text) == bool(prior)


@pytest.mark.parametrize("company", ["IMV", "GHA", "VHA"])
@pytest.mark.parametrize("lang", ["vi", "en"])
def test_layout_is_untouched(company, lang):
    """Ngoài chữ được điền, định dạng phải y hệt mẫu: khổ giấy, lề, kiểu đoạn, bảng, font từng đoạn chữ."""
    def shape(doc):
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        out = []
        for el in doc.element.body.iter(f"{w}sectPr", f"{w}tblPr", f"{w}tblGrid", f"{w}rPr", f"{w}ind", f"{w}tcW", f"{w}trHeight"):
            inside = el.getparent()
            table = next(iter(el.iterancestors(f"{w}tbl")), None)
            if table is not None and "USD" in "".join(table.itertext()) and el.tag != f"{w}rPr":
                continue  # bảng số dư được chỉnh vừa vùng chữ, xem test_balance_table_fits_page
            if el.tag == f"{w}rPr" and inside.tag != f"{w}r":
                continue
            cell = next(iter(el.iterancestors(f"{w}tc")), None)
            if cell is not None and any(x in "".join(cell.itertext()) for x in ("1.500.000", "1,500,000", "20,50", "20.50")) and el.tag == f"{w}rPr":
                continue  # ô số tiền: trống trong mẫu
            out.append(etree.tostring(el))
        return out
    template = docx.Document(str(letters.template_path(company, lang)))
    assert shape(make(company, lang)) == shape(template)


@pytest.mark.parametrize("company", ["IMV", "GHA", "VHA"])
@pytest.mark.parametrize("lang", ["vi", "en"])
@pytest.mark.parametrize("prior", [None, date(2026, 12, 31)])
def test_balance_table_fits_page(company, lang, prior):
    doc = make(company, lang, prior_date=prior)
    table = next(t for t in doc.tables if len(t.columns) == 4)
    s = doc.sections[0]
    text_width = s.page_width - s.left_margin - s.right_margin
    assert abs(sum(c.width for c in table.columns) - text_width) < 5000
    for row in table.rows:
        assert abs(sum(c.width for c in row.cells) - text_width) < 5000
    assert b"tblInd" not in etree.tostring(table._tbl.tblPr)


def test_reply_address_override():
    reply = Reply(address="Kho Long An", address_en="Long An warehouse", attention="Phòng Pháp chế", attention_en="Legal")
    assert ": Kho Long An" in text_of(make("GHA", "vi", reply=reply))
    en = text_of(make("GHA", "en", reply=reply))
    assert "Address: Long An warehouse" in en and "Attention: Legal" in en
    assert en.count("87 Hoang Van Thai") == 1  # địa chỉ ở đầu thư giữ nguyên


def test_output_name():
    assert letters.output_name("VHA", "en", "K1", 'A/B: "C"') == "Thư xác nhận công nợ_K1 - A B C_VH_ENG.docx"
    assert letters.output_name("GHA", "vi", "K1", "Công ty X.").endswith("Công ty X_GHA.docx")
