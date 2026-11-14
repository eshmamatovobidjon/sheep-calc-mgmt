"""Request/response schemas. Money, kg and rates are strings; IDs are numbers."""

import re
from datetime import date, datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator

from sheepbot.api import texts
from sheepbot.domain.enums import PaymentMethod, UserStatus
from sheepbot.domain.formatting import today
from sheepbot.excel.template_spec import (
    EXPENSE_FIELDS,
    PAYMENT_FIELDS,
    PURCHASE_FIELDS,
    SALE_FIELDS,
    TRIP_FIELDS,
    ColumnSpec,
)

CLIENT_NAME_MIN, CLIENT_NAME_MAX = 2, 100
PHONE_MAX = 32
NOTE_MAX = 500
AMOUNT_MAX_UZS = 10**12
_PHONE_RE = re.compile(r"^[0-9+()\- ]*$")


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MeOut(BaseModel):
    id: int
    telegram_id: int
    full_name: str
    username: str | None
    status: str
    status_label: str
    permissions: list[str]


class OptionOut(BaseModel):
    value: str
    label: str


class ProductOut(BaseModel):
    code: str
    name: str
    category: str
    animal_type: str | None
    discount_per_head: str


class CatalogOut(BaseModel):
    products: list[ProductOut]
    animal_types: list[OptionOut]
    currencies: list[OptionOut]
    payment_methods: list[OptionOut]


class HealthOut(BaseModel):
    status: str


class ClientBalanceOut(BaseModel):
    id: int
    name: str
    shipped: str
    paid: str
    balance: str
    last_sale_date: date | None
    last_payment_date: date | None


class ClientPageOut(BaseModel):
    items: list[ClientBalanceOut]
    total: int


class ClientDetailOut(ClientBalanceOut):
    phone: str | None


def _check_phone(value: str | None) -> str | None:
    if value is not None and not _PHONE_RE.fullmatch(value):
        raise ValueError(texts.PHONE_INVALID)
    return value or None


class ClientCreateIn(InputModel):
    name: str = Field(min_length=CLIENT_NAME_MIN, max_length=CLIENT_NAME_MAX)
    phone: str | None = Field(default=None, max_length=PHONE_MAX)

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str | None) -> str | None:
        return _check_phone(value)


class ClientUpdateIn(InputModel):
    """Only the fields sent are changed; `phone: null` clears the phone."""

    name: str | None = Field(default=None, min_length=CLIENT_NAME_MIN, max_length=CLIENT_NAME_MAX)
    phone: str | None = Field(default=None, max_length=PHONE_MAX)

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str | None) -> str | None:
        return _check_phone(value)


class LedgerLineOut(BaseModel):
    date: date
    kind: str  # "shipment" | "payment"
    trip_number: int | None
    product: str | None
    heads: int | None
    net_kg: str | None
    price_uzs_per_kg: str | None
    amount_uzs: str
    payment_method: str | None
    note: str | None
    running_balance: str


class LedgerOut(BaseModel):
    client_id: int
    client_name: str
    date_from: date | None
    date_to: date | None
    opening_balance: str
    shipped: str
    paid: str
    closing_balance: str
    lines: list[LedgerLineOut]


class PaymentIn(InputModel):
    client_id: int
    amount_uzs: str
    method: PaymentMethod
    date: date
    note: str | None = Field(default=None, max_length=NOTE_MAX)

    @field_validator("amount_uzs")
    @classmethod
    def _amount(cls, value: str) -> str:
        digits = "".join(value.split())
        if not digits.isascii() or not digits.isdecimal() or int(digits) <= 0:
            raise ValueError(texts.AMOUNT_INVALID)
        if int(digits) > AMOUNT_MAX_UZS:
            raise ValueError(texts.AMOUNT_TOO_BIG)
        return digits

    @field_validator("date")
    @classmethod
    def _not_future(cls, value: date) -> date:
        if value > today():
            raise ValueError(texts.DATE_FUTURE)
        return value

    @field_validator("note")
    @classmethod
    def _empty_note(cls, value: str | None) -> str | None:
        return value or None


class PaymentOut(BaseModel):
    id: int
    client_id: int
    client_name: str
    amount_uzs: str
    method: str
    method_label: str
    date: date
    note: str | None
    entered_by: str
    created_at: datetime


class PaymentPageOut(BaseModel):
    items: list[PaymentOut]
    total: int


class PaymentResultOut(BaseModel):
    """A created or deleted payment and the client's balance after the change."""

    payment: PaymentOut
    balance: str


class TripListItemOut(BaseModel):
    number: int
    departure_date: date
    purchased_heads: int
    revenue: str
    cost: str
    profit: str
    margin_pct: str | None  # profit / cost * 100


class TripPageOut(BaseModel):
    items: list[TripListItemOut]
    total: int


class TripPurchaseRowOut(BaseModel):
    type_label: str
    heads: int
    net_kg: str
    amount_kzt: str
    amount_uzs: str


class TripProductRowOut(BaseModel):
    product_name: str
    heads: int
    net_kg: str
    avg_price_uzs: str
    amount_uzs: str


class TripClientRowOut(BaseModel):
    client_name: str
    heads: int
    net_kg: str
    amount_uzs: str


class TripEconomicsRowOut(BaseModel):
    type_label: str
    purchased_heads: int
    sold_heads: int
    cost_per_kg: str | None
    avg_sale_price: str | None
    diff_per_kg: str | None


class TripSummaryOut(BaseModel):
    number: int
    departure_date: date
    arrival_date: date | None
    rate_kzt: str
    rate_usd: str
    note: str | None
    purchases: list[TripPurchaseRowOut]
    purchase_total: TripPurchaseRowOut
    expenses_uzs: str
    sales_by_product: list[TripProductRowOut]
    sales_by_client: list[TripClientRowOut]
    economics: list[TripEconomicsRowOut]
    revenue: str
    cost: str
    profit: str
    margin_pct: str | None


class DebtorOut(BaseModel):
    client_id: int
    name: str
    balance: str
    last_sale_date: date | None
    last_payment_date: date | None


class DebtorsOut(BaseModel):
    rows: list[DebtorOut]
    total_debt: str
    total_credit: str
    net: str


class ReportSentOut(BaseModel):
    filename: str


class UserOut(BaseModel):
    id: int
    telegram_id: int
    full_name: str
    username: str | None
    status: str
    status_label: str
    can_upload: bool
    can_view: bool


class UserUpdateIn(InputModel):
    """Only the fields sent are changed."""

    can_upload: bool | None = None
    can_view: bool | None = None
    status: UserStatus | None = None


# --- Trip form: raw values with template_spec keys and units; validated like an Excel file ---

_CELL = Annotated[str | None, Field(max_length=255)]
_NOTE = Annotated[str | None, Field(max_length=1000)]
MAX_TRIP_ROWS = 5000


def _row_model(name: str, fields: tuple[ColumnSpec, ...]) -> type[InputModel]:
    """A form row: one optional raw string per field, keyed like the workbook column."""
    # Free-text notes get the longer limit.
    columns: dict[str, Any] = {f.key: (_NOTE if f.key == "note" else _CELL, None) for f in fields}
    return create_model(name, __base__=InputModel, __module__=__name__, **columns)


TripHeaderIn = _row_model("TripHeaderIn", TRIP_FIELDS)
PurchaseIn = _row_model("PurchaseIn", PURCHASE_FIELDS)
ExpenseIn = _row_model("ExpenseIn", EXPENSE_FIELDS)
SaleIn = _row_model("SaleIn", SALE_FIELDS)
TripPaymentIn = _row_model("TripPaymentIn", PAYMENT_FIELDS)


class TripInput(InputModel):
    trip: TripHeaderIn
    purchases: list[PurchaseIn] = Field(default_factory=list, max_length=MAX_TRIP_ROWS)
    expenses: list[ExpenseIn] = Field(default_factory=list, max_length=MAX_TRIP_ROWS)
    sales: list[SaleIn] = Field(default_factory=list, max_length=MAX_TRIP_ROWS)
    payments: list[TripPaymentIn] = Field(default_factory=list, max_length=MAX_TRIP_ROWS)


class RowResultOut(BaseModel):
    net_kg: str | None = None
    amount_uzs: str
    paid_uzs: str | None = None  # sale rows: paid at the sale


class TotalsOut(BaseModel):
    revenue: str
    cost: str
    profit: str
    margin_pct: str | None


class TripPreviewOut(BaseModel):
    number: int
    replaces_existing: bool
    existing: TotalsOut | None = None  # current totals of the trip that would be replaced
    new_client_names: list[str]
    warnings: list[str]  # where the file's own totals differ from the bot's result
    purchased_heads: int
    purchased_net_kg: str
    purchases_uzs: str
    expenses_uzs: str
    sold_heads: int
    sold_net_kg: str
    sale_lines: int
    clients: int
    payments_count: int
    payments_uzs: str
    revenue: str
    cost: str
    profit: str
    margin_pct: str | None
    purchases: list[RowResultOut]
    expenses: list[RowResultOut]
    sales: list[RowResultOut]


class TripSavedOut(BaseModel):
    number: int


class UploadParsedOut(BaseModel):
    upload_id: int
    file_name: str
    warnings: list[str]
    input: TripInput
