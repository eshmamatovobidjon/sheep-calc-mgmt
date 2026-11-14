"""Builds the v2 trip workbook from template_spec, optionally filled with data."""

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from sheepbot.domain.enums import AnimalType
from sheepbot.excel import template_spec as spec
from sheepbot.excel.template_spec import (
    PURCHASE_BLOCKS,
    ColumnKind,
    ColumnSpec,
    TableSpec,
)

Row = Mapping[str, Any]

DATE_FORMAT = "DD.MM.YYYY"
KG_FORMAT = "0.0"
AMOUNT_FORMAT = "#,##0.0"
UZS_FORMAT = "#,##0"
HEADER_FONT = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="DDEBF7")
COMPUTED_FILL = PatternFill("solid", fgColor="EFEFEF")
HINT_FONT = Font(italic=True, color="666666")
THOUSAND_HINT = "Цены и суммы — в тысячах сум (109 = 109 000 сум/кг). Серые столбцы считаются сами."


@dataclass(slots=True)
class DayData:
    date: dt.date | None = None
    rows: Sequence[Row] = ()


@dataclass(slots=True)
class TemplateData:
    """Records keyed by column key (see template_spec); empty by default = blank template."""

    trip: Row = field(default_factory=dict)
    purchases: Mapping[AnimalType, Sequence[Row]] = field(default_factory=dict)
    expenses: Sequence[Row] = ()
    days: Mapping[int, DayData] = field(default_factory=dict)
    byproducts: Sequence[Row] = ()
    bank: Sequence[Row] = ()
    cash: Sequence[Row] = ()
    clients: Sequence[str] = ()


def _ref(sheet: str, letter: str, row: int) -> str:
    return f"{quote_sheetname(sheet)}!{letter}{row}"


def _number_format(column: ColumnSpec) -> str | None:
    if column.kind is ColumnKind.DATE:
        return DATE_FORMAT
    if column.key.endswith("_kg") and column.kind is ColumnKind.DECIMAL:
        return KG_FORMAT
    if column.key.endswith("_uzs") and column.kind is ColumnKind.INT:
        return UZS_FORMAT
    if column.computed and column.kind is ColumnKind.DECIMAL:
        return AMOUNT_FORMAT
    return None


def _hint(ws: Worksheet, text: str) -> None:
    ws["A1"] = text
    ws["A1"].font = HINT_FONT


def _add_list_validation(ws: Worksheet, column: ColumnSpec, letter: str, table: TableSpec) -> None:
    assert column.list_name is not None
    strict = column.kind is ColumnKind.CHOICE
    validation = DataValidation(
        type="list",
        formula1=spec.LISTS[column.list_name].source_range,
        allow_blank=True,
        showErrorMessage=True,
        errorStyle="stop" if strict else "warning",
        errorTitle=spec.CHOICE_ERROR_TITLE if strict else spec.CLIENT_WARNING_TITLE,
        error=spec.CHOICE_ERROR if strict else spec.CLIENT_WARNING,
    )
    validation.add(f"{letter}{table.first_row}:{letter}{table.last_row}")
    ws.add_data_validation(validation)


def _fill_table(ws: Worksheet, table: TableSpec, rows: Sequence[Row], freeze: bool = True) -> None:
    letters = {c.key: table.letter(c.key) for c in table.columns}
    for column in table.columns:
        letter = letters[column.key]
        header = ws.cell(table.header_row, table.col_no(column.key), column.display_header)
        header.font = HEADER_FONT
        header.fill = HEADER_FILL
        header.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[letter].width = column.width
        if column.list_name:
            _add_list_validation(ws, column, letter, table)

    for r in table.rows:
        record = rows[r - table.first_row] if r - table.first_row < len(rows) else {}
        for column in table.columns:
            cell = ws.cell(r, table.col_no(column.key))
            if fmt := _number_format(column):
                cell.number_format = fmt
            if column.formula:
                cell.value = column.formula.format(row=r, **letters)
                cell.fill = COMPUTED_FILL
            elif (value := record.get(column.key)) is not None:
                cell.value = value

    if table.total_row:
        label = ws.cell(table.total_row, table.first_col, "итого")
        label.font = HEADER_FONT
        for column in table.columns:
            if column.key in spec.TOTAL_KEYS:
                letter = letters[column.key]
                cell = ws[f"{letter}{table.total_row}"]
                cell.value = f"=SUM({letter}{table.first_row}:{letter}{table.last_row})"
                cell.font = HEADER_FONT
                cell.number_format = _number_format(column) or "General"
    if freeze:  # setting it twice leaves duplicate <selection> elements, which Excel repairs
        ws.freeze_panes = ws.cell(table.header_row + 1, 1)


def _fill_instructions(ws: Worksheet) -> None:
    ws.column_dimensions["A"].width = 110
    for row, line in enumerate(spec.instruction_lines(), start=1):
        cell = ws.cell(row, 1, line.removeprefix("# "))
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if line.startswith("# "):
            cell.font = Font(bold=True, size=12)


def _fill_trip(ws: Worksheet, values: Row) -> None:
    for col, header in enumerate(spec.TRIP_HEADERS, start=1):
        cell = ws.cell(1, col, header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 22
    for row, column in enumerate(spec.TRIP_COLUMNS, start=spec.TRIP_FIRST_ROW):
        ws.cell(row, 1, column.display_header).font = HEADER_FONT
        cell = ws.cell(row, spec.TRIP_VALUE_COL)
        if fmt := _number_format(column):
            cell.number_format = fmt
        if (value := values.get(column.key)) is not None:
            cell.value = value
    ws.freeze_panes = "A2"


def _fill_purchases(ws: Worksheet, purchases: Mapping[AnimalType, Sequence[Row]]) -> None:
    _hint(ws, "Закуп в Казахстане: цена — тенге за 1 кг, скидка — кг на всю партию.")
    for block in PURCHASE_BLOCKS:
        title = ws.cell(spec.PURCHASE_TITLE_ROW, block.table.first_col, block.title)
        title.font = Font(bold=True, size=12)
        _fill_table(ws, block.table, purchases.get(block.animal_type, ()), freeze=False)
        spacer = get_column_letter(block.table.first_col + len(block.table.columns))
        ws.column_dimensions[spacer].width = 3
    ws.freeze_panes = "A4"


def _fill_day(ws: Worksheet, day: int, data: DayData) -> None:
    _hint(ws, THOUSAND_HINT)
    ws[spec.DAY_TITLE_CELL] = spec.DAY_SHEET_NAME.format(day=day)
    ws[spec.DAY_TITLE_CELL].font = Font(bold=True, size=12)
    ws[spec.DAY_DATE_LABEL_CELL] = spec.DAY_DATE_LABEL
    ws[spec.DAY_DATE_CELL] = data.date
    ws[spec.DAY_DATE_CELL].number_format = DATE_FORMAT
    _fill_table(ws, spec.DAY_TABLE, data.rows)


def _fill_lists(ws: Worksheet) -> None:
    ws["A1"] = spec.TEMPLATE_VERSION
    for item in spec.LISTS.values():
        if item.sheet != spec.SHEET_LISTS:
            continue
        ws[f"{item.column}1"] = item.header
        for row, value in enumerate(item.values, start=item.first_row):
            ws[f"{item.column}{row}"] = value
        ws.column_dimensions[item.column].width = 20
    ws.sheet_state = "hidden"


def _fill_clients(ws: Worksheet, names: Sequence[str]) -> None:
    table = spec.CLIENTS_TABLE
    records = [{"id": f"{i:04d}", "name": name} for i, name in enumerate(names, start=1)]
    _fill_table(ws, table, records)


# --- formula-only summary sheets ---


def _fill_summary(ws: Worksheet, day_count: int) -> None:
    _hint(ws, "Итоги рейса. Только формулы: бот этот лист не читает.")
    headers = ("Кун", "Тарози кг", "Тоза кг", "Суммаси", "Туланган", "Карзи", "Куй сони")
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(3, col, header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        ws.column_dimensions[get_column_letter(col)].width = 18

    day = spec.DAY_TABLE
    total = day.total_row
    assert total is not None
    keys = ("gross_kg", "net_kg", "amount", "paid_thousand_uzs", "debt", "heads")
    row = 4
    for n in range(1, day_count + 1):
        sheet = spec.DAY_SHEET_NAME.format(day=n)
        ws.cell(row, 1, sheet)
        for col, key in enumerate(keys, start=2):
            ws.cell(row, col, f"={_ref(sheet, day.letter(key), total)}")
        row += 1

    by = spec.BYPRODUCTS_TABLE
    by_total = by.total_row
    assert by_total is not None
    ws.cell(row, 1, "Збой")
    by_keys = {"gross_kg": 2, "amount": 4, "paid_thousand_uzs": 5, "debt": 6}
    for key, col in by_keys.items():
        ws.cell(row, col, f"={_ref(spec.SHEET_BYPRODUCTS, by.letter(key), by_total)}")
    last = row
    row += 1

    ws.cell(row, 1, "Итого").font = HEADER_FONT
    for col in range(2, 8):
        letter = get_column_letter(col)
        ws.cell(row, col, f"=SUM({letter}4:{letter}{last})").font = HEADER_FONT
    totals_row = row

    row += 2
    purchase_kzt = "+".join(
        _ref(spec.SHEET_PURCHASES, b.table.letter("amount_kzt"), b.table.total_row or 0)
        for b in PURCHASE_BLOCKS
    )
    expenses = spec.EXPENSES_TABLE
    expenses_total = _ref(
        spec.SHEET_EXPENSES, expenses.letter("amount_uzs"), expenses.total_row or 0
    )
    lines = (
        ("Закуп, KZT", f"={purchase_kzt}"),
        ("Закуп, сум", f"=B{row}*{spec.RATE_KZT_REF}"),
        ("Расходы, сум", f"={expenses_total}"),
        ("Продажи, сум (с субпродуктами)", f"=D{totals_row}*1000"),
        ("Фойда, сум", f"=B{row + 3}-B{row + 1}-B{row + 2}"),
    )
    for i, (label, formula) in enumerate(lines):
        ws.cell(row + i, 1, label).font = HEADER_FONT
        cell = ws.cell(row + i, 2, formula)
        cell.number_format = UZS_FORMAT


def _fill_costs(ws: Worksheet) -> None:
    _hint(ws, "Себестоимость по видам: расходы делятся по доле закупа. Только формулы.")
    headers = (
        "Тури",
        "Qo'y soni",
        "Tarozida chiqqani",
        "Toza kg",
        "Summa KZT",
        "Summa so'mda",
        "%",
        "Бошка харажат",
        "Таннарх, сум/кг",
    )
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(3, col, header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        ws.column_dimensions[get_column_letter(col)].width = 18

    expenses = spec.EXPENSES_TABLE
    expenses_total = _ref(
        spec.SHEET_EXPENSES, expenses.letter("amount_uzs"), expenses.total_row or 0
    )
    first = 4
    total_row = first + len(PURCHASE_BLOCKS)
    for i, block in enumerate(PURCHASE_BLOCKS):
        r = first + i
        t = block.table
        total = t.total_row or 0
        ws.cell(r, 1, block.title)
        ws.cell(r, 2, f"={_ref(spec.SHEET_PURCHASES, t.letter('heads'), total)}")
        ws.cell(r, 3, f"={_ref(spec.SHEET_PURCHASES, t.letter('gross_kg'), total)}")
        ws.cell(r, 4, f"={_ref(spec.SHEET_PURCHASES, t.letter('net_kg'), total)}")
        ws.cell(r, 5, f"={_ref(spec.SHEET_PURCHASES, t.letter('amount_kzt'), total)}")
        ws.cell(r, 6, f"=E{r}*{spec.RATE_KZT_REF}")
        ws.cell(r, 7, f"=IFERROR(F{r}*100/F${total_row},0)")
        ws.cell(r, 8, f"={expenses_total}*G{r}/100")
        ws.cell(r, 9, f'=IFERROR((F{r}+H{r})/D{r},"")')
        for col in (6, 8, 9):
            ws.cell(r, col).number_format = UZS_FORMAT
    ws.cell(total_row, 1, "Итого").font = HEADER_FONT
    for col in range(2, 9):
        letter = get_column_letter(col)
        ws.cell(total_row, col, f"=SUM({letter}{first}:{letter}{total_row - 1})").font = HEADER_FONT


def _fill_check(ws: Worksheet) -> None:
    _hint(ws, "Сверка с тетрадью: впишите числа из тетради в синие ячейки. Бот лист не читает.")
    headers = (
        "Тури",
        "Дафтар: бош",
        "Дафтар: кг",
        "Excel: бош",
        "Excel: кг",
        "Фарк: бош",
        "Фарк: кг",
    )
    for col, header in enumerate(headers, start=1):
        cell = ws.cell(3, col, header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        ws.column_dimensions[get_column_letter(col)].width = 18

    input_fill = PatternFill("solid", fgColor="DDEBFF")
    first = 4
    last = first + len(PURCHASE_BLOCKS) - 1
    for i, block in enumerate(PURCHASE_BLOCKS):
        r = first + i
        t = block.table
        total = t.total_row or 0
        ws.cell(r, 1, block.title)
        ws.cell(r, 2).fill = input_fill
        ws.cell(r, 3).fill = input_fill
        ws.cell(r, 4, f"={_ref(spec.SHEET_PURCHASES, t.letter('heads'), total)}")
        ws.cell(r, 5, f"={_ref(spec.SHEET_PURCHASES, t.letter('gross_kg'), total)}")
        ws.cell(r, 6, f"=D{r}-B{r}")
        ws.cell(r, 7, f"=E{r}-C{r}")
    total_row = last + 1
    ws.cell(total_row, 1, "Итого").font = HEADER_FONT
    for col in range(2, 8):
        letter = get_column_letter(col)
        ws.cell(total_row, col, f"=SUM({letter}{first}:{letter}{last})").font = HEADER_FONT


def build_template(data: TemplateData | None = None) -> bytes:
    """Return the workbook as .xlsx bytes; blank when `data` is None."""
    data = data or TemplateData()
    day_count = max(spec.DAY_SHEET_COUNT, *data.days, 0)

    wb = Workbook()
    instructions = wb.active
    assert instructions is not None
    instructions.title = spec.SHEET_INSTRUCTIONS
    _fill_instructions(instructions)

    _fill_trip(wb.create_sheet(spec.SHEET_TRIP), data.trip)
    _fill_purchases(wb.create_sheet(spec.SHEET_PURCHASES), data.purchases)
    expenses_ws = wb.create_sheet(spec.SHEET_EXPENSES)
    _hint(expenses_ws, "Расходы рейса. Если «Soni» пусто, считается 1.")
    _fill_table(expenses_ws, spec.EXPENSES_TABLE, data.expenses)
    for day in range(1, day_count + 1):
        day_data = data.days.get(day, DayData())
        _fill_day(wb.create_sheet(spec.DAY_SHEET_NAME.format(day=day)), day, day_data)
    for table, rows, hint in (
        (spec.BYPRODUCTS_TABLE, data.byproducts, THOUSAND_HINT),
        (spec.BANK_TABLE, data.bank, "Банк: суммы в сумах, целыми числами."),
        (spec.CASH_TABLE, data.cash, "Касса: суммы в сумах; «Тури» пусто — наличные."),
    ):
        ws = wb.create_sheet(table.sheet)
        _hint(ws, hint)
        _fill_table(ws, table, rows)
    clients_ws = wb.create_sheet(spec.SHEET_CLIENTS)
    _hint(clients_ws, "Список клиентов для выпадающих списков. Новых клиентов можно добавлять.")
    _fill_clients(clients_ws, data.clients)

    _fill_summary(wb.create_sheet(spec.SHEET_SUMMARY), day_count)
    _fill_costs(wb.create_sheet(spec.SHEET_COSTS))
    _fill_check(wb.create_sheet(spec.SHEET_CHECK))
    _fill_lists(wb.create_sheet(spec.SHEET_LISTS))
    wb.active = 0

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
