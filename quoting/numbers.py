"""Find the numbers in a few words of Chinese or English.

The AI reads the message, but code checks each figure: the number must appear
in the words the AI says it came from. If this module cannot find it, the agent
asks a person instead of trusting the figure.
"""

import re
from datetime import date
from decimal import Decimal

ZH_DIGIT = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"兩": 2, "〇": 0}
ZH_UNIT = {"十": 10, "百": 100, "千": 1000}
MULTIPLIER = {"k": 1000, "千": 1000, "萬": 10000, "百": 100, "打": 12, "dozen": 12}
D = "零〇一二兩三四五六七八九"
N = D + "十百千萬"

MONEY = re.compile(rf"(\d+|[{N}]+)\s*[塊元]\s*(半|[{D}\d])(?:毛)?([{D}\d])?(?![\d,十百千萬])")
ARABIC = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k(?![a-z])|千|萬|百|打|dozen)?", re.I)
CHINESE = re.compile(rf"([{N}]+)(?:點([{D}]+))?")


def _digit(c: str) -> int:
    return ZH_DIGIT[c] if c in ZH_DIGIT else int(c)


def _chinese_int(s: str) -> int:
    total = section = digit = 0
    last_unit = 1
    for c in s:
        if c in ZH_DIGIT:
            digit = ZH_DIGIT[c]
        elif c == "萬":
            total = (total + section + digit) * 10000
            section = digit = 0
            last_unit = 10000
        else:
            section += (digit or 1) * ZH_UNIT[c]
            digit = 0
            last_unit = ZH_UNIT[c]
    # 兩千五 means 2,500, but 兩千零五 means 2,005.
    if digit and last_unit >= 100 and not (len(s) > 1 and s[-2] in "零〇"):
        digit *= last_unit // 10
    return total + section + digit


def _int(s: str) -> int:
    return int(s) if s.isdigit() else _chinese_int(s)


def numbers_in(text: str) -> set[Decimal]:
    """Every number written in the text. A longer match hides its parts: 3塊9 gives 3.9 only."""
    return {value for _, _, value in number_spans(text)}


def number_spans(text: str) -> list[tuple[int, int, Decimal]]:
    """The same numbers with their places, in order: (start, end, value)."""
    found: list[tuple[int, int, Decimal]] = []

    def keep(m: re.Match, value: Decimal) -> str:
        found.append((m.start(), m.start() + len(m[0].rstrip(" ,\n\t")), value))
        return " " * len(m[0])  # same length, so later places stay right

    def money(m: re.Match) -> str:
        cents = "5" if m[2] == "半" else f"{_digit(m[2])}{_digit(m[3]) if m[3] else ''}"
        return keep(m, Decimal(f"{_int(m[1])}.{cents}"))

    def arabic(m: re.Match) -> str:
        value = Decimal(m[1].replace(",", ""))
        return keep(m, value * MULTIPLIER[m[2].lower()] if m[2] else value)

    def chinese(m: re.Match) -> str:
        value = Decimal(_chinese_int(m[1]))
        if m[2]:
            value += Decimal("0." + "".join(str(_digit(c)) for c in m[2]))
        return keep(m, value)

    rest = MONEY.sub(money, text)
    rest = re.sub(r"[一1]\s*(?=[個支組盒件])", lambda m: " " * len(m[0]), rest)  # "一個" in "一個四塊" means "each"
    rest = ARABIC.sub(arabic, rest)
    CHINESE.sub(chinese, rest)
    return sorted(found)


ENGLISH = {w: str(i) for i, w in enumerate("a one two three four five six seven eight nine ten".split()) if i} | {"a": "1"}


def days_in(text: str) -> set[Decimal]:
    """Lengths of time in days: 兩個禮拜 gives 14."""
    lower = text.lower()
    factor = 7 if re.search("禮拜|星期|週|周|week", lower) else 30 if re.search("月|month", lower) else 1
    counted = re.sub("個(?=禮拜|星期|月)", "", lower)
    counted = re.sub(rf"\b({'|'.join(ENGLISH)}) (?=day|week|month)", lambda m: ENGLISH[m[1]] + " ", counted)
    return {n * factor for n in numbers_in(counted)}


def date_in(text: str, today: date) -> date | None:
    """A full end date, such as 2027/1/31 or 明年1/31. Anything less exact gives None."""
    m = re.search(r"(20\d\d|今年|明年)\s*[/.年-]?\s*(\d{1,2})\s*[/.月-]\s*(\d{1,2})(?!\d)", text)
    if not m:
        return None
    year = {"今年": today.year, "明年": today.year + 1}.get(m[1]) or int(m[1])
    try:
        return date(year, int(m[2]), int(m[3]))
    except ValueError:
        return None


def with_digits(text: str) -> str:
    """Write longer Chinese numbers with digits: 七百五 becomes 750."""
    return re.sub(rf"[{D}][{N}]*[百千萬][{N}]*", lambda m: str(_chinese_int(m[0])), text)
