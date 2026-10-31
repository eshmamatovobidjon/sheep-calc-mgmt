"""Mini App trip form: same fields and units as the Excel template, same validation."""

from typing import Any

from sheepbot.api import texts
from sheepbot.api.errors import FieldErrors
from sheepbot.api.schemas import TripInput
from sheepbot.excel.parser import ParseResult, RawTrip, validate_trip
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
