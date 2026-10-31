"""Trip input -> ParsedTrip or a list of errors. No DB access; driven by template_spec.

The workbook reader produces a RawTrip; validate_trip() checks it. The Mini App form builds a
RawTrip from its fields, so Excel and the form share exactly the same validation.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook

from sheepbot.domain import calculations as calc
from sheepbot.domain.catalog import PRODUCT_CATALOG
from sheepbot.domain.enums import ANIMAL_TYPE_LABELS, CURRENCY_LABELS, AnimalType, Currency
from sheepbot.domain.formatting import parse_date
from sheepbot.excel.template_spec import (
    EXPENSES_SHEET,
    FIRST_DATA_ROW,
    PURCHASES_SHEET,
    SALES_SHEET,
    SHEET_PURCHASES,
    SHEET_SALES,
    TRIP_SHEET,
    ColumnKind,
    ColumnSpec,
    SheetSpec,
    normalize_header,
)

MAX_ERRORS = 50
MAX_ROWS = 5000

MSG_BAD_FILE = "Не удалось прочитать файл. Нужен Excel-файл .xlsx (заполненный шаблон)."
MSG_SHEET_MISSING = "лист не найден"
MSG_HEADER = "ожидается заголовок «{expected}», найдено «{found}»"
MSG_FIELD = "ожидается поле «{expected}», найдено «{found}»"
MSG_REQUIRED = "не заполнено"
MSG_INT = "ожидается целое число"
MSG_NUMBER = "ожидается число"
MSG_DATE = "ожидается дата в формате ДД.ММ.ГГГГ"
MSG_CHOICE = "недопустимое значение «{value}»; допустимо: {choices}"
MSG_GT = "должно быть больше {limit}"
MSG_GE = "должно быть не меньше {limit}"
MSG_NO_ROWS = "нет данных — заполните хотя бы одну строку"
MSG_TOO_MANY_ROWS = "слишком много строк (максимум {limit})"
MSG_HEADS_REQUIRED = "не заполнено (обязательно для туши {product})"
MSG_PURCHASE_NET = "скидка не меньше веса брутто — вес нетто не больше 0"
MSG_SALE_NET = "вес нетто не больше 0 (брутто − голов × {discount} кг)"

PRODUCTS = {p.code: p for p in PRODUCT_CATALOG}
ANIMAL_BY_LABEL = {label: animal for animal, label in ANIMAL_TYPE_LABELS.items()}
CURRENCY_BY_LABEL = {label: currency for currency, label in CURRENCY_LABELS.items()}


@dataclass(frozen=True, slots=True)
class ParseError:
    sheet: str | None
    row: int | None
    column: str | None
    message: str
    key: str | None = None  # template_spec column key, for mapping errors to form fields

    def __str__(self) -> str:
        parts = []
        if self.sheet:
            parts.append(f"Лист «{self.sheet}»")
        if self.row:
            parts.append(f"строка {self.row}")
        if self.column:
            parts.append(f"«{self.column}»")
        prefix = ", ".join(parts)
        return f"{prefix}: {self.message}" if prefix else self.message


@dataclass(frozen=True, slots=True)
class PurchaseRow:
    row_no: int
    date: date
    animal_type: AnimalType
    heads: int
    gross_kg: Decimal
    discount_kg: Decimal
    price_kzt: Decimal
    note: str | None


@dataclass(frozen=True, slots=True)
class ExpenseRow:
    row_no: int
    item: str
    qty: Decimal | None
    unit_price: Decimal
    currency: Currency
    note: str | None


@dataclass(frozen=True, slots=True)
class SaleRow:
    row_no: int
    day: int
    date: date
    client: str
    product_code: str
    heads: int | None
    gross_kg: Decimal
    price_thousand_uzs: Decimal
    note: str | None


@dataclass(frozen=True, slots=True)
class ParsedTrip:
    number: int
    departure_date: date
    arrival_date: date | None
    rate_kzt: Decimal
    rate_usd: Decimal
    note: str | None
    purchases: list[PurchaseRow]
    expenses: list[ExpenseRow]
    sales: list[SaleRow]


@dataclass(slots=True)
class ParseResult:
    trip: ParsedTrip | None
    errors: list[ParseError] = field(default_factory=list)
    too_many_errors: bool = False


RawRows = list[tuple[int, dict[str, Any]]]


@dataclass(slots=True)
class RawTrip:
    """Unconverted values keyed by template_spec column keys.

    `None` for a part means it could not be read (missing sheet or wrong headers) and is
    skipped; table rows carry their source row number.
    """

    trip: dict[str, Any] | None
    purchases: RawRows | None
    expenses: RawRows | None
    sales: RawRows | None


class _TooManyErrors(Exception):
    pass


class _Errors:
    def __init__(self) -> None:
        self.items: list[ParseError] = []
        self.truncated = False

    def add(
        self,
        sheet: str | None,
        row: int | None,
        column: ColumnSpec | None,
        message: str,
    ) -> None:
        if len(self.items) >= MAX_ERRORS:
            self.truncated = True
            raise _TooManyErrors
        header, key = (column.header, column.key) if column else (None, None)
        self.items.append(ParseError(sheet, row, header, message, key))


# --- cell conversion ---


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int | float):
        result = Decimal(str(value))
    elif isinstance(value, str):
        try:
            result = Decimal("".join(value.split()).replace(",", "."))
        except InvalidOperation:
            return None
    else:
        return None
    return result if result.is_finite() else None


def _to_int(value: Any) -> int | None:
    number = _to_decimal(value)
    if number is None or number != number.to_integral_value():
        return None
    return int(number)


def _to_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if len(text) == 10 and text[4] == "-":  # ISO dates from the Mini App form
            try:
                return date.fromisoformat(text)
            except ValueError:
                return None
        return parse_date(text)
    return None


def _to_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return " ".join(str(value).split())


def _choice_key(text: str) -> str:
    return " ".join(text.split()).casefold().replace("ё", "е")


def _match_choice(column: ColumnSpec, value: Any) -> str | None:
    key = _choice_key(_to_text(value))
    return next((c for c in column.choices if _choice_key(c) == key), None)


def _check_range(column: ColumnSpec, number: Decimal) -> str | None:
    if column.gt is not None and number <= column.gt:
        return MSG_GT.format(limit=column.gt)
    if column.ge is not None and number < column.ge:
        return MSG_GE.format(limit=column.ge)
    return None


def _convert(column: ColumnSpec, raw: Any) -> tuple[Any, str | None]:
    """Return (value, error message or None)."""
    if _is_empty(raw):
        return None, MSG_REQUIRED if column.required else None

    match column.kind:
        case ColumnKind.TEXT:
            return _to_text(raw), None
        case ColumnKind.DATE:
            parsed_date = _to_date(raw)
            return parsed_date, None if parsed_date else MSG_DATE
        case ColumnKind.CHOICE:
            choice = _match_choice(column, raw)
            if choice is None:
                return None, MSG_CHOICE.format(
                    value=_to_text(raw), choices=", ".join(column.choices)
                )
            return choice, None
        case ColumnKind.INT:
            number = _to_int(raw)
            if number is None:
                return None, MSG_INT
            return number, _check_range(column, Decimal(number))
        case ColumnKind.DECIMAL:
            decimal = _to_decimal(raw)
            if decimal is None:
                return None, MSG_NUMBER
            return decimal, _check_range(column, decimal)
    raise AssertionError(column.kind)


# --- workbook reading (raw values only) ---


def _rows(
    wb: Workbook, sheet_name: str, width: int, max_row: int | None = None
) -> Iterator[tuple[Any, ...]]:
    for values in wb[sheet_name].iter_rows(max_row=max_row, max_col=width, values_only=True):
        yield tuple(values) + (None,) * (width - len(values))


def _read_trip_sheet(wb: Workbook, sheet_name: str, errors: _Errors) -> dict[str, Any] | None:
    last_row = FIRST_DATA_ROW + len(TRIP_SHEET.columns) - 1
    rows = list(_rows(wb, sheet_name, 2, max_row=last_row))
    record: dict[str, Any] = {}
    ok = True
    for row_no, column in enumerate(TRIP_SHEET.columns, start=FIRST_DATA_ROW):
        label, raw = rows[row_no - 1] if row_no <= len(rows) else (None, None)
        if normalize_header(_to_text(label or "")) != normalize_header(column.header):
            found = _to_text(label) if label is not None else ""
            message = MSG_FIELD.format(expected=column.header, found=found)
            errors.add(TRIP_SHEET.name, row_no, None, message)
            ok = False
            continue
        record[column.key] = raw
    return record if ok else None


def _read_table(wb: Workbook, sheet_name: str, sheet: SheetSpec, errors: _Errors) -> RawRows | None:
    width = len(sheet.columns)
    rows = _rows(wb, sheet_name, width)
    header = next(rows, (None,) * width)
    header_ok = True
    for column, found in zip(sheet.columns, header, strict=True):
        if normalize_header(_to_text(found or "")) != normalize_header(column.header):
            found_text = _to_text(found) if found is not None else ""
            message = MSG_HEADER.format(expected=column.header, found=found_text)
            errors.add(sheet.name, 1, column, message)
            header_ok = False
    if not header_ok:
        return None

    records: RawRows = []
    for row_no, values in enumerate(rows, start=FIRST_DATA_ROW):
        if all(_is_empty(v) for v in values):
            break
        if len(records) >= MAX_ROWS:
            errors.add(sheet.name, None, None, MSG_TOO_MANY_ROWS.format(limit=MAX_ROWS))
            break
        records.append((row_no, {c.key: v for c, v in zip(sheet.columns, values, strict=True)}))
    return records


def _read_workbook(wb: Workbook, errors: _Errors) -> RawTrip:
    by_key = {normalize_header(name): name for name in wb.sheetnames}
    names: dict[str, str] = {}
    for spec in (TRIP_SHEET, PURCHASES_SHEET, EXPENSES_SHEET, SALES_SHEET):
        actual = by_key.get(normalize_header(spec.name))
        if actual is None:
            errors.add(spec.name, None, None, MSG_SHEET_MISSING)
        else:
            names[spec.name] = actual

    def table(spec: SheetSpec) -> RawRows | None:
        return _read_table(wb, names[spec.name], spec, errors) if spec.name in names else None

    trip = (
        _read_trip_sheet(wb, names[TRIP_SHEET.name], errors) if TRIP_SHEET.name in names else None
    )
    return RawTrip(trip, table(PURCHASES_SHEET), table(EXPENSES_SHEET), table(SALES_SHEET))


# --- validation (shared by the workbook and the Mini App form) ---


def _validate_record(
    sheet: SheetSpec, row_no: int | None, raw: dict[str, Any], errors: _Errors
) -> dict[str, Any] | None:
    record: dict[str, Any] = {}
    ok = True
    for index, column in enumerate(sheet.columns):
        value, message = _convert(column, raw.get(column.key))
        if message:
            # Key/value sheet: each field has its own row.
            row = row_no if row_no is not None else FIRST_DATA_ROW + index
            errors.add(sheet.name, row, column, message)
            ok = False
        record[column.key] = value
    return record if ok else None


def _validate_table(
    sheet: SheetSpec, rows: RawRows | None, errors: _Errors, need_rows: bool
) -> RawRows:
    if rows is None:
        return []
    if need_rows and not rows:
        errors.add(sheet.name, None, None, MSG_NO_ROWS)
    valid: RawRows = []
    for row_no, raw in rows:
        if (record := _validate_record(sheet, row_no, raw, errors)) is not None:
            valid.append((row_no, record))
    return valid


def _purchase_rows(records: RawRows, errors: _Errors) -> list[PurchaseRow]:
    result = []
    for row_no, r in records:
        if calc.purchase_net_kg(r["gross_kg"], r["discount_kg"]) <= 0:
            errors.add(
                SHEET_PURCHASES, row_no, PURCHASES_SHEET.column("discount_kg"), MSG_PURCHASE_NET
            )
            continue
        result.append(
            PurchaseRow(
                row_no=row_no,
                date=r["date"],
                animal_type=ANIMAL_BY_LABEL[r["animal_type"]],
                heads=r["heads"],
                gross_kg=r["gross_kg"],
                discount_kg=r["discount_kg"],
                price_kzt=r["price_kzt"],
                note=r["note"],
            )
        )
    return result


def _sale_rows(records: RawRows, errors: _Errors) -> list[SaleRow]:
    heads_column = SALES_SHEET.column("heads")
    result = []
    for row_no, r in records:
        product = PRODUCTS[r["product"]]
        heads = r["heads"]
        if product.animal_type is None:
            heads = None
        elif heads is None:
            message = MSG_HEADS_REQUIRED.format(product=product.code)
            errors.add(SHEET_SALES, row_no, heads_column, message)
            continue
        if calc.sale_net_kg(r["gross_kg"], heads, product.discount_per_head) <= 0:
            message = MSG_SALE_NET.format(discount=str(product.discount_per_head).replace(".", ","))
            errors.add(SHEET_SALES, row_no, SALES_SHEET.column("gross_kg"), message)
            continue
        result.append(
            SaleRow(
                row_no=row_no,
                day=r["day"],
                date=r["date"],
                client=r["client"],
                product_code=product.code,
                heads=heads,
                gross_kg=r["gross_kg"],
                price_thousand_uzs=r["price_thousand_uzs"],
                note=r["note"],
            )
        )
    return result


def _validate(raw: RawTrip, errors: _Errors) -> ParsedTrip | None:
    trip = _validate_record(TRIP_SHEET, None, raw.trip, errors) if raw.trip is not None else None
    purchases = _purchase_rows(
        _validate_table(PURCHASES_SHEET, raw.purchases, errors, True), errors
    )
    expenses = [
        ExpenseRow(
            row_no=row_no,
            item=r["item"],
            qty=r["qty"],
            unit_price=r["unit_price"],
            currency=CURRENCY_BY_LABEL[r["currency"]],
            note=r["note"],
        )
        for row_no, r in _validate_table(EXPENSES_SHEET, raw.expenses, errors, False)
    ]
    sales = _sale_rows(_validate_table(SALES_SHEET, raw.sales, errors, True), errors)

    if errors.items or trip is None:
        return None
    return ParsedTrip(
        number=trip["number"],
        departure_date=trip["departure_date"],
        arrival_date=trip["arrival_date"],
        rate_kzt=trip["rate_kzt"],
        rate_usd=trip["rate_usd"],
        note=trip["note"],
        purchases=purchases,
        expenses=expenses,
        sales=sales,
    )


def _result(errors: _Errors, trip: ParsedTrip | None) -> ParseResult:
    if errors.items:
        return ParseResult(None, errors.items, errors.truncated)
    return ParseResult(trip)


def validate_trip(raw: RawTrip) -> ParseResult:
    """Validate raw values (e.g. from the Mini App form) with the template rules."""
    errors = _Errors()
    trip = None
    try:
        trip = _validate(raw, errors)
    except _TooManyErrors:
        trip = None
    return _result(errors, trip)


def parse_trip_workbook(data: bytes) -> ParseResult:
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except Exception:  # openpyxl raises many error types for non-xlsx input
        return ParseResult(None, [ParseError(None, None, None, MSG_BAD_FILE)])

    errors = _Errors()
    trip = None
    try:
        trip = _validate(_read_workbook(wb, errors), errors)
    except _TooManyErrors:
        trip = None
    finally:
        wb.close()
    return _result(errors, trip)
