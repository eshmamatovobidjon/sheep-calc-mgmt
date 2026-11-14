"""Trip workbook (v2) or form values -> ParsedTrip, or a list of errors. No DB access.

The workbook reader produces a RawTrip with unconverted values keyed by template_spec column
keys; validate_trip() checks it. The Mini App form builds a RawTrip from its fields, so Excel
and the form share exactly the same validation. Computed (formula) columns are never read,
except the cached totals, which are kept to cross-check the bot's own numbers.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.workbook.workbook import Workbook

from sheepbot.domain import calculations as calc
from sheepbot.domain.catalog import find_product, product_key
from sheepbot.domain.enums import (
    ANIMAL_TYPE_LABELS,
    CURRENCY_LABELS,
    PAYMENT_METHOD_LABELS,
    AnimalType,
    Currency,
    PaymentMethod,
)
from sheepbot.domain.formatting import parse_date
from sheepbot.excel import template_spec as spec
from sheepbot.excel.template_spec import ColumnKind, ColumnSpec, TableSpec, normalize_header

MAX_ERRORS = 50

MSG_BAD_FILE = "Не удалось прочитать файл. Нужен Excel-файл .xlsx (заполненный шаблон)."
MSG_SHEET_MISSING = "лист не найден"
MSG_NO_DAY_SHEETS = "нет листов продаж «1-кун», «2-кун» …"
MSG_DAY_DUPLICATE = "день {day} повторяется на нескольких листах"
MSG_HEADER = "ожидается заголовок «{expected}», найдено «{found}»"
MSG_FIELD = "ожидается поле «{expected}», найдено «{found}»"
MSG_REQUIRED = "не заполнено"
MSG_INT = "ожидается целое число"
MSG_NUMBER = "ожидается число"
MSG_DATE = "ожидается дата в формате ДД.ММ.ГГГГ"
MSG_CHOICE = "недопустимое значение «{value}»; допустимо: {choices}"
MSG_GT = "должно быть больше {limit}"
MSG_GE = "должно быть не меньше {limit}"
MSG_NO_PURCHASES = "нет данных о закупе — заполните хотя бы одну строку"
MSG_NO_SALES = "нет данных о продажах — заполните хотя бы одну строку на листе дня"
MSG_HEADS_REQUIRED = "не заполнено (обязательно для туши {product})"
MSG_PRICE_REQUIRED = "не заполнено (обязательно для туши {product})"
MSG_PURCHASE_NET = "скидка не меньше веса брутто — вес нетто не больше 0"
MSG_PURCHASE_SIGN = "голов и вес должны быть оба положительными или оба отрицательными (возврат)"
MSG_NOT_ZERO = "не должно быть 0"
MSG_SALE_NET = "вес нетто не больше 0 (скидка {discount} кг)"
MSG_BYPRODUCT_ONLY = "на этом листе допустимы только субпродукты"

CURRENCY_BY_LABEL = {label: currency for currency, label in CURRENCY_LABELS.items()}
ANIMAL_BY_LABEL = {label: animal for animal, label in ANIMAL_TYPE_LABELS.items()}
METHOD_BY_LABEL = {label: method for method, label in PAYMENT_METHOD_LABELS.items()}
BYPRODUCT_DEFAULT_DAY = 1  # when no day sheet has an earlier date
PURCHASE_INPUT_COLUMNS = (
    *(c for c in spec.PURCHASE_COLUMNS if not c.computed),
    spec.ANIMAL_TYPE_COLUMN,
)
DAY_DATE_ROW, DAY_DATE_COL = coordinate_to_tuple(spec.DAY_DATE_CELL)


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
    sheet: str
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
    row_no: int
    sheet: str
    date: date
    client: str
    amount_uzs: int
    method: PaymentMethod
    note: str | None


class FileTotalKind(StrEnum):
    DAY_AMOUNT = "day_amount"  # ref = sheet name, thousand UZS
    PURCHASE_KZT = "purchase_kzt"  # ref = animal type value, KZT
    EXPENSES_UZS = "expenses_uzs"  # ref = "", UZS


@dataclass(frozen=True, slots=True)
class FileTotal:
    """A total as Excel last calculated it; compared with the bot's own result."""

    kind: FileTotalKind
    ref: str
    value: Decimal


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
    payments: list[PaymentRow]
    file_totals: list[FileTotal] = field(default_factory=list)


@dataclass(slots=True)
class ParseResult:
    trip: ParsedTrip | None
    errors: list[ParseError] = field(default_factory=list)
    too_many_errors: bool = False


@dataclass(frozen=True, slots=True)
class RawRow:
    sheet: str
    row_no: int
    values: dict[str, Any]


@dataclass(slots=True)
class RawTrip:
    """Unconverted values keyed by template_spec column keys.

    A table that is `None` could not be read (missing sheet or wrong headers) and is skipped.
    Purchase rows carry `animal_type` (a type label); sale rows carry `day` and `date`.
    """

    trip: dict[str, Any] | None
    purchases: list[RawRow] | None
    expenses: list[RawRow] | None
    sales: list[RawRow] | None
    byproducts: list[RawRow] | None = field(default_factory=list)
    bank: list[RawRow] | None = field(default_factory=list)
    cash: list[RawRow] | None = field(default_factory=list)
    file_totals: list[FileTotal] = field(default_factory=list)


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


def _match_choice(column: ColumnSpec, value: Any) -> str | None:
    key = product_key(_to_text(value))
    return next((c for c in column.choices if product_key(c) == key), None)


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

Grid = list[tuple[Any, ...]]


def _grid(wb: Workbook, sheet_name: str, max_row: int, max_col: int) -> Grid:
    ws = wb[sheet_name]
    rows = ws.iter_rows(max_row=max_row, max_col=max_col, values_only=True)
    return [tuple(r) + (None,) * (max_col - len(r)) for r in rows]


def _cell(grid: Grid, row: int, col: int) -> Any:
    return grid[row - 1][col - 1] if row <= len(grid) and col <= len(grid[row - 1]) else None


def _max_col(table: TableSpec) -> int:
    return table.first_col + len(table.columns) - 1


def _read_trip_sheet(grid: Grid, sheet_name: str, errors: _Errors) -> dict[str, Any] | None:
    record: dict[str, Any] = {}
    ok = True
    for row_no, column in enumerate(spec.TRIP_COLUMNS, start=spec.TRIP_FIRST_ROW):
        label = _cell(grid, row_no, 1)
        if normalize_header(_to_text(label or "")) != normalize_header(column.header):
            found = _to_text(label) if label is not None else ""
            message = MSG_FIELD.format(expected=column.header, found=found)
            errors.add(sheet_name, row_no, None, message)
            ok = False
            continue
        record[column.key] = _cell(grid, row_no, spec.TRIP_VALUE_COL)
    return record if ok else None


def _headers_ok(grid: Grid, table: TableSpec, label: str, errors: _Errors) -> bool:
    ok = True
    for column in table.columns:
        found = _cell(grid, table.header_row, table.col_no(column.key))
        if normalize_header(_to_text(found or "")) != normalize_header(column.header):
            found_text = _to_text(found) if found is not None else ""
            message = MSG_HEADER.format(expected=column.header, found=found_text)
            errors.add(label, table.header_row, column, message)
            ok = False
    return ok


def _read_rows(
    grid: Grid, table: TableSpec, label: str, extra: dict[str, Any] | None = None
) -> list[RawRow]:
    rows = []
    inputs = table.input_columns
    for row_no in table.rows:
        values = {c.key: _cell(grid, row_no, table.col_no(c.key)) for c in inputs}
        if all(_is_empty(v) for v in values.values()):
            continue
        rows.append(RawRow(label, row_no, {**values, **(extra or {})}))
    return rows


def _cached_total(grid: Grid, table: TableSpec, key: str) -> Decimal | None:
    if table.total_row is None:
        return None
    return _to_decimal(_cell(grid, table.total_row, table.col_no(key)))


def _sheet_names(wb: Workbook) -> dict[str, str]:
    return {normalize_header(name): name for name in wb.sheetnames}


def _read_simple_table(
    wb: Workbook, names: dict[str, str], table: TableSpec, errors: _Errors, required: bool
) -> list[RawRow] | None:
    actual = names.get(normalize_header(table.sheet))
    if actual is None:
        if required:
            errors.add(table.sheet, None, None, MSG_SHEET_MISSING)
            return None
        return []
    grid = _grid(wb, actual, table.last_row, _max_col(table))
    if not _headers_ok(grid, table, actual, errors):
        return None
    return _read_rows(grid, table, actual)


def _read_purchases(
    wb: Workbook, names: dict[str, str], errors: _Errors, totals: list[FileTotal]
) -> list[RawRow] | None:
    actual = names.get(normalize_header(spec.SHEET_PURCHASES))
    if actual is None:
        errors.add(spec.SHEET_PURCHASES, None, None, MSG_SHEET_MISSING)
        return None
    max_col = max(_max_col(b.table) for b in spec.PURCHASE_BLOCKS)
    max_row = max(b.table.total_row or b.table.last_row for b in spec.PURCHASE_BLOCKS)
    grid = _grid(wb, actual, max_row, max_col)
    rows: list[RawRow] = []
    ok = True
    for block in spec.PURCHASE_BLOCKS:
        label = f"{actual} ({block.title})"
        if not _headers_ok(grid, block.table, label, errors):
            ok = False
            continue
        rows += _read_rows(
            grid, block.table, label, {"animal_type": ANIMAL_TYPE_LABELS[block.animal_type]}
        )
        if (value := _cached_total(grid, block.table, "amount_kzt")) is not None:
            totals.append(FileTotal(FileTotalKind.PURCHASE_KZT, block.animal_type.value, value))
    return rows if ok else None


def _read_days(wb: Workbook, errors: _Errors, totals: list[FileTotal]) -> list[RawRow] | None:
    days: dict[int, str] = {}
    for name in wb.sheetnames:
        if (day := spec.day_sheet_number(name)) is None:
            continue
        if day in days:
            errors.add(name, None, None, MSG_DAY_DUPLICATE.format(day=day))
            continue
        days[day] = name
    if not days:
        errors.add(None, None, None, MSG_NO_DAY_SHEETS)
        return None

    table = spec.DAY_TABLE
    rows: list[RawRow] = []
    ok = True
    for day in sorted(days):
        name = days[day]
        grid = _grid(wb, name, table.total_row or table.last_row, _max_col(table))
        if not _headers_ok(grid, table, name, errors):
            ok = False
            continue
        if (value := _cached_total(grid, table, "amount")) is not None:
            totals.append(FileTotal(FileTotalKind.DAY_AMOUNT, name, value))
        sheet_rows = _read_rows(grid, table, name)
        if not sheet_rows:
            continue
        raw_date = _cell(grid, DAY_DATE_ROW, DAY_DATE_COL)
        day_date, message = _convert(spec.DAY_DATE_COLUMN, raw_date)
        if message:
            errors.add(name, DAY_DATE_ROW, spec.DAY_DATE_COLUMN, message)
            ok = False
            continue
        for row in sheet_rows:
            row.values["day"] = day
            row.values["date"] = day_date
        rows += sheet_rows
    return rows if ok else None


def _read_workbook(wb: Workbook, errors: _Errors) -> RawTrip:
    names = _sheet_names(wb)
    totals: list[FileTotal] = []

    trip = None
    if (actual := names.get(normalize_header(spec.SHEET_TRIP))) is None:
        errors.add(spec.SHEET_TRIP, None, None, MSG_SHEET_MISSING)
    else:
        grid = _grid(wb, actual, spec.TRIP_FIRST_ROW + len(spec.TRIP_COLUMNS) - 1, 2)
        trip = _read_trip_sheet(grid, actual, errors)

    purchases = _read_purchases(wb, names, errors, totals)
    expenses = _read_simple_table(wb, names, spec.EXPENSES_TABLE, errors, required=True)
    if expenses is not None and (actual := names.get(normalize_header(spec.SHEET_EXPENSES))):
        table = spec.EXPENSES_TABLE
        grid = _grid(wb, actual, table.total_row or table.last_row, _max_col(table))
        if (value := _cached_total(grid, table, "amount_uzs")) is not None:
            totals.append(FileTotal(FileTotalKind.EXPENSES_UZS, "", value))
    sales = _read_days(wb, errors, totals)
    return RawTrip(
        trip,
        purchases,
        expenses,
        sales,
        _read_simple_table(wb, names, spec.BYPRODUCTS_TABLE, errors, required=False),
        _read_simple_table(wb, names, spec.BANK_TABLE, errors, required=False),
        _read_simple_table(wb, names, spec.CASH_TABLE, errors, required=False),
        totals,
    )


# --- validation (shared by the workbook and the Mini App form) ---

Converted = list[tuple[RawRow, dict[str, Any]]]


def _convert_record(
    columns: Sequence[ColumnSpec],
    sheet: str,
    row_no: int | None,
    raw: dict[str, Any],
    errors: _Errors,
) -> dict[str, Any] | None:
    record: dict[str, Any] = {}
    ok = True
    for index, column in enumerate(columns):
        value, message = _convert(column, raw.get(column.key))
        if message:
            # Key/value sheet: each field has its own row.
            row = row_no if row_no is not None else spec.TRIP_FIRST_ROW + index
            errors.add(sheet, row, column, message)
            ok = False
        record[column.key] = value
    return record if ok else None


def _convert_rows(
    columns: Sequence[ColumnSpec], rows: list[RawRow] | None, errors: _Errors
) -> Converted:
    if rows is None:
        return []
    converted: Converted = []
    for row in rows:
        record = _convert_record(columns, row.sheet, row.row_no, row.values, errors)
        if record is not None:
            converted.append((row, record))
    return converted


def _purchase_rows(
    rows: list[RawRow] | None, errors: _Errors, default_date: date | None
) -> list[PurchaseRow]:
    """A blank date takes the previous row's date in the same block, else the departure date."""
    table = spec.PURCHASE_BLOCKS[0].table
    last_date: dict[str, date | None] = {}
    result = []
    for row, r in _convert_rows(PURCHASE_INPUT_COLUMNS, rows, errors):
        on = r["date"] or last_date.get(row.sheet) or default_date
        if on is None:
            errors.add(row.sheet, row.row_no, table.column("date"), MSG_REQUIRED)
            continue
        last_date[row.sheet] = on
        heads, gross = r["heads"], r["gross_kg"]
        discount = r["discount_kg"] or Decimal(0)
        if heads == 0:
            errors.add(row.sheet, row.row_no, table.column("heads"), MSG_NOT_ZERO)
        elif gross == 0:
            errors.add(row.sheet, row.row_no, table.column("gross_kg"), MSG_NOT_ZERO)
        elif (heads < 0) != (gross < 0):
            errors.add(row.sheet, row.row_no, table.column("heads"), MSG_PURCHASE_SIGN)
        elif calc.purchase_net_kg(gross, discount) * gross <= 0:
            errors.add(row.sheet, row.row_no, table.column("discount_kg"), MSG_PURCHASE_NET)
        else:
            result.append(
                PurchaseRow(
                    row_no=row.row_no,
                    date=on,
                    animal_type=ANIMAL_BY_LABEL[r["animal_type"]],
                    heads=heads,
                    gross_kg=gross,
                    discount_kg=discount,
                    price_kzt=r["price_kzt"],
                )
            )
    return result


def _method(label: str | None, default: PaymentMethod) -> PaymentMethod:
    return METHOD_BY_LABEL[label] if label else default


def _paid_uzs(thousand: Decimal | None) -> int:
    return calc.round_uzs((thousand or Decimal(0)) * calc.THOUSAND)


def _sale_row(row: RawRow, r: dict[str, Any], day: int, errors: _Errors) -> SaleRow | None:
    table = spec.DAY_TABLE
    product = find_product(r["product"])
    assert product is not None  # a validated choice
    heads = r["heads"] if product.animal_type is not None else None
    price = r["price_thousand_uzs"]
    if product.animal_type is not None:
        if heads is None:
            message = MSG_HEADS_REQUIRED.format(product=product.code)
            errors.add(row.sheet, row.row_no, table.column("heads"), message)
            return None
        if not price:
            message = MSG_PRICE_REQUIRED.format(product=product.code)
            errors.add(row.sheet, row.row_no, table.column("price_thousand_uzs"), message)
            return None

    discount = r.get("discount_total_kg")
    if discount is None and r.get("discount_per_head") is not None:
        discount = calc.round_kg((heads or 0) * r["discount_per_head"])
    effective = (
        discount
        if discount is not None
        else calc.default_sale_discount_kg(heads, product.discount_per_head)
    )
    if calc.sale_net_kg(r["gross_kg"], effective) <= 0:
        message = MSG_SALE_NET.format(discount=str(effective).replace(".", ","))
        errors.add(row.sheet, row.row_no, table.column("gross_kg"), message)
        return None
    return SaleRow(
        row_no=row.row_no,
        sheet=row.sheet,
        day=day,
        date=r["date"],
        client=r["client"],
        product_code=product.code,
        heads=heads,
        gross_kg=r["gross_kg"],
        price_thousand_uzs=price or Decimal(0),
        discount_kg=discount,
        paid_uzs=_paid_uzs(r["paid_thousand_uzs"]),
        payment_method=_method(r["payment_method"], PaymentMethod.CASH),
        note=r["note"],
    )


def _sale_rows(
    day_rows: list[RawRow] | None, byproduct_rows: list[RawRow] | None, errors: _Errors
) -> list[SaleRow]:
    day_columns = [*spec.DAY_TABLE.input_columns, spec.DAY_NUMBER_COLUMN, spec.DAY_DATE_COLUMN]
    sales = [
        sale
        for row, r in _convert_rows(day_columns, day_rows, errors)
        if (sale := _sale_row(row, r, r["day"], errors)) is not None
    ]
    day_dates = {s.day: s.date for s in sales}

    by_columns = spec.BYPRODUCTS_TABLE.input_columns
    by_table = spec.BYPRODUCTS_TABLE
    for row, r in _convert_rows(by_columns, byproduct_rows, errors):
        product = find_product(r["product"])
        assert product is not None
        if product.animal_type is not None:
            errors.add(row.sheet, row.row_no, by_table.column("product"), MSG_BYPRODUCT_ONLY)
            continue
        day = _day_for_date(day_dates, r["date"])
        sale = _sale_row(row, {**r, "heads": None}, day, errors)
        if sale is not None:
            sales.append(sale)
    return sales


def _day_for_date(day_dates: dict[int, date], on: date) -> int:
    """The latest day whose date is not after `on`; the first day (or 1) otherwise."""
    earlier = [d for d, dt in day_dates.items() if dt <= on]
    if earlier:
        return max(earlier)
    return min(day_dates, default=BYPRODUCT_DEFAULT_DAY)


def _payment_rows(
    bank: list[RawRow] | None, cash: list[RawRow] | None, errors: _Errors
) -> list[PaymentRow]:
    result = []
    for row, r in _convert_rows(spec.BANK_TABLE.input_columns, bank, errors):
        result.append(
            PaymentRow(
                row.row_no,
                row.sheet,
                r["date"],
                r["client"],
                r["amount_uzs"],
                PaymentMethod.BANK,
                r["payer"],
            )
        )
    for row, r in _convert_rows(spec.CASH_TABLE.input_columns, cash, errors):
        method = _method(r["payment_method"], PaymentMethod.CASH)
        result.append(
            PaymentRow(
                row.row_no,
                row.sheet,
                r["date"],
                r["client"],
                r["amount_uzs"],
                method,
                r["note"],
            )
        )
    return result


def _validate(raw: RawTrip, errors: _Errors) -> ParsedTrip | None:
    trip = (
        _convert_record(spec.TRIP_COLUMNS, spec.SHEET_TRIP, None, raw.trip, errors)
        if raw.trip is not None
        else None
    )
    purchases = _purchase_rows(
        raw.purchases, errors, trip["departure_date"] if trip is not None else None
    )
    if raw.purchases is not None and not raw.purchases:
        errors.add(spec.SHEET_PURCHASES, None, None, MSG_NO_PURCHASES)
    expenses = [
        ExpenseRow(
            row_no=row.row_no,
            item=r["item"],
            qty=r["qty"],
            unit_price=r["unit_price"],
            currency=CURRENCY_BY_LABEL[r["currency"]],
            note=r["note"],
        )
        for row, r in _convert_rows(spec.EXPENSES_TABLE.input_columns, raw.expenses, errors)
    ]
    sales = _sale_rows(raw.sales, raw.byproducts, errors)
    if raw.sales is not None and not raw.sales and not raw.byproducts:
        errors.add(None, None, None, MSG_NO_SALES)
    payments = _payment_rows(raw.bank, raw.cash, errors)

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
        payments=payments,
        file_totals=raw.file_totals,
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
