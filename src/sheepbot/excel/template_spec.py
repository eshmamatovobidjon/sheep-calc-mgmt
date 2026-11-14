"""Trip workbook v2: single source of truth for the template builder and the parser.

The layout follows the accountant's own workbook. Computed columns hold formulas so the file
works as his calculator; the parser reads input columns only and the app recomputes everything.
Sale and payment sheets are in thousand UZS (as in his file) except Банк and Касса (whole UZS).
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from openpyxl.utils import get_column_letter, quote_sheetname

from sheepbot.domain.catalog import CASH_CLIENT_NAME, PRODUCT_CATALOG
from sheepbot.domain.enums import (
    ANIMAL_TYPE_LABELS,
    CURRENCY_LABELS,
    PAYMENT_METHOD_LABELS,
    AnimalType,
    ProductCategory,
)

TEMPLATE_VERSION = "trip_template_v2"
TEMPLATE_FILE_NAME = f"{TEMPLATE_VERSION}.xlsx"

SHEET_INSTRUCTIONS = "Инструкция"
SHEET_TRIP = "Рейс"
SHEET_PURCHASES = "Закуп"
SHEET_EXPENSES = "Расходы"
SHEET_BYPRODUCTS = "Збой"
SHEET_BANK = "Банк"
SHEET_CASH = "Касса"
SHEET_CLIENTS = "Клиенты"
SHEET_SUMMARY = "Обш"
SHEET_COSTS = "Таннарх"
SHEET_CHECK = "Сверка"
SHEET_LISTS = "Справочник"

DAY_SHEET_COUNT = 4  # day sheets in a blank template; more can be added by copying one
DAY_SHEET_NAME = "{day}-кун"
DAY_SHEET_PATTERN = re.compile(r"^\s*(\d+)\s*-\s*кун\s*$", re.IGNORECASE)

REQUIRED_MARK = "*"
CHOICE_ERROR_TITLE = "Неверное значение"
CHOICE_ERROR = "Выберите значение из выпадающего списка."
CLIENT_WARNING_TITLE = "Новый клиент"
CLIENT_WARNING = "Клиента нет в списке (лист «Клиенты»). Он будет создан при сохранении."


class ColumnKind(StrEnum):
    TEXT = "text"
    INT = "int"
    DECIMAL = "decimal"
    DATE = "date"
    CHOICE = "choice"


ZERO = Decimal(0)


@dataclass(frozen=True, slots=True)
class ListSpec:
    """A list that feeds dropdowns: values in one column of a sheet."""

    sheet: str
    column: str
    header: str
    values: tuple[Any, ...]
    first_row: int = 2
    last_row: int | None = None  # defaults to the end of `values`

    @property
    def source_range(self) -> str:
        last = self.last_row or self.first_row + len(self.values) - 1
        col = f"${self.column}$"
        return f"{quote_sheetname(self.sheet)}!{col}{self.first_row}:{col}{last}"


PRODUCT_CODES = tuple(p.code for p in PRODUCT_CATALOG)
BYPRODUCT_CODES = tuple(p.code for p in PRODUCT_CATALOG if p.category is ProductCategory.BYPRODUCT)

CLIENTS_FIRST_ROW = 3
CLIENTS_LAST_ROW = 600

LISTS: dict[str, ListSpec] = {
    "products": ListSpec(SHEET_LISTS, "B", "Товар", PRODUCT_CODES),
    "discounts": ListSpec(
        SHEET_LISTS, "C", "Скидка, кг/гол", tuple(p.discount_per_head for p in PRODUCT_CATALOG)
    ),
    "byproducts": ListSpec(SHEET_LISTS, "D", "Субпродукт", BYPRODUCT_CODES),
    "currencies": ListSpec(SHEET_LISTS, "E", "Валюта", tuple(CURRENCY_LABELS.values())),
    "methods": ListSpec(SHEET_LISTS, "F", "Способ оплаты", tuple(PAYMENT_METHOD_LABELS.values())),
    "animal_types": ListSpec(SHEET_LISTS, "G", "Тип", tuple(ANIMAL_TYPE_LABELS.values())),
    "clients": ListSpec(SHEET_CLIENTS, "C", "Клиент", (), CLIENTS_FIRST_ROW, CLIENTS_LAST_ROW),
}


@dataclass(frozen=True, slots=True)
class ColumnSpec:
    key: str
    header: str
    kind: ColumnKind
    required: bool = False
    list_name: str | None = None  # key in LISTS: a dropdown (TEXT = open list, CHOICE = strict)
    gt: Decimal | None = None  # value must be > gt
    ge: Decimal | None = None  # value must be >= ge
    width: int = 14
    formula: str | None = None  # set for computed columns: {key} -> column letter, {row}

    @property
    def computed(self) -> bool:
        return self.formula is not None

    @property
    def display_header(self) -> str:
        return f"{self.header} {REQUIRED_MARK}" if self.required else self.header

    @property
    def choices(self) -> tuple[str, ...]:
        return LISTS[self.list_name].values if self.list_name else ()


@dataclass(frozen=True, slots=True)
class TableSpec:
    """A table at a fixed position: header row, data rows first_row..last_row, optional totals."""

    sheet: str
    columns: tuple[ColumnSpec, ...]
    header_row: int
    first_row: int
    last_row: int
    first_col: int = 2
    total_row: int | None = None

    def index(self, key: str) -> int:
        return next(i for i, c in enumerate(self.columns) if c.key == key)

    def column(self, key: str) -> ColumnSpec:
        return self.columns[self.index(key)]

    def col_no(self, key: str) -> int:
        return self.first_col + self.index(key)

    def letter(self, key: str) -> str:
        return get_column_letter(self.col_no(key))

    @property
    def input_columns(self) -> tuple[ColumnSpec, ...]:
        return tuple(c for c in self.columns if not c.computed)

    @property
    def rows(self) -> range:
        return range(self.first_row, self.last_row + 1)


# --- Рейс: key/value, field names in column A, values in column B ---

TRIP_COLUMNS = (
    ColumnSpec("number", "Номер рейса", ColumnKind.INT, True, gt=ZERO),
    ColumnSpec("departure_date", "Дата отправки", ColumnKind.DATE, True),
    ColumnSpec("arrival_date", "Дата прибытия", ColumnKind.DATE),
    ColumnSpec("rate_kzt", "Курс KZT→UZS", ColumnKind.DECIMAL, True, gt=ZERO),
    ColumnSpec("rate_usd", "Курс USD→UZS", ColumnKind.DECIMAL, True, gt=ZERO),
    ColumnSpec("note", "Примечание", ColumnKind.TEXT),
)
TRIP_HEADERS = ("Поле", "Значение")
TRIP_FIRST_ROW = 2
TRIP_VALUE_COL = 2


def trip_value_ref(key: str) -> str:
    row = TRIP_FIRST_ROW + next(i for i, c in enumerate(TRIP_COLUMNS) if c.key == key)
    return f"{quote_sheetname(SHEET_TRIP)}!${get_column_letter(TRIP_VALUE_COL)}${row}"


RATE_KZT_REF = trip_value_ref("rate_kzt")
RATE_USD_REF = trip_value_ref("rate_usd")

# --- Закуп: one block per animal type, side by side (columns B.., J.., R.., ...) ---

PURCHASE_TITLE_ROW = 2
PURCHASE_BLOCK_STEP = 8  # 7 columns + 1 spacer

PURCHASE_COLUMNS = (
    ColumnSpec("date", "дата", ColumnKind.DATE, width=12),  # blank: previous row's date
    # Heads and weight may be negative for a correction row; the parser checks signs agree.
    ColumnSpec("heads", "Qo'y soni", ColumnKind.INT, True, width=10),
    ColumnSpec("gross_kg", "Tarozida chiqqani", ColumnKind.DECIMAL, True, width=16),
    ColumnSpec("discount_kg", "skidkasi", ColumnKind.DECIMAL, width=10),
    ColumnSpec("price_kzt", "Narxi", ColumnKind.DECIMAL, True, gt=ZERO, width=10),
    ColumnSpec(
        "net_kg",
        "Toza kg",
        ColumnKind.DECIMAL,
        formula='=IF({gross_kg}{row}="","",{gross_kg}{row}-N({discount_kg}{row}))',
        width=11,
    ),
    ColumnSpec(
        "amount_kzt",
        "Summa",
        ColumnKind.DECIMAL,
        formula='=IF({net_kg}{row}="","",{net_kg}{row}*N({price_kzt}{row}))',
        width=14,
    ),
)

# Not a table column: the block gives the type; the Mini App form sends it as a label.
ANIMAL_TYPE_COLUMN = ColumnSpec(
    "animal_type", "Тип", ColumnKind.CHOICE, True, list_name="animal_types"
)


@dataclass(frozen=True, slots=True)
class PurchaseBlock:
    animal_type: AnimalType
    title: str
    table: TableSpec


def _purchase_block(position: int, animal_type: AnimalType, title: str) -> PurchaseBlock:
    table = TableSpec(
        SHEET_PURCHASES,
        PURCHASE_COLUMNS,
        header_row=3,
        first_row=4,
        last_row=75,
        first_col=2 + position * PURCHASE_BLOCK_STEP,
        total_row=76,
    )
    return PurchaseBlock(animal_type, title, table)


PURCHASE_BLOCKS = (
    _purchase_block(0, AnimalType.SOVLIQ, "Sovliq"),
    _purchase_block(1, AnimalType.QUCHQOR, "Quchqor"),
    _purchase_block(2, AnimalType.QUZI, "Quzi"),
    _purchase_block(3, AnimalType.QUZI_QUCHQOR, "Quzi-Quchqor"),
    _purchase_block(4, AnimalType.ECHKI, "Echki"),
    _purchase_block(5, AnimalType.SON, "Сон"),
)

# --- Расходы: modeled on the expense lines of his "Обш" sheet ---

EXPENSES_TABLE = TableSpec(
    SHEET_EXPENSES,
    (
        ColumnSpec("item", "Rasxod", ColumnKind.TEXT, True, width=30),
        ColumnSpec("qty", "Soni", ColumnKind.DECIMAL, gt=ZERO, width=10),
        ColumnSpec("unit_price", "Narxi", ColumnKind.DECIMAL, True, gt=ZERO, width=14),
        ColumnSpec(
            "currency", "Valyuta", ColumnKind.CHOICE, True, list_name="currencies", width=10
        ),
        ColumnSpec(
            "rate",
            "Kurs",
            ColumnKind.DECIMAL,
            formula=(
                f'=IF({{currency}}{{row}}="KZT",{RATE_KZT_REF},'
                f'IF({{currency}}{{row}}="USD",{RATE_USD_REF},1))'
            ),
            width=10,
        ),
        ColumnSpec(
            "amount_currency",
            "Jami (valyutada)",
            ColumnKind.DECIMAL,
            formula='=IF({unit_price}{row}="","",IF({qty}{row}="",1,{qty}{row})*{unit_price}{row})',
            width=16,
        ),
        ColumnSpec(
            "amount_uzs",
            "Jami so'mda",
            ColumnKind.DECIMAL,
            formula='=IF({amount_currency}{row}="","",{amount_currency}{row}*{rate}{row})',
            width=16,
        ),
        ColumnSpec("note", "Izoh", ColumnKind.TEXT, width=30),
    ),
    header_row=3,
    first_row=4,
    last_row=33,
    total_row=34,
)

# --- N-кун: sales of one day; day number from the sheet name, date in F3 ---

DAY_TITLE_CELL = "B3"
DAY_DATE_LABEL_CELL = "E3"
DAY_DATE_CELL = "F3"
DAY_DATE_LABEL = "Сана:"
# Not table columns: the day comes from the sheet name and the date from the date cell.
DAY_NUMBER_COLUMN = ColumnSpec("day", "Кун", ColumnKind.INT, True, ge=Decimal(1))
DAY_DATE_COLUMN = ColumnSpec("date", DAY_DATE_LABEL.rstrip(":"), ColumnKind.DATE, True)

_DISCOUNT_DEFAULT = (
    f"IFERROR(VLOOKUP({{product}}{{row}},"
    f"{quote_sheetname(SHEET_LISTS)}!${LISTS['products'].column}$2:${LISTS['discounts'].column}$"
    f"{len(PRODUCT_CODES) + 1},2,FALSE),0)"
)
_DAY_COLUMNS = (
    ColumnSpec("client", "Клиент", ColumnKind.TEXT, True, list_name="clients", width=28),
    ColumnSpec("product", "Товар номи", ColumnKind.CHOICE, True, list_name="products", width=18),
    ColumnSpec("heads", "Товар сони", ColumnKind.INT, gt=ZERO, width=10),
    ColumnSpec("gross_kg", "Обш олинган гушт микдори", ColumnKind.DECIMAL, True, gt=ZERO, width=14),
    # Optional: a free by-product line has no price; animal products need one (parser rule).
    ColumnSpec("price_thousand_uzs", "нархи", ColumnKind.DECIMAL, ge=ZERO, width=9),
    ColumnSpec(
        "amount",
        "Суммаси",
        ColumnKind.DECIMAL,
        formula='=IF({net_kg}{row}="","",{price_thousand_uzs}{row}*{net_kg}{row})',
        width=13,
    ),
    ColumnSpec("paid_thousand_uzs", "Туланган пул", ColumnKind.DECIMAL, ge=ZERO, width=12),
    ColumnSpec(
        "debt",
        "Карзи",
        ColumnKind.DECIMAL,
        formula=(
            f'=IF({{amount}}{{row}}="","",IF(TRIM({{client}}{{row}})="{CASH_CLIENT_NAME}",0,'
            "{amount}{row}-N({paid_thousand_uzs}{row})))"
        ),
        width=13,
    ),
    ColumnSpec("note", "Изох", ColumnKind.TEXT, width=30),
    ColumnSpec(
        "net_kg",
        "Скидкали гушт",
        ColumnKind.DECIMAL,
        formula='=IF({gross_kg}{row}="","",{gross_kg}{row}-{discount_kg}{row})',
        width=13,
    ),
    ColumnSpec(
        "discount_kg",
        "Обш скидка",
        ColumnKind.DECIMAL,
        formula=(
            '=IF({gross_kg}{row}="","",IF({discount_total_kg}{row}<>"",{discount_total_kg}{row},'
            f'N({{heads}}{{row}})*IF({{discount_per_head}}{{row}}<>"",{{discount_per_head}}{{row}},'
            f"{_DISCOUNT_DEFAULT})))"
        ),
        width=11,
    ),
    ColumnSpec("discount_per_head", "Скидка", ColumnKind.DECIMAL, ge=ZERO, width=9),
    ColumnSpec("discount_total_kg", "Скидка жами, кг", ColumnKind.DECIMAL, ge=ZERO, width=14),
    ColumnSpec("payment_method", "Тулов тури", ColumnKind.CHOICE, list_name="methods", width=12),
)
DAY_TABLE = TableSpec(
    "",  # the sheet is "{day}-кун"
    _DAY_COLUMNS,
    header_row=4,
    first_row=5,
    last_row=74,
    total_row=75,
)

# --- Збой: by-product sales, also in thousand UZS ---

BYPRODUCTS_TABLE = TableSpec(
    SHEET_BYPRODUCTS,
    (
        ColumnSpec("date", "Сана", ColumnKind.DATE, True, width=12),
        ColumnSpec("client", "Клиент", ColumnKind.TEXT, True, list_name="clients", width=28),
        ColumnSpec(
            "product", "Товар номи", ColumnKind.CHOICE, True, list_name="byproducts", width=16
        ),
        ColumnSpec("gross_kg", "Олинган кг", ColumnKind.DECIMAL, True, gt=ZERO, width=12),
        ColumnSpec("price_thousand_uzs", "нархи", ColumnKind.DECIMAL, True, gt=ZERO, width=9),
        ColumnSpec(
            "amount",
            "Суммаси",
            ColumnKind.DECIMAL,
            formula='=IF({gross_kg}{row}="","",{gross_kg}{row}*{price_thousand_uzs}{row})',
            width=13,
        ),
        ColumnSpec("paid_thousand_uzs", "Тулаб берилган сумма", ColumnKind.DECIMAL, ge=ZERO),
        ColumnSpec(
            "debt",
            "Карздорлиги",
            ColumnKind.DECIMAL,
            formula=(
                f'=IF({{amount}}{{row}}="","",IF(TRIM({{client}}{{row}})="{CASH_CLIENT_NAME}",0,'
                "{amount}{row}-N({paid_thousand_uzs}{row})))"
            ),
            width=14,
        ),
        ColumnSpec("note", "Изох", ColumnKind.TEXT, width=30),
        ColumnSpec(
            "payment_method", "Тулов тури", ColumnKind.CHOICE, list_name="methods", width=12
        ),
    ),
    header_row=3,
    first_row=4,
    last_row=63,
    total_row=64,
)

# --- Банк and Касса: payments received during the trip, in whole UZS ---

BANK_TABLE = TableSpec(
    SHEET_BANK,
    (
        ColumnSpec("date", "Дата", ColumnKind.DATE, True, width=12),
        ColumnSpec("payer", "Cчет/ИНН", ColumnKind.TEXT, width=34),
        ColumnSpec("amount_uzs", "Оборот Кредит", ColumnKind.INT, True, gt=ZERO, width=16),
        ColumnSpec("client", "Кимдан", ColumnKind.TEXT, True, list_name="clients", width=28),
    ),
    header_row=3,
    first_row=4,
    last_row=203,
    total_row=204,
)

CASH_TABLE = TableSpec(
    SHEET_CASH,
    (
        ColumnSpec("date", "дата", ColumnKind.DATE, True, width=12),
        ColumnSpec("client", "Кимдан", ColumnKind.TEXT, True, list_name="clients", width=28),
        ColumnSpec("amount_uzs", "Сумма", ColumnKind.INT, True, gt=ZERO, width=16),
        ColumnSpec("payment_method", "Тури", ColumnKind.CHOICE, list_name="methods", width=12),
        ColumnSpec("note", "Изох", ColumnKind.TEXT, width=30),
    ),
    header_row=3,
    first_row=4,
    last_row=203,
    total_row=204,
)

# --- Клиенты: the client list that feeds the client dropdowns ---

CLIENTS_TABLE = TableSpec(
    SHEET_CLIENTS,
    (
        ColumnSpec("id", "ID", ColumnKind.TEXT, width=8),
        ColumnSpec("name", "Клиент", ColumnKind.TEXT, True, width=34),
    ),
    header_row=2,
    first_row=CLIENTS_FIRST_ROW,
    last_row=CLIENTS_LAST_ROW,
)

# --- Row fields: every input of a trip row, in the workbook and in the Mini App form ---
# The form request models and the form conversions derive from these, so a row is defined once.

TRIP_FIELDS = TRIP_COLUMNS
PURCHASE_FIELDS = (
    *(c for c in PURCHASE_COLUMNS if not c.computed),
    ANIMAL_TYPE_COLUMN,
)
EXPENSE_FIELDS = EXPENSES_TABLE.input_columns
SALE_FIELDS = (DAY_NUMBER_COLUMN, DAY_DATE_COLUMN, *DAY_TABLE.input_columns)
PAYMENT_FIELDS = CASH_TABLE.input_columns

TOTAL_KEYS = frozenset(
    {
        "heads",
        "gross_kg",
        "discount_kg",
        "net_kg",
        "amount_kzt",
        "amount",
        "amount_uzs",
        "paid_thousand_uzs",
        "debt",
    }
)  # columns the totals row sums
INPUT_TABLES = (BANK_TABLE, CASH_TABLE, BYPRODUCTS_TABLE, EXPENSES_TABLE, CLIENTS_TABLE)


def normalize_header(text: str) -> str:
    """Header comparison key: trimmed, '*' removed, spaces collapsed, case-insensitive."""
    return " ".join(text.replace(REQUIRED_MARK, " ").split()).casefold()


def day_sheet_number(sheet_name: str) -> int | None:
    match = DAY_SHEET_PATTERN.match(sheet_name)
    return int(match.group(1)) if match else None


def instruction_lines() -> list[str]:
    """Russian instructions; lines starting with '# ' are headings."""
    products = [
        f"   {p.code} — {p.name}, скидка {str(p.discount_per_head).replace('.', ',')} кг с головы"
        if p.animal_type
        else f"   {p.code} — {p.name} (субпродукт, без скидки)"
        for p in PRODUCT_CATALOG
    ]
    types = ", ".join(ANIMAL_TYPE_LABELS.values())
    return [
        f"# Файл рейса ({TEMPLATE_VERSION})",
        "Один файл = один рейс (одна фура). Заполните листы и отправьте файл боту.",
        "Серые столбцы считаются сами по формулам — их не заполняют. Заполняйте белые ячейки.",
        "",
        "# Листы",
        f"«{SHEET_TRIP}» — номер рейса, даты и курсы валют (значения в столбце B).",
        f"«{SHEET_PURCHASES}» — закуп в Казахстане: блок на каждый вид скота ({types}). "
        "Сана, сони, тарозида чиққани, скидка на всю партию (кг), цена в тенге за 1 кг. "
        "Пустая дата — дата предыдущей строки. Для возврата или корректировки "
        "впишите сони и вес со знаком «−».",
        f"«{SHEET_EXPENSES}» — расходы рейса: название, сони, цена, валюта (KZT, USD, UZS). "
        "Если «Soni» пусто, считается 1.",
        f"«1-кун», «2-кун» … — продажи по дням. Дата дня — в ячейке F3. "
        f"Нужен ещё день — скопируйте лист и назовите «{DAY_SHEET_NAME.format(day=5)}».",
        f"«{SHEET_BYPRODUCTS}» — продажа субпродуктов (думба, жигар и т.д.).",
        f"«{SHEET_BANK}» и «{SHEET_CASH}» — оплаты клиентов за время рейса.",
        f"«{SHEET_CLIENTS}» — список клиентов для выпадающих списков.",
        f"«{SHEET_SUMMARY}», «{SHEET_COSTS}», «{SHEET_CHECK}» — итоги, себестоимость и "
        "сверка с тетрадью. Только формулы, бот их не читает.",
        "",
        "# Правила",
        "Цены и суммы на листах дней и «Збой» — в ТЫСЯЧАХ сум: 109 означает 109 000 сум/кг.",
        "Оплаты на листах «Банк» и «Касса» — в сумах, целыми числами.",
        "Столбец «Туланган пул» — сколько клиент заплатил сразу (в тысячах сум). "
        "Для клиента Naxtga (наличные на месте) оплата ставится автоматически.",
        "«Скидка» — кг скидки с головы; пусто — берётся скидка товара. "
        "«Скидка жами, кг» — скидка на всю строку (если задана, «Скидка» не нужна).",
        "«Тулов тури» — банк, карта или наличные; пусто — наличные.",
        "Курсы — сколько сум стоит 1 KZT и 1 USD (например, 26,8 и 11 900).",
        "Даты — в формате ДД.ММ.ГГГГ. Числа — без текста и единиц измерения.",
        "Имя клиента пишите одинаково везде. Нового клиента можно вписать — он создастся.",
        "Пустые строки пропускаются.",
        "",
        "# Товары (скидка с головы)",
        *products,
        "",
        "# Важно",
        "Не переименовывайте листы и заголовки столбцов и не меняйте порядок столбцов.",
        "Повторная загрузка рейса с тем же номером заменяет рейс и его оплаты из файла. "
        "Оплаты, внесённые в боте или приложении, не затрагиваются.",
    ]
