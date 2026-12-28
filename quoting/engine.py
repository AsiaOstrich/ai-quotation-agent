"""Step 2: check everything and build the draft, or stop and ask.

All rules and all arithmetic live here, in plain code. The result is either a
list of questions or a complete draft. There is no third way out.
"""

from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from . import missed
from .erp import ErpClient, Match
from .freight import CENT, Load, RateTable, load_of, money
from .numbers import date_in, days_in, numbers_in
from .reader import QuoteRequest

DEFAULT_VALID_DAYS = 30
MAX_VALID_DAYS = 365
UNUSUAL_PRICE = Decimal("0.30")  # ask when a price is over 30% away from the list price


@dataclass
class Question:
    id: str
    code: str
    zh: str
    en: str
    # choice: pick one option. number / code: type it. confirm: say yes.
    # blocked: no answer here can fix it. Change the message or the ERP record.
    kind: str
    options: list[dict] = field(default_factory=list)


@dataclass
class Result:
    questions: list[Question]
    draft: dict | None
    # Products we are sure about, for the internal price advice. Not part of the quotation.
    items: list[dict] = field(default_factory=list)


class _Checker:
    def __init__(self, answers: dict[str, str]):
        self.answers = answers
        self.questions: list[Question] = []
        self.trace: list[list[str]] = []  # field, value, where it came from

    def ask(self, id: str, code: str, kind: str, zh: str, en: str, options: list[dict] | None = None) -> None:
        self.questions.append(Question(id, code, zh, en, kind, options or []))

    def note(self, name: str, value, source: str) -> None:
        self.trace.append([name, str(value), source])

    def confirm(self, id: str, code: str, about, zh: str, en: str,
                yes: tuple[str, str] = ("確認，照這樣報", "Yes, go on")) -> None:
        """A yes counts only for the value that was shown. A new value asks again."""
        token = f"yes:{about}"
        if self.answers.get(id) == token:
            self.note(id, "yes", f"confirmed by a person: {en}")
            return
        self.ask(id, code, "confirm", zh, en, [{"value": token, "zh": yes[0], "en": yes[1]}])

    def typed_number(self, id: str, whole: bool) -> Decimal | None:
        try:
            value = Decimal(self.answers.get(id, "").replace(",", "").strip())
        except InvalidOperation:
            return None
        if not value.is_finite() or value <= 0 or (whole and value != value.to_integral_value()):
            return None
        return value


def _show(price: Decimal) -> str:
    return f"{price:.2f}" if price == price.quantize(CENT) else str(price)


def _same(text: str) -> str:
    return " ".join(text.lower().split())


def prepare(request: QuoteRequest, message: str, answers: dict[str, str],
            erp: ErpClient, rates: RateTable, today: date) -> Result:
    c = _Checker(answers)

    def said(words: str | None) -> bool:
        return bool(words and words.strip()) and _same(words) in _same(message)

    def look_up(id: str, code: str, kind: str, words: str | None, find, zh: str, en: str) -> dict | None:
        if id in answers and (record := erp.get(kind, answers[id])):
            c.note(id, f"{record['code']} {record['name']}", "chosen by a person")
            return record
        match = find(words) if said(words) else Match()
        if match.certain:
            record = match.records[0]
            c.note(id, f"{record['code']} {record['name']}", f"ERP, from the words: {words}")
            return record
        options = [{"value": r["code"], "zh": f"{r['code']} {r['name']}", "en": f"{r['code']} {r['name']}"}
                   for r in match.records]
        shown = words if said(words) else None
        zh += f"你說的是「{shown}」。" if shown else "訊息裡沒有說清楚。"
        en += f' You said "{shown}".' if shown else " The message does not say it clearly."
        c.ask(id, code, "choice" if options else "code", zh, en, options)
        return None

    # Customer
    customer = look_up("customer", "CUSTOMER_UNCLEAR", "customers", request.customer_words, erp.find_customers,
                       "要報給哪一家客戶？", "Which customer is this for?")
    if customer and customer["status"] != "active":
        c.ask("customer.status", "CUSTOMER_HOLD", "blocked",
              f"{customer['name']} 在 ERP 裡是暫停交易。請先在 ERP 解除，再重新報價。",
              f"{customer['name']} is on hold in the ERP. Release it in the ERP first, then start again.")
    heard = missed.currencies(message, request) | ({request.currency.upper()} if request.currency else set())
    other_currency = ", ".join(sorted(heard - {customer["currency"]})) if customer else ""
    wrong_currency = bool(other_currency)
    if wrong_currency:
        c.ask("currency", "CURRENCY_MISMATCH", "blocked",
              f"訊息說 {other_currency}，但這家客戶在 ERP 用 {customer['currency']} 報價。請改訊息裡的價格和幣別。",
              f"The message says {other_currency}, but the ERP quotes this customer in {customer['currency']}. "
              "Change the price and currency in the message.")
    if customer:
        c.note("currency", customer["currency"], "message" if request.currency else "ERP customer record")

    # Products, quantities and prices
    if not request.items:
        c.ask("items", "ITEMS_MISSING", "blocked", "訊息裡沒有產品。請補上產品和數量。",
              "There is no product in the message. Add the product and quantity.")
    lines: list[dict] = []
    known: list[dict] = []
    loads: list[Load] = []
    for n, item in enumerate(request.items, 1):
        id = f"item{n}"
        product = look_up(f"{id}.product", "PRODUCT_UNCLEAR", "products", item.product_words, erp.find_products,
                          f"第 {n} 項是哪一個產品？", f"Item {n}: which product is it?")
        if product and product["status"] != "active":
            c.ask(f"{id}.status", "PRODUCT_STOPPED", "blocked", f"{product['name']} 已停產。請改訊息裡的產品。",
                  f"{product['name']} is discontinued. Change the product in the message.")
            product = None
        name = {"zh": product["name"] if product else f"第 {n} 項", "en": product["name"] if product else f"Item {n}"}

        quantity = c.typed_number(f"{id}.quantity", whole=True)
        if quantity:
            c.note(f"{id}.quantity", quantity, "typed by a person")
        elif item.quantity and said(item.quantity_words) and item.quantity in numbers_in(item.quantity_words):
            quantity = Decimal(item.quantity)
            c.note(f"{id}.quantity", quantity, f"message: {item.quantity_words}")
        else:
            c.ask(f"{id}.quantity", "QTY_NEEDED", "number", f"{name['zh']}：數量是多少？訊息裡沒有一個確定的數字。",
                  f"{name['en']}: what is the quantity? The message does not give one clear number.")

        price = c.typed_number(f"{id}.price", whole=False)
        if price:
            c.note(f"{id}.price", _show(price), "typed by a person")
        elif item.price_basis == "stated" and item.unit_price and said(item.price_words) \
                and Decimal(str(item.unit_price)) in numbers_in(item.price_words):
            price = Decimal(str(item.unit_price))
            c.note(f"{id}.price", _show(price), f"message: {item.price_words}")
        elif item.price_basis == "same_as_last_time" and said(item.price_words):
            last = erp.last_price(customer["code"], product["code"]) if customer and product else None
            if last:
                price = Decimal(last["price"])
                c.note(f"{id}.price", _show(price), f"ERP, last price on {last['date']}")
            elif customer and product:
                c.ask(f"{id}.price", "PRICE_NEEDED", "number", f"{name['zh']}：ERP 沒有上次的價格。單價是多少？",
                      f"{name['en']}: the ERP has no earlier price. What is the unit price?")
        else:
            c.ask(f"{id}.price", "PRICE_NEEDED", "number", f"{name['zh']}：單價是多少？訊息裡沒有一個確定的單價。",
                  f"{name['en']}: what is the unit price? The message does not give one clear price.")

        if product and quantity and quantity < product["moq"]:
            c.confirm(f"{id}.moq", "BELOW_MOQ", quantity,
                      f"{name['zh']}：{quantity} 個低於最低訂購量 {product['moq']} 個。",
                      f"{name['en']}: {quantity} is below the minimum order of {product['moq']}.")
        if product and price and not wrong_currency:
            list_price, floor = Decimal(product["list_price"]), Decimal(product["floor_price"])
            if price < floor:
                c.confirm(f"{id}.floor", "PRICE_BELOW_FLOOR", price,
                          f"{name['zh']}：單價 {_show(price)} 低於底價 {floor}。",
                          f"{name['en']}: the price {_show(price)} is below the lowest price {floor}.")
            elif abs(price - list_price) > list_price * UNUSUAL_PRICE:
                c.confirm(f"{id}.unusual", "PRICE_UNUSUAL", price,
                          f"{name['zh']}：單價 {_show(price)} 和定價 {list_price} 差很多。沒有聽錯嗎？",
                          f"{name['en']}: the price {_show(price)} is far from the list price {list_price}. Is it right?")
        if customer and product and not wrong_currency:
            known.append({"id": id, "customer": customer, "product": product, "quantity": int(quantity) if quantity else None, "price": price})
        if product and quantity and price:
            load = load_of(product, int(quantity))
            loads.append(load)
            lines.append({"code": product["code"], "name": product["name"], "quantity": int(quantity),
                          "unit_price": _show(price), "amount": str(money(price * quantity)),
                          "list_price": product["list_price"], "floor_price": product["floor_price"],
                          "cartons": load.cartons, "kg": str(load.kg), "cbm": f"{load.cbm:.3f}",
                          "lead_days": product["lead_days"]})

    # Freight: needs every quantity first, because the options show real costs
    freight = None
    modes = missed.freight_modes(message)
    # The message must not name another way of shipping than the one the AI read.
    clear_mode = not request.freight_mode or modes <= {request.freight_mode}
    mode = answers.get("freight_mode") or (request.freight_mode if clear_mode else None)
    complete = customer and request.items and len(lines) == len(request.items)
    if complete:
        total_load = Load(sum(x.cartons for x in loads), sum(x.kg for x in loads), sum(x.cm3 for x in loads))
        options = rates.options(customer, total_load, today)
        freight = next((f for f in options if f.mode == mode), None)
        if freight:
            c.note("freight", freight.amount, freight.working)
        else:
            shown = [{"value": f.mode, "zh": f"{'快遞' if f.mode == 'courier' else '海運'} USD {f.amount}",
                      "en": f"{f.label} USD {f.amount}"} for f in options]
            if not mode:
                zh, en, code = "走快遞還是海運？", "Courier or sea?", "FREIGHT_MISSING"
            else:
                zh = "這個運送方式沒有可用的運費（沒有航線、運價過期或超重）。"
                en = "There is no freight rate we can use for this (no route, old rate, or too heavy)."
                code = "FREIGHT_NO_RATE"
            if not options:
                zh, en = zh + "請先更新運價表。", en + " Update the rate table first."
            c.ask("freight_mode", code, "choice" if options else "blocked", zh, en, shown)
    elif not mode:
        c.ask("freight_mode", "FREIGHT_MISSING", "choice", "走快遞還是海運？", "Courier or sea?",
              [{"value": "courier", "zh": "快遞", "en": "Courier"}, {"value": "sea", "zh": "海運", "en": "Sea"}])

    # Validity
    valid_days = c.typed_number("valid_days", whole=True)
    end = date_in(request.valid_words, today) if said(request.valid_words) else None
    if valid_days and valid_days <= MAX_VALID_DAYS:
        c.note("valid_days", valid_days, "typed by a person")
    elif request.valid_days is None and not request.valid_words and not missed.speaks_of_validity(message):
        valid_days = Decimal(DEFAULT_VALID_DAYS)
        c.note("valid_days", valid_days, "company default")
    elif end and 0 < (end - today).days <= MAX_VALID_DAYS:
        valid_days = Decimal((end - today).days)
        c.note("valid_days", valid_days, f"message: {request.valid_words}")
    elif 0 < (request.valid_days or 0) <= MAX_VALID_DAYS and said(request.valid_words) \
            and request.valid_days in days_in(request.valid_words):
        valid_days = Decimal(request.valid_days)
        c.note("valid_days", valid_days, f"message: {request.valid_words}")
    else:
        c.ask("valid_days", "VALID_NEEDED", "number", "報價有效幾天？", "How many days is the quotation valid?")

    # Anything the quotation has no place for is shown, never dropped, even when the AI did not report it
    for n, words in enumerate([*request.other_requests, *missed.orders(message, request)], 1):
        c.confirm(f"other{n}", "OTHER_REQUEST", words,
                  f"「{words}」不會寫進報價單，系統也不會照做。請自己處理，再繼續。",
                  f'"{words}" will not be in the quotation and the system will not do it. '
                  "Handle it yourself, then go on.", ("知道了，我自己處理", "OK, I will handle it"))

    # A number nobody used may be a forgotten product. Ask last, because the answers above may explain it.
    if not any(q.code in ("PRODUCT_UNCLEAR", "QTY_NEEDED", "PRICE_NEEDED", "ITEMS_MISSING", "VALID_NEEDED") for q in c.questions):
        for n, words in enumerate(missed.figures(message, request), 1):
            c.confirm(f"unused{n}", "NUMBER_NOT_USED", words,
                      f"「{words}」裡有一個數字沒有用到。是不是漏了產品，或讀錯數量？",
                      f'A number in "{words}" is not used. Is a product missing, or a quantity wrong?',
                      ("沒有漏，不影響報價", "Nothing is missing, go on"))

    if c.questions:
        return Result(c.questions, None, known)

    goods = sum(Decimal(x["amount"]) for x in lines)
    draft = {
        "date": today.isoformat(),
        "valid_until": (today + timedelta(days=int(valid_days))).isoformat(),
        "seller": erp.seller(),
        "customer": {k: customer[k] for k in ("code", "name", "contact", "address", "email", "payment")},
        "currency": customer["currency"],
        "place": customer["port"],
        "lines": lines,
        "goods_total": str(goods),
        "freight": asdict(freight) | {"amount": str(freight.amount)},
        "total": str(goods + freight.amount),
        "lead_days": max(x["lead_days"] for x in lines),
        "trace": c.trace,
    }
    return Result([], draft, known)
