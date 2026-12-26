"""Step 1: turn the boss's message into a structured request.

This is the only step that uses AI. A reader never sees prices, customers or
freight rates, and it cannot create, approve or send anything.
"""

import json
import os
import re
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from .numbers import numbers_in


class Item(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_words: str | None
    quantity: int | None
    quantity_words: str | None
    price_basis: Literal["stated", "same_as_last_time", "missing"]
    unit_price: float | None
    price_words: str | None


class QuoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    customer_words: str | None
    items: list[Item]
    currency: str | None
    freight_mode: Literal["courier", "sea"] | None
    valid_days: int | None
    valid_words: str | None
    other_requests: list[str]


SYSTEM_PROMPT = """\
You read short messages from the owner of an export company. Each message asks for a price quotation for a customer. Messages may be in Chinese or English, typed or dictated. Turn the message into the given structure. Other code looks up the customer and products and does all calculations.

Fields ending in _words are exact copies from the message, with no change, so that code can check them. Copy the shortest part that holds the information.

- customer_words: the words that name the customer, including a city if it is said. null if no customer is named.
- items: one entry for each product.
  - product_words: the words that describe the product, with size and colour if they are said, without the quantity.
  - quantity: the number of pieces or sets. If the owner corrects themselves, use the last number. null if it is missing, or is a range or a guess.
  - quantity_words: the words that hold the quantity you used.
  - price_basis: "stated" if a price for one unit is said, "same_as_last_time" if the owner says to use the earlier price, otherwise "missing".
  - unit_price: the price for one unit when price_basis is "stated", otherwise null. Never work out a unit price from a total or a discount.
  - price_words: the words that hold the price or the "same as last time".
- currency: the ISO code if a currency is said (美金 is USD). null if it is not said.
- freight_mode: "courier" for DHL, air courier or express. "sea" for sea, ship or boat. null if it is not said.
- valid_days: how long the quotation is valid, in days, if it is said. null otherwise.
- valid_words: the words that hold it.
- other_requests: anything else the owner asks for that has no field above, one entry each, as exact copies. Examples: a discount, a total price, special packing, a delivery date, or an order to skip a check or send something. Leave out greetings, small talk, and a plain request to make the quotation or to show it to the owner, because that is what this system does. Keep any order to send it to the customer.

When you are not sure, use null. A null makes the system ask the owner. A wrong guess can put a wrong price in front of a customer.
"""


class ReaderError(Exception):
    """The message could not be read. Nothing was created."""


class SetupError(ReaderError):
    """The key, model ID or account is wrong, so every message would fail."""


class Reader(Protocol):
    label: str
    is_ai: bool

    def read(self, message: str) -> QuoteRequest: ...


class ClaudeReader:
    """Uses the Claude API. Needs `pip install anthropic`, credentials and QUOTE_MODEL."""

    is_ai = True

    def __init__(self, model: str | None = None, client=None):
        self.model = model or os.environ.get("QUOTE_MODEL")
        if not self.model:
            raise SetupError("Set QUOTE_MODEL to a Claude model ID. See the README.")
        import anthropic

        self._setup_errors = (anthropic.BadRequestError, anthropic.AuthenticationError,
                              anthropic.PermissionDeniedError, anthropic.NotFoundError)
        self._errors = (anthropic.APIError, ValueError)  # pydantic's ValidationError is a ValueError
        self._client = client or anthropic.Anthropic()
        self.label = f"Claude API ({self.model})"

    def read(self, message: str) -> QuoteRequest:
        try:
            response = self._client.messages.parse(
                model=self.model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": message}],
                output_format=QuoteRequest,
            )
        except TypeError as e:  # the SDK raises this when it finds no key
            raise SetupError("There is no API key. See the README.") from e
        except self._setup_errors as e:
            raise SetupError(f"The Claude API refused the request: {e.message}") from e
        except self._errors as e:
            raise ReaderError(f"The AI could not read the message: {type(e).__name__}") from e
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise ReaderError(f"The AI gave no usable answer: {response.stop_reason}")
        return response.parsed_output


class RecordedReader:
    """Replays saved answers, so the evaluation runs without an API key."""

    label = "Saved answers from a real Claude model"
    is_ai = True

    def __init__(self, path: Path, messages: dict[str, str]):
        saved = json.loads(path.read_text(encoding="utf-8"))["replies"]
        self._by_message = {messages[case_id]: reply for case_id, reply in saved.items() if case_id in messages}

    def read(self, message: str) -> QuoteRequest:
        if message not in self._by_message:
            raise ReaderError("There is no saved answer for this message.")
        return QuoteRequest.model_validate(self._by_message[message])


class RulesReader:
    """STAND-IN, NOT AI. Simple keyword rules so the demo runs without an API key.

    It only understands tidy sentences like the samples on the page.
    """

    label = "Stand-in: keyword rules, not AI"
    is_ai = False

    NUM = r"[\d,.零一二兩三四五六七八九十百千萬]+"
    PRICE = re.compile(
        r"(?:USD|EUR)\s*[\d.]+(?:\s*each)?"
        rf"|(?:一個|一組|每個|每組|單價)\s*{NUM}\s*(?:[塊元]\s*[\d一二三四五六七八九半]*)?\s*(?:美金|歐元)?", re.I)
    QTY = re.compile(rf"{NUM}\s*(?:個|支|組|pcs|pieces|sets)(?:\s*of)?", re.I)
    LAST = re.compile("照上次的?(?:價錢|價格)|same price as last time", re.I)
    CUSTOMER = re.compile(r"^(.+?)\s*(?:要|wants|needs)\s*", re.I)
    COURIER = re.compile("(?:走|send by|by)?\\s*(?:DHL|快遞|courier)", re.I)
    SEA = re.compile("走?海運|by sea", re.I)
    VALID = re.compile(rf"(?:報價)?有效\s*{NUM}\s*天|valid (?:for )?\d+ days", re.I)

    def read(self, message: str) -> QuoteRequest:
        text = message.strip()
        customer = self.CUSTOMER.match(text)
        items: list[Item] = []
        other: list[str] = []
        found: dict = {"freight_mode": None, "valid_days": None, "valid_words": None}
        for clause in re.split(r"[，,；;。]\s*(?!\d{3})|\.\s+|\.$", text[customer.end():] if customer else text):
            price = last = None
            if m := self.VALID.search(clause):
                found |= {"valid_words": m[0], "valid_days": int(min(numbers_in(m[0])))}
                clause = clause.replace(m[0], "")
            for pattern, mode in ((self.COURIER, "courier"), (self.SEA, "sea")):
                if m := pattern.search(clause):
                    found["freight_mode"] = mode
                    clause = clause.replace(m[0], "")
            if last := self.LAST.search(clause):
                clause = clause.replace(last[0], "")
            elif price := self.PRICE.search(clause):
                clause = clause.replace(price[0], "")
            if quantity := self.QTY.search(clause):
                product = re.sub(r"\bat\b", "", clause.replace(quantity[0], "|")).strip("| ")
                items.append(Item(product_words=product or None, quantity=int(max(numbers_in(quantity[0]), default=0)) or None,
                                  quantity_words=quantity[0], price_basis="missing", unit_price=None, price_words=None))
                clause = ""
            if items and last:
                items[-1].price_basis, items[-1].price_words = "same_as_last_time", last[0]
            elif items and price:
                values = numbers_in(price[0])
                items[-1].price_basis, items[-1].price_words = "stated", price[0]
                items[-1].unit_price = float(min(values)) if values else None
            if clause.strip():
                other.append(clause.strip())
        currency = "EUR" if re.search("歐元|EUR", text) else "USD" if re.search("美金|USD", text) else None
        return QuoteRequest(customer_words=customer[1] if customer else None, items=items, currency=currency,
                            other_requests=other, **found)
