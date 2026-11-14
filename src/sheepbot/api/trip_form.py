"""Mini App trip form: same fields and units as the Excel template, same validation."""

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
from sheepbot.excel.parser import (
    ExpenseRow,
    ParsedTrip,
    ParseResult,
    PaymentRow,
    PurchaseRow,
    RawRow,
    RawTrip,
    SaleRow,
    validate_trip,
)
from sheepbot.excel.template_spec import SHEET_PURCHASES, SHEET_TRIP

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
    """The ParsedTrip, or FieldErrors with every problem mapped to its form field."""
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


def input_from_parsed(parsed: ParsedTrip) -> TripInput:
    """Normalized values (labels, product codes) in the form's units; row order kept."""
    return TripInput(
        trip=TripHeaderIn(
            number=str(parsed.number),
            departure_date=_date(parsed.departure_date),
            arrival_date=_date(parsed.arrival_date),
            rate_kzt=_num(parsed.rate_kzt),
            rate_usd=_num(parsed.rate_usd),
            note=parsed.note,
        ),
        purchases=[
            PurchaseIn(
                date=_date(p.date),
                animal_type=ANIMAL_TYPE_LABELS[p.animal_type],
                heads=str(p.heads),
                gross_kg=_num(p.gross_kg),
                discount_kg=_num(p.discount_kg) if p.discount_kg else None,
                price_kzt=_num(p.price_kzt),
            )
            for p in parsed.purchases
        ],
        expenses=[
            ExpenseIn(
                item=e.item,
                qty=_num(e.qty),
                unit_price=_num(e.unit_price),
                currency=CURRENCY_LABELS[e.currency],
                note=e.note,
            )
            for e in parsed.expenses
        ],
        sales=[
            SaleIn(
                day=str(s.day),
                date=_date(s.date),
                client=s.client,
                product=s.product_code,
                heads=None if s.heads is None else str(s.heads),
                gross_kg=_num(s.gross_kg),
                price_thousand_uzs=_num(s.price_thousand_uzs),
                discount_per_head=None,
                discount_total_kg=_num(s.discount_kg),
                paid_thousand_uzs=_thousands(s.paid_uzs),
                payment_method=PAYMENT_METHOD_LABELS[s.payment_method],
                note=s.note,
            )
            for s in parsed.sales
        ],
        payments=[
            TripPaymentIn(
                date=_date(p.date),
                client=p.client,
                amount_uzs=str(p.amount_uzs),
                payment_method=PAYMENT_METHOD_LABELS[p.method],
                note=p.note,
            )
            for p in parsed.payments
        ],
    )


def parsed_from_trip(trip: Trip) -> ParsedTrip:
    """A stored trip (children and payments loaded, ordered by row_no) as the parser would give it.

    The sale price goes back to thousand UZS per kg (exact: it is stored in whole so'm). Payments
    made at the sale come back as plain trip payments; cash-client payments are left out because
    saving recreates them. An expense saved without quantity comes back as quantity 1.
    """
    return ParsedTrip(
        number=trip.number,
        departure_date=trip.departure_date,
        arrival_date=trip.arrival_date,
        rate_kzt=trip.rate_kzt,
        rate_usd=trip.rate_usd,
        note=trip.note,
        purchases=[
            PurchaseRow(
                p.row_no, p.date, p.animal_type, p.heads, p.gross_kg, p.discount_kg, p.price_kzt
            )
            for p in trip.purchases
        ],
        expenses=[
            ExpenseRow(e.row_no, e.item, e.qty, e.unit_price, e.currency, e.note)
            for e in trip.expenses
        ],
        sales=[
            SaleRow(
                row_no=s.row_no,
                sheet=SALES,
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
            PaymentRow(i, PAYMENTS, p.date, p.client.name, p.amount_uzs, p.method, p.note)
            for i, p in enumerate(sorted(trip.payments, key=lambda p: p.id), start=1)
            if not p.is_deleted and not p.client.is_system
        ],
    )
