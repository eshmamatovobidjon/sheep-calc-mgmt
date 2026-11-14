"""The rows of a validated trip: what the workbook parser and the Mini App form both produce.

Pure records with no knowledge of where they came from (no sheet names, no source row numbers),
so persistence and calculations depend on them and not on the file format.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sheepbot.domain.enums import AnimalType, Currency, PaymentMethod


@dataclass(frozen=True, slots=True)
class PurchaseRow:
    date: date
    animal_type: AnimalType
    heads: int
    gross_kg: Decimal
    discount_kg: Decimal
    price_kzt: Decimal


@dataclass(frozen=True, slots=True)
class ExpenseRow:
    item: str
    qty: Decimal | None
    unit_price: Decimal
    currency: Currency
    note: str | None


@dataclass(frozen=True, slots=True)
class SaleRow:
    day: int
    date: date
    client: str
    product_code: str
    heads: int | None
    gross_kg: Decimal
    price_thousand_uzs: Decimal
    discount_kg: Decimal | None  # total override; None = heads x the product's discount
    paid_uzs: int
    payment_method: PaymentMethod
    note: str | None


@dataclass(frozen=True, slots=True)
class PaymentRow:
    date: date
    client: str
    amount_uzs: int
    method: PaymentMethod
    note: str | None


class FileTotalKind(StrEnum):
    DAY_AMOUNT = "day_amount"  # ref = day number, thousand UZS; `sales` lists the rows it covers
    PURCHASE_KZT = "purchase_kzt"  # ref = animal type value, KZT
    EXPENSES_UZS = "expenses_uzs"  # ref = "", UZS


@dataclass(frozen=True, slots=True)
class FileTotal:
    """A total as the source file last calculated it; compared with the bot's own result."""

    kind: FileTotalKind
    ref: str
    value: Decimal
    sales: tuple[int, ...] = ()  # positions in ValidatedTrip.sales that a DAY_AMOUNT covers


@dataclass(frozen=True, slots=True)
class ValidatedTrip:
    number: int
    departure_date: date
    arrival_date: date | None
    rate_kzt: Decimal
    rate_usd: Decimal
    note: str | None
    purchases: list[PurchaseRow]
    expenses: list[ExpenseRow]
    sales: list[SaleRow]
    payments: list[PaymentRow]
    file_totals: list[FileTotal] = field(default_factory=list)
