"""Mini App trip form: same fields and units as the Excel template, same validation."""

from datetime import date
from decimal import Decimal
from typing import Any

from sheepbot.api import texts
from sheepbot.api.errors import FieldErrors
from sheepbot.api.schemas import ExpenseIn, PurchaseIn, SaleIn, TripHeaderIn, TripInput
from sheepbot.db.models import Trip
from sheepbot.domain.calculations import THOUSAND
from sheepbot.domain.enums import ANIMAL_TYPE_LABELS, CURRENCY_LABELS
from sheepbot.excel.parser import (
    ExpenseRow,
    ParsedTrip,
    ParseResult,
    PurchaseRow,
    RawTrip,
    SaleRow,
    validate_trip,
)
from sheepbot.excel.template_spec import (
    FIRST_DATA_ROW,
    SHEET_EXPENSES,
    SHEET_PURCHASES,
    SHEET_SALES,
)

SECTION_BY_SHEET = {
    SHEET_PURCHASES: "purchases",
    SHEET_EXPENSES: "expenses",
    SHEET_SALES: "sales",
}


def _rows(rows: list[Any]) -> list[tuple[int, dict[str, Any]]]:
    # Row numbers are kept spreadsheet-like so they mean the same as in an uploaded file.
    return [(FIRST_DATA_ROW + i, row.model_dump()) for i, row in enumerate(rows)]


def raw_trip(body: TripInput) -> RawTrip:
    return RawTrip(
        trip=body.trip.model_dump(),
        purchases=_rows(body.purchases),
        expenses=_rows(body.expenses),
        sales=_rows(body.sales),
    )


def field_errors(result: ParseResult) -> dict[str, str]:
    """ParseErrors -> form paths: trip.rate_kzt, sales[3].gross_kg, or a whole section."""
    fields: dict[str, str] = {}
    for error in result.errors:
        section = SECTION_BY_SHEET.get(error.sheet or "")
        if section is None:
            path = f"trip.{error.key}" if error.key else "trip"
        elif error.row is None or error.key is None:
            path = section
        else:
            path = f"{section}[{error.row - FIRST_DATA_ROW}].{error.key}"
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
                discount_kg=_num(p.discount_kg),
                price_kzt=_num(p.price_kzt),
                note=p.note,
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
                note=s.note,
            )
            for s in parsed.sales
        ],
    )


def parsed_from_trip(trip: Trip) -> ParsedTrip:
    """A stored trip (children loaded, ordered by row_no) as the parser would have produced it.

    The sale price goes back to thousand UZS per kg; the stored price is whole so'm, so this is
    exact. An expense saved without quantity comes back as quantity 1.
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
                p.row_no,
                p.date,
                p.animal_type,
                p.heads,
                p.gross_kg,
                p.discount_kg,
                p.price_kzt,
                p.note,
            )
            for p in trip.purchases
        ],
        expenses=[
            ExpenseRow(e.row_no, e.item, e.qty, e.unit_price, e.currency, e.note)
            for e in trip.expenses
        ],
        sales=[
            SaleRow(
                s.row_no,
                s.day,
                s.date,
                s.client.name,
                s.product.code,
                s.heads,
                s.gross_kg,
                Decimal(s.price_uzs_per_kg) / THOUSAND,
                s.note,
            )
            for s in trip.sales
        ],
    )
