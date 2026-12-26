"""Freight cost from a rate table. No AI here: only arithmetic."""

import json
import math
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

CENT = Decimal("0.01")


def money(x: Decimal) -> Decimal:
    return x.quantize(CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Load:
    cartons: int
    kg: Decimal
    cm3: Decimal

    @property
    def cbm(self) -> Decimal:
        return self.cm3 / 1_000_000


@dataclass(frozen=True)
class Freight:
    mode: str
    label: str
    amount: Decimal
    working: str  # shown on the internal check sheet


def load_of(product: dict, quantity: int) -> Load:
    cartons = math.ceil(quantity / product["carton_qty"])
    length, width, height = product["carton_cm"]
    return Load(cartons, cartons * Decimal(product["carton_kg"]), Decimal(cartons * length * width * height))


class RateTable:
    def __init__(self, path: Path):
        self._rates = json.loads(path.read_text(encoding="utf-8"))

    def price(self, mode: str, customer: dict, load: Load, today: date) -> Freight | None:
        """None means there is no rate we may use: no route, an old rate, or too heavy."""
        table = self._rates[mode]
        rate = table["zones"].get(customer["zone"]) if mode == "courier" else table["ports"].get(customer["port"])
        if rate is None or date.fromisoformat(rate["valid_until"]) < today:
            return None
        return self._courier(table, rate, load) if mode == "courier" else self._sea(table, rate, load)

    def options(self, customer: dict, load: Load, today: date) -> list[Freight]:
        found = (self.price(mode, customer, load, today) for mode in ("courier", "sea"))
        return [f for f in found if f]

    @staticmethod
    def _courier(table: dict, rate: dict, load: Load) -> Freight | None:
        volume_kg = load.cm3 / table["volume_divisor"]
        kg = Decimal(math.ceil(max(load.kg, volume_kg) * 2)) / 2  # next half kilo
        if kg > table["max_kg"]:
            return None
        fuel = 1 + Decimal(table["fuel_percent"]) / 100
        amount = money((Decimal(rate["base"]) + kg * Decimal(rate["per_kg"])) * fuel)
        working = (
            f"actual {load.kg} kg, by volume {volume_kg:.2f} kg, charged {kg} kg; "
            f"({rate['base']} + {kg} x {rate['per_kg']}) + {table['fuel_percent']}% fuel"
        )
        return Freight("courier", table["label"], amount, working)

    @staticmethod
    def _sea(table: dict, rate: dict, load: Load) -> Freight:
        tons = max(load.cbm, load.kg / 1000, Decimal(table["min_revenue_tons"]))
        amount = money(tons * Decimal(rate["per_revenue_ton"]) + Decimal(rate["document_fee"]))
        working = (
            f"{load.cbm:.3f} CBM, {load.kg} kg, charged {tons:.3f} revenue tons; "
            f"{tons:.3f} x {rate['per_revenue_ton']} + {rate['document_fee']} documents"
        )
        return Freight("sea", table["label"], amount, working)
