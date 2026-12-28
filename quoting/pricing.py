"""Price advice for the owner. Internal only: it never reaches the customer's PDF.

No AI here. Three prices come from figures we already have, and each one shows
its reason. No price goes below the floor price. The selling tips are fixed
texts with their source. Nothing is applied until a person chooses it.
"""

import json
from datetime import date
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from statistics import median

from .freight import CENT, money

SOURCES = {
    "first_offer": "https://ink.library.smu.edu.sg/lkcsb_research/7752",
    "trade": "https://www.pon.harvard.edu/daily/negotiation-skills-daily/four-strategies-for-making-concessions",
    "ending": "https://www.doi.org/10.1023/A:1023581927405",
}


class Market:
    """Competitor prices and the company's volume rules, both kept by a person."""

    def __init__(self, competitors: Path, rules: Path):
        data = json.loads(competitors.read_text(encoding="utf-8"))
        self._prices, self._max_age = data["prices"], data["max_age_days"]
        self.volume = json.loads(rules.read_text(encoding="utf-8"))["volume"]

    def competitors(self, product: str, currency: str, today: date) -> list[dict]:
        """Every price we know, each with the reasons why it cannot be compared, if any."""
        rows = []
        for p in (p for p in self._prices if p["product"] == product):
            age = (today - date.fromisoformat(p["date"])).days
            zh, en = [], []
            if not 0 <= age <= self._max_age:
                zh.append(f"超過 {self._max_age} 天" if age > 0 else "日期在未來")
                en.append(f"over {self._max_age} days old" if age > 0 else "date is in the future")
            if p["difference"]:
                zh.append(p["difference"]["zh"])
                en.append(p["difference"]["en"])
            if p["freight_included"]:
                zh.append("價格含運費")
                en.append("price includes freight")
            if p["currency"] != currency:
                zh.append(f"幣別是 {p['currency']}")
                en.append(f"currency is {p['currency']}")
            rows.append({k: p[k] for k in ("company", "price", "currency", "date", "source")}
                        | {"usable": not zh, "zh": "、".join(zh), "en": ", ".join(en)})
        return rows


def _up(x: Decimal) -> Decimal:
    return x.quantize(CENT, ROUND_CEILING)


def advise(item: dict, currency: str, last: dict | None, market: Market, today: date) -> dict:
    """item: id, product, quantity and price. Quantity and price may be None."""
    product, quantity, price = item["product"], item["quantity"], item["price"]
    if price and price == price.quantize(CENT):
        price = price.quantize(CENT)  # 3.9 and 3.90 are the same price
    floor, list_price = Decimal(product["floor_price"]), Decimal(product["list_price"])
    competitors = market.competitors(product["code"], currency, today)
    usable = [Decimal(c["price"]) for c in competitors if c["usable"]]

    figures = [(list_price, "定價", "list price")]
    if last:
        figures.append((Decimal(last["price"]), f"上次成交價（{last['date']}）", f"last price ({last['date']})"))
    if usable:
        figures.append((money(median(usable)), f"競品中位數（{len(usable)} 筆）", f"middle competitor price ({len(usable)} found)"))

    def option(key: str, value: Decimal, zh: str, en: str) -> dict:
        if value < floor:
            value, zh, en = floor, zh + "，但不低於底價", en + ", held at the floor price"
        return {"key": key, "price": str(_up(value)), "zh": zh, "en": en}

    low, high = min(figures, key=lambda f: f[0]), max(figures, key=lambda f: f[0])
    names_zh, names_en = "、".join(f[1] for f in figures), ", ".join(f[2] for f in figures)
    options = [option("low", low[0], f"取最低的：{low[1]}", f"the lowest: {low[2]}"),
               option("middle", median(f[0] for f in figures), f"取中間值：{names_zh}", f"the middle of: {names_en}"),
               option("high", high[0], f"取最高的：{high[1]}", f"the highest: {high[2]}")]
    if len(figures) == 1:
        options = [option("middle", list_price, "只有定價可以參考", "only the list price is known")]

    base = price or Decimal(next(o["price"] for o in options if o["key"] == "middle"))
    return {
        "id": item["id"], "code": product["code"], "name": product["name"], "quantity": quantity, "currency": currency,
        "price": str(price) if price else None, "list_price": str(list_price), "floor_price": str(floor),
        "last_price": last, "room": str(base - floor),
        "room_total": str(money((base - floor) * quantity)) if quantity else None,
        "competitors": competitors, "options": options,
        "tips": _tips(base, floor, Decimal(options[-1]["price"]), quantity, product["moq"], currency, last, market.volume),
    }


def _tips(base: Decimal, floor: Decimal, high: Decimal, quantity: int | None, moq: int, currency: str,
          last: dict | None, volume: list[dict]) -> list[dict]:
    tips = []
    pieces = f" for {quantity:,} pcs" if quantity else ""
    if high > base:
        tip = {"key": "first_offer", "price": str(high),
               "zh": ["先開較高的價格（錨定）", f"如果客戶還沒聽過價格，可以先報 {high}，再談到 {base}。",
                      "2025 年統合分析（90 項研究）：先出價的一方結果較好，但開價太高會增加談不成的機會。"],
               "en": ["Open with the higher price (anchoring)", f"If the customer has not heard a price yet, open at {high} and settle near {base}.",
                      "A 2025 meta-analysis of 90 studies: the side that opens does better, but a very high opening means more failed deals."],
               "say": f"Our price{pieces} is {currency} {high} each."}
        if last and Decimal(last["price"]) < high:
            tip["zh"][1] += f"上次成交是 {last['price']}，請先想好怎麼說明漲價。"
            tip["en"][1] += f" The last price was {last['price']}, so be ready to explain the increase."
        tips.append(tip)
    if quantity:
        for rule in sorted(volume, key=lambda r: r["moq_times"]):
            target = moq * rule["moq_times"]
            lower = max(floor, _up(base * (100 - Decimal(rule["percent_off"])) / 100))
            if target > quantity and lower < base:
                tips.append({
                    "key": "trade", "price": None,
                    "zh": ["用數量換降價（條件式讓步）", f"客戶要求降價時，不要直接降。數量加到 {target:,}，才給 {lower}。",
                           "哈佛談判課程的實務建議，不是實驗數據。降幅依公司的數量規則。"],
                    "en": ["Trade a lower price for a bigger order", f"If the customer asks for less, do not just give it. Offer {lower} only for {target:,} pcs.",
                           "Practical advice from Harvard's negotiation program, not test data. The company's volume rule sets the reduction."],
                    "say": f"If you can raise the order to {target:,} pcs, we can offer {currency} {lower} each."})
                break
    ending = base - CENT
    if base == base.quantize(CENT) and int(base * 100) % 10 == 0 and ending >= floor:
        tips.append({
            "key": "ending", "price": str(ending),
            "zh": ["尾數定價", f"把 {base} 改成 {ending}。每個只差 0.01。",
                   "三個零售實驗中，尾數 9 都提高了需求。那是零售，對外銷採購不一定有效。"],
            "en": ["Price ending in 9", f"Use {ending} in place of {base}. The difference is 0.01 each.",
                   "A 9 ending raised demand in three retail experiments. That is retail: it may not work on trade buyers."],
            "say": f"Our price{pieces} is {currency} {ending} each."})
    return [t | {"source": SOURCES[t["key"]]} for t in tips]
