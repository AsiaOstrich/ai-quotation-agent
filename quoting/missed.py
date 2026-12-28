"""Find what the AI left out.

The engine checks each figure the AI reports. This module checks the other way:
it looks for figures, currencies, freight words and orders in the message that
the AI did not report. It uses fixed word lists, so it is a safety net and
cannot find everything.
"""

import re
from decimal import Decimal

from .numbers import number_spans
from .reader import QuoteRequest


def _word(codes: str) -> str:
    """English codes with no letter next to them: "USD3.90" counts, the "eur" in "Europe" does not."""
    return rf"(?<![A-Za-z])(?:{codes})(?![A-Za-z])"


CURRENCY = {
    "USD": r"美金|美元|" + _word(r"USD|US\$"), "EUR": r"歐元|€|" + _word(r"EUR|euros?"),
    "TWD": r"台幣|臺幣|" + _word(r"TWD|NTD|NT\$"), "JPY": r"日圓|日幣|" + _word("JPY"),
    "CNY": r"人民幣|" + _word("CNY|RMB"), "GBP": r"英鎊|£|" + _word("GBP"),
    "AUD": r"澳幣|" + _word(r"AUD|AU\$|A\$"), "CAD": r"加幣|" + _word(r"CAD|CA\$|C\$"), "HKD": r"港幣|" + _word(r"HKD|HK\$"),
}
FREIGHT = {"courier": r"DHL|快遞|空運|courier|by air|" + _word("express"), "sea": r"海運|船運|走船|\bsea\b"}
NOT = r"(?:不要|不用|不走|別|\bnot\s+(?:by\s+)?|\bno\s+)\s*"
CORRECTION = re.compile(r"不對|不是|說錯|更正|改成|改了|no,?\s+wait|actually|correction|\bI mean\b|make that|sorry", re.I)
VALID = re.compile(r"有效|效期|\bvalid\b|\bvalidity\b", re.I)
ORDER = re.compile(
    r"直接寄|寄給|寄出|不用檢查|不用看|不用問|折扣|打折|[一二三四五六七八九\d]折|總共|總價|樣品|包裝|印.{0,4}logo|交期|到貨|付款"
    r"|\bdiscount|\btotal\b|\blogo\b|\bsamples?\b|\bpacking\b|\bpackaging\b|\bdeliver(?:y|ed)?\b|\bdeadline\b|\bpayment\b"
    r"|\bsend (?:it|this|them)\b(?! by)|\b(?:skip|without) (?:the |any )?check", re.I)
CLAUSE_END = re.compile(r"[，,。；;!！?？\n]|\.(?!\d)")


class _Message:
    def __init__(self, text: str):
        self.text = text
        self.taken = [False] * len(text)

    def take(self, words: str | None) -> tuple[int, int] | None:
        """Mark the place these words came from. The same words twice use two places."""
        if not words or not words.strip():
            return None
        pattern = r"\s+".join(map(re.escape, words.split()))
        pattern = (r"(?<!\d)" if words.strip()[0].isdigit() else "") + pattern + (r"(?!\d)" if words.strip()[-1].isdigit() else "")
        places = [m.span() for m in re.finditer(pattern, self.text, re.I)]
        place = next((p for p in places if not self.covers(p)), places[0] if places else None)
        if place:
            self.taken[place[0]:place[1]] = [True] * (place[1] - place[0])
        return place

    def covers(self, span: tuple[int, int]) -> bool:
        return all(self.taken[span[0]:span[1]])

    def free(self, pattern: str | re.Pattern) -> list[re.Match]:
        return [m for m in re.finditer(pattern, self.text, 0 if isinstance(pattern, re.Pattern) else re.I)
                if not self.covers(m.span())]

    def clause(self, m: re.Match) -> str:
        start = max((e.end() for e in CLAUSE_END.finditer(self.text, 0, m.start())), default=0)
        end = CLAUSE_END.search(self.text, m.end())
        return self.text[start:end.start() if end else None].strip()


def currencies(message: str, request: QuoteRequest) -> set[str]:
    """Currencies in the message, apart from those inside a request the AI did report."""
    text = _Message(message)
    for words in request.other_requests:
        text.take(words)
    return {code for code, pattern in CURRENCY.items() if text.free(pattern)}


def freight_modes(message: str) -> set[str]:
    return {mode for mode, pattern in FREIGHT.items()
            if re.search(pattern, re.sub(NOT + f"(?:{pattern})", " ", message, flags=re.I), re.I)}


def speaks_of_validity(message: str) -> bool:
    return bool(VALID.search(message))


def orders(message: str, request: QuoteRequest) -> list[str]:
    """Orders the quotation has no place for, and that the AI did not report."""
    text = _Message(message)
    for words in request.other_requests:
        text.take(words)
    reported = " ".join(request.other_requests).lower()
    return list(dict.fromkeys(text.clause(m) for m in text.free(ORDER) if m[0].lower() not in reported))


def figures(message: str, request: QuoteRequest) -> list[str]:
    """Numbers in the message that no field uses. A forgotten product usually shows up here."""
    text = _Message(message)
    for words in [request.customer_words, request.valid_words, *request.other_requests,
                  *(i.product_words for i in request.items)]:
        text.take(words)
    spans = number_spans(message)
    used = {n for n, (start, end, _) in enumerate(spans) if text.covers((start, end))}
    for item in request.items:
        price = None if item.unit_price is None else Decimal(str(item.unit_price))
        for words, value in ((item.quantity_words, item.quantity), (item.price_words, price)):
            place = text.take(words)
            # Only the figure itself is used. Another number in the same words is not.
            used |= {n for n, (start, end, v) in enumerate(spans) if place and v == value and place[0] <= start and end <= place[1]}

    left = [n for n in range(len(spans)) if n not in used]
    # "1,000, no, 800": the first number is fine when a used number follows the correction.
    fixed = {n for n in left for later in used
             if later > n and CORRECTION.search(message, spans[n][1], spans[later][0])}
    left = [n for n in left if n not in fixed]
    # "50 cartons of 12, so 600": both numbers are explained by the quantity.
    quantities = {i.quantity for i in request.items}
    left = [n for n in left if not any(spans[n][2] * v in quantities for m, (_, _, v) in enumerate(spans) if m != n and v != 1)]
    found = []
    for n in left:
        start, end, value = spans[n]
        counts_items = value == len(request.items) and re.match(r"\s*(?:items?|things|products|樣|項|款|種)", message[end:], re.I)
        points_back = message[:start].endswith("這")  # "這兩點": the two things just said
        if value != 1 and not counts_items and not points_back:
            found.append(message[max(0, start - 8):end + 8].strip())
    return found
