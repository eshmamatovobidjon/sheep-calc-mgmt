"""Mini App trip form: same fields and units as the Excel template, same validation."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

from sheepbot.api import texts
from sheepbot.api.errors import FieldErrors
from sheepbot.api.schemas import (
    ExpenseIn,
    PurchaseIn,
    SaleIn,
    TripHeaderIn,
    TripInput,
    TripPaymentIn,
)
from sheepbot.db.models import Trip
from sheepbot.domain.calculations import THOUSAND
from sheepbot.domain.enums import (
    ANIMAL_TYPE_LABELS,
    CURRENCY_LABELS,
    PAYMENT_METHOD_LABELS,
    PaymentMethod,
)
from sheepbot.domain.trip_rows import (
    ExpenseRow,
    PaymentRow,
    PurchaseRow,
    SaleRow,
    ValidatedTrip,
)
from sheepbot.excel.parser import ParseResult, RawRow, RawTrip, validate_trip
from sheepbot.excel.template_spec import (
    EXPENSE_FIELDS,
    PAYMENT_FIELDS,
    PURCHASE_FIELDS,
    SALE_FIELDS,
    SHEET_PURCHASES,
    SHEET_TRIP,
    TRIP_FIELDS,
    ColumnKind,
    ColumnSpec,
)

# Form sections double as the sheet label of their rows, so errors map back to a field.
PURCHASES, EXPENSES, SALES, PAYMENTS = "purchases", "expenses", "sales", "payments"
SECTION_BY_SHEET = {
    PURCHASES: PURCHASES,
    SHEET_PURCHASES: PURCHASES,  # "no rows" error
    EXPENSES: EXPENSES,
    SALES: SALES,
    None: SALES,  # "no sales" error
    PAYMENTS: PAYMENTS,
}


def _rows(section: str, rows: list[Any]) -> list[RawRow]:
    return [RawRow(section, i + 1, row.model_dump()) for i, row in enumerate(rows)]


def raw_trip(body: TripInput) -> RawTrip:
    return RawTrip(
        trip=body.trip.model_dump(),
        purchases=_rows(PURCHASES, body.purchases),
        expenses=_rows(EXPENSES, body.expenses),
        sales=_rows(SALES, body.sales),
        cash=_rows(PAYMENTS, body.payments),
    )


def field_errors(result: ParseResult) -> dict[str, str]:
    """ParseErrors -> form paths: trip.rate_kzt, sales[3].gross_kg, or a whole section."""
    fields: dict[str, str] = {}
    for error in result.errors:
        if error.sheet == SHEET_TRIP:
            path = f"trip.{error.key}" if error.key else "trip"
        else:
            section = SECTION_BY_SHEET.get(error.sheet, "trip")
            if error.row is None or error.key is None:
                path = section
            else:
                path = f"{section}[{error.row - 1}].{error.key}"
        fields.setdefault(path, error.message)
    return fields


def validated(body: TripInput):
    """The ValidatedTrip, or FieldErrors with every problem mapped to its form field."""
    result = validate_trip(raw_trip(body))
    if result.trip is None:
        detail = texts.TRIP_INVALID_TRUNCATED if result.too_many_errors else texts.TRIP_INVALID
        raise FieldErrors(detail, field_errors(result))
    return result.trip


# --- back to the form: a parsed file or a stored trip ---


def _num(value: Decimal | None) -> str | None:
    """Plain decimal with a comma, no exponent or trailing zeros: Decimal('26.900') -> '26,9'."""
    if value is None:
        return None
    return format(value.normalize(), "f").replace(".", ",")


def _date(value: date | None) -> str | None:
    return None if value is None else value.isoformat()


def _thousands(uzs: int) -> str | None:
    return _num(Decimal(uzs) / THOUSAND) if uzs else None


_CHOICE_LABELS = {
    "animal_types": ANIMAL_TYPE_LABELS,
    "currencies": CURRENCY_LABELS,
    "methods": PAYMENT_METHOD_LABELS,
}


def _form_value(column: ColumnSpec, value: Any) -> str | None:
    """One record value as form text, by the column's kind."""
    if value is None:
        return None
    match column.kind:
        case ColumnKind.DECIMAL:
            return _num(value)
        case ColumnKind.DATE:
            return _date(value)
        case ColumnKind.INT:
            return str(value)
        case ColumnKind.CHOICE:
            labels = _CHOICE_LABELS.get(column.list_name or "")
            return labels[value] if labels else str(value)
        case _:
            return value


def _form_row(
    fields: tuple[ColumnSpec, ...],
    row: Any,
    attrs: dict[str, str] | None = None,
    custom: dict[str, Callable[[Any], str | None]] | None = None,
) -> dict[str, str | None]:
    """Form values of a record. `attrs` maps a field to a differently named record attribute;
    `custom` replaces the kind-driven conversion where the record is not a plain rendering."""
    attrs, custom = attrs or {}, custom or {}
    return {
        f.key: custom[f.key](row)
        if f.key in custom
        else _form_value(f, getattr(row, attrs.get(f.key, f.key)))
        for f in fields
    }


def input_from_parsed(parsed: ValidatedTrip) -> TripInput:
    """Normalized values (labels, product codes) in the form's units; row order kept."""
    return TripInput(
        trip=TripHeaderIn(**_form_row(TRIP_FIELDS, parsed)),
        purchases=[
            PurchaseIn(
                **_form_row(
                    PURCHASE_FIELDS,
                    p,
                    custom={
                        "discount_kg": lambda p: _num(p.discount_kg) if p.discount_kg else None
                    },
                )
            )
            for p in parsed.purchases
        ],
        expenses=[ExpenseIn(**_form_row(EXPENSE_FIELDS, e)) for e in parsed.expenses],
        sales=[
            SaleIn(
                **_form_row(
                    SALE_FIELDS,
                    s,
                    attrs={"product": "product_code", "discount_total_kg": "discount_kg"},
                    custom={
                        "paid_thousand_uzs": lambda s: _thousands(s.paid_uzs),
                        "discount_per_head": lambda s: None,
                    },
                )
            )
            for s in parsed.sales
        ],
        payments=[
            TripPaymentIn(**_form_row(PAYMENT_FIELDS, p, attrs={"payment_method": "method"}))
            for p in parsed.payments
        ],
    )


def parsed_from_trip(trip: Trip) -> ValidatedTrip:
    """A stored trip (children and payments loaded, ordered by row_no) as the parser would give it.

    The sale price goes back to thousand UZS per kg (exact: it is stored in whole so'm). Payments
    made at the sale come back as plain trip payments; cash-client payments are left out because
    saving recreates them. An expense saved without quantity comes back as quantity 1.
    """
    return ValidatedTrip(
        number=trip.number,
        departure_date=trip.departure_date,
        arrival_date=trip.arrival_date,
        rate_kzt=trip.rate_kzt,
        rate_usd=trip.rate_usd,
        note=trip.note,
        purchases=[
            PurchaseRow(p.date, p.animal_type, p.heads, p.gross_kg, p.discount_kg, p.price_kzt)
            for p in trip.purchases
        ],
        expenses=[
            ExpenseRow(e.item, e.qty, e.unit_price, e.currency, e.note) for e in trip.expenses
        ],
        sales=[
            SaleRow(
                day=s.day,
                date=s.date,
                client=s.client.name,
                product_code=s.product.code,
                heads=s.heads,
                gross_kg=s.gross_kg,
                price_thousand_uzs=Decimal(s.price_uzs_per_kg) / THOUSAND,
                discount_kg=s.discount_kg,
                paid_uzs=0,
                payment_method=PaymentMethod.CASH,
                note=s.note,
            )
            for s in trip.sales
        ],
        payments=[
            PaymentRow(p.date, p.client.name, p.amount_uzs, p.method, p.note)
            for p in sorted(trip.payments, key=lambda p: p.id)
            if not p.is_deleted and not p.client.is_system
        ],
    )
