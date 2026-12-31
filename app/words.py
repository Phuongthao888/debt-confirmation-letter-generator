"""Định dạng số tiền và đọc số tiền bằng chữ (tiếng Việt / tiếng Anh) cho VND, USD, EUR."""
from decimal import ROUND_HALF_UP, Decimal

CURRENCIES = ("VND", "USD", "EUR")

_VI = ["không", "một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]
_EN = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
       "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_EN_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def round_money(value, currency: str) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal(1) if currency == "VND" else Decimal("0.01"), ROUND_HALF_UP)


def format_money(value, currency: str, lang: str) -> str:
    text = f"{round_money(value, currency):,}"
    return text if lang == "en" else text.translate(str.maketrans(",.", ".,"))


def _vi_triple(n: int, full: bool) -> list[str]:
    """Đọc 3 chữ số. full: có nhóm lớn hơn đứng trước nên phải đọc đủ "không trăm"."""
    h, t, u = n // 100, n // 10 % 10, n % 10
    out = []
    if h or full:
        out += [_VI[h], "trăm"]
    if t == 0:
        if u:
            out += (["lẻ"] if out else []) + [_VI[u]]
        return out
    out += ["mười"] if t == 1 else [_VI[t], "mươi"]
    if u == 1 and t > 1:
        out.append("mốt")
    elif u == 5:
        out.append("lăm")
    elif u:
        out.append(_VI[u])
    return out


def int_to_vi(n: int) -> str:
    if n == 0:
        return _VI[0]
    if n >= 10 ** 9:
        head, rest = divmod(n, 10 ** 9)
        out = [int_to_vi(head), "tỷ"]
        leading = True
    else:
        rest, out, leading = n, [], False
    for size, unit in ((10 ** 6, "triệu"), (10 ** 3, "nghìn"), (1, "")):
        part, rest = divmod(rest, size)
        if part:
            out += _vi_triple(part, leading) + ([unit] if unit else [])
        leading = leading or bool(part)
    return " ".join(out)


def _en_triple(n: int) -> list[str]:
    out = []
    if n >= 100:
        out += [_EN[n // 100], "hundred"]
        n %= 100
        if n:
            out.append("and")
    if n >= 20:
        out.append(_EN_TENS[n // 10] + (f"-{_EN[n % 10]}" if n % 10 else ""))
    elif n:
        out.append(_EN[n])
    return out


def int_to_en(n: int) -> str:
    if n == 0:
        return _EN[0]
    out = []
    for size, unit in ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (10 ** 3, "thousand")):
        part, n = divmod(n, size)
        if part:
            out += _en_triple(part) + [unit]
    if n:
        out += (["and"] if out and n < 100 else []) + _en_triple(n)
    return " ".join(out)


def _one(value: Decimal, currency: str, lang: str) -> str:
    whole = int(value)
    cents = int((value - whole) * 100)
    if lang == "vi":
        unit, sub = {"VND": ("đồng", ""), "USD": ("đô la Mỹ", "xu"), "EUR": ("euro", "xu")}[currency]
        text = f"{int_to_vi(whole)} {unit}" + (f" và {int_to_vi(cents)} {sub}" if cents else "")
    else:
        unit = {"VND": "Vietnamese dong", "USD": "US dollar", "EUR": "euro"}[currency]
        plural = "s" if currency != "VND" and whole != 1 else ""
        text = f"{int_to_en(whole)} {unit}{plural}"
        if cents:
            text += f" and {int_to_en(cents)} cent" + ("s" if cents != 1 else "")
    return text[0].upper() + text[1:]


def amounts_in_words(amounts: dict, lang: str) -> str:
    """Nhiều loại tiền: đọc lần lượt, cách nhau bằng "; ". Tất cả bằng 0 thì đọc 0 đồng."""
    rounded = {c: round_money(amounts.get(c), c) for c in CURRENCIES}
    parts = [_one(v, c, lang) for c, v in rounded.items() if v]
    return "; ".join(parts) or _one(Decimal(0), "VND", lang)
