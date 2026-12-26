"""The ERP behind one small interface.

The agent only uses the five methods of ErpClient. This sample reads a JSON file.
To connect a real system, write another class with the same methods, for example
one that calls a .NET Web API. Nothing else has to change.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .numbers import with_digits


@dataclass(frozen=True)
class Match:
    """Search result. `certain` is True only when one record fits and every word was understood."""

    records: list[dict] = field(default_factory=list)
    certain: bool = False


class ErpClient(Protocol):
    def seller(self) -> dict: ...
    def find_customers(self, words: str) -> Match: ...
    def find_products(self, words: str) -> Match: ...
    def get(self, kind: str, code: str) -> dict | None: ...  # kind: "customers" or "products"
    def last_price(self, customer: str, product: str) -> dict | None: ...


# Words that say nothing about which record is meant.
FILLER = re.compile(
    r"上次|那個|那家|那款|那種|那支|這款|客戶|公司|毫升|[的色款家支啊啦喔他們]"
    r"|\b(?:the|our|of|in|from|customer|colou?r)\b|(?<![a-z])(?:ml|cc)(?![a-z])"
)


class JsonErp:
    def __init__(self, path: Path):
        self._data = json.loads(path.read_text(encoding="utf-8"))

    def seller(self) -> dict:
        return self._data["seller"]

    def get(self, kind: str, code: str) -> dict | None:
        return next((r for r in self._data[kind] if r["code"] == code.strip().upper()), None)

    def last_price(self, customer: str, product: str) -> dict | None:
        rows = [r for r in self._data["last_prices"] if (r["customer"], r["product"]) == (customer, product)]
        return max(rows, key=lambda r: r["date"], default=None)

    def find_customers(self, words: str) -> Match:
        return self._find("customers", words)

    def find_products(self, words: str) -> Match:
        return self._find("products", words)

    def _find(self, kind: str, words: str) -> Match:
        text = with_digits(words.lower().strip())
        records = self._data[kind]
        for r in records:
            if text in (r["code"].lower(), r["name"].lower()):
                return Match([r], True)

        named = [r for r in records if any(_has(text, n) for n in r["names"])]
        hits = named or [r for r in records if r["attrs"]]
        used = {n for r in named for n in r["names"] if _has(text, n)}
        said_keys = set()
        # A size, colour or city in the text must agree with the record.
        for key in {k for r in records for k in r["attrs"]}:
            said = {v for r in records for v in r["attrs"].get(key, []) if _has(text, v)}
            if said:
                hits = [r for r in hits if said & set(r["attrs"].get(key, []))]
                used |= said
                said_keys.add(key)
        if not used:
            return Match()

        left = text
        for term in sorted(used, key=len, reverse=True):
            left = _pattern(term).sub(" ", left)
        for word in re.findall(r"[a-z]+", " ".join(r["name"].lower() for r in named)):
            left = _pattern(word).sub(" ", left)  # words from the full product name are understood too
        left = re.sub(r"[\W_]", "", FILLER.sub(" ", left))
        # Any word we could not place ("red lunch box") means we are not sure.
        # Without a name ("the 750 blue"), every detail of the record must be said.
        enough = bool(named) or (len(hits) == 1 and said_keys == set(hits[0]["attrs"]))
        return Match(hits, len(hits) == 1 and enough and not left)


def _pattern(term: str) -> re.Pattern:
    if not term.isascii():
        return re.compile(re.escape(term))
    return re.compile(rf"(?<![a-z0-9]){re.escape(term)}(?:e?s)?(?=$|[^a-z0-9]|(?:ml|cc)(?![a-z]))")


def _has(text: str, term: str) -> bool:
    return bool(_pattern(term).search(text))
