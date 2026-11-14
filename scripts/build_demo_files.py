"""Generate the fictional demo trip workbooks (assets/demo/) in the v2 template format.

Usage: python scripts/build_demo_files.py

Deterministic (fixed seed). All clients and numbers are invented. Each file carries its own
sale-time payments and bank/cash receipts, so loading it fills balances with debts, partial
payments and one overpayment.
"""

import random
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from sheepbot.domain import calculations as calc
from sheepbot.domain.catalog import CASH_CLIENT_NAME, PRODUCT_CATALOG
from sheepbot.domain.enums import PAYMENT_METHOD_LABELS, AnimalType, PaymentMethod
from sheepbot.excel.template_builder import DayData, TemplateData, build_template

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "assets" / "demo"
RATE_KZT = Decimal("26.8")
RATE_USD = Decimal("11900")

CLIENTS = [
    "Bahodir demo",
    "Davron demo",
    "Elbek demo",
    "Farhod demo",
    "Gayrat demo",
    "Hasan demo",
    "Ikrom demo",
    "Jasur demo",
    "Komil demo",
    "Lazizbek demo",
    "Mansur demo",
    "Nodir demo",
    "Otabek demo",
    "Pulat demo",
    "Rustam demo",
]

# animal type: (batch heads, kg per head, KZT per kg, discount kg per head)
PURCHASE_PLAN = {
    AnimalType.SOVLIQ: ((30, 60), (31, 36), (3450, 3650), Decimal("2.4")),
    AnimalType.QUCHQOR: ((20, 45), (33, 40), (3550, 3850), Decimal("2.4")),
    AnimalType.QUZI: ((10, 25), (22, 28), (3900, 4150), Decimal("1.5")),
    AnimalType.QUZI_QUCHQOR: ((8, 20), (27, 32), (3750, 3950), Decimal("1.8")),
    AnimalType.ECHKI: ((6, 15), (18, 24), (2500, 2800), Decimal("1.2")),
}
# animal product code -> sale price range, thousand UZS per kg
SALE_PRICES = {
    "SOV (-1KG)": (106, 110),
    "QO'CH (-1KG)": (118, 122),
    "QO'Z (-0,5KG)": (120, 124),
    "QO'Z-QO'CH (-1KG)": (116, 120),
    "ECHKI (-0,5KG)": (90, 100),
}
PRODUCT_BY_CODE = {p.code: p for p in PRODUCT_CATALOG}
BYPRODUCT_PRICES = {"CHARVI": (40, 45), "UPKA": (15, 18)}
CASH = PAYMENT_METHOD_LABELS[PaymentMethod.CASH]
CARD = PAYMENT_METHOD_LABELS[PaymentMethod.CARD]


def _q(value: float, step: str = "0.1") -> Decimal:
    return Decimal(str(value)).quantize(Decimal(step))


def _purchases(rng: random.Random, departure: date, correction: bool) -> dict:
    result: dict[AnimalType, list[dict]] = {}
    for animal, (heads_range, kg_range, price_range, discount) in PURCHASE_PLAN.items():
        rows = []
        for batch in range(3):
            heads = rng.randint(*heads_range)
            gross = _q(heads * rng.uniform(*kg_range))
            rows.append(
                {
                    "date": None if batch == 1 else departure - timedelta(days=2 - batch // 2),
                    "heads": heads,
                    "gross_kg": gross,
                    "discount_kg": _q(float(discount) * heads),
                    "price_kzt": rng.randrange(*price_range, 50),
                }
            )
        result[animal] = rows
    if correction:  # a return recorded as negative heads and weight, with no date
        result[AnimalType.ECHKI].append(
            {"heads": -2, "gross_kg": Decimal("-41.6"), "price_kzt": 2650}
        )
    return result


def _expenses(heads: int) -> list[dict]:
    return [
        {"item": "Qassob", "qty": heads, "unit_price": 1200, "currency": "KZT"},
        {"item": "Yuk tashish", "unit_price": 739000, "currency": "KZT"},
        {"item": "Dakument", "unit_price": 8000, "currency": "USD"},
        {"item": "Fura shopir", "unit_price": 1300, "currency": "USD"},
        {"item": "Arava", "qty": heads, "unit_price": 7000, "currency": "UZS"},
        {"item": "Grushchik", "unit_price": 600000, "currency": "UZS"},
    ]


def _sale_amount(row: dict) -> int:
    """UZS amount of a day-sheet row, with the same rules the parser and save apply."""
    product = PRODUCT_BY_CODE[row["product"]]
    discount = row.get("discount_total_kg")
    if discount is None:
        per_head = row.get("discount_per_head")
        if per_head is None:
            per_head = product.discount_per_head
        discount = calc.round_kg(Decimal(row.get("heads") or 0) * Decimal(per_head))
    net = calc.sale_net_kg(row["gross_kg"], discount)
    price = calc.sale_price_uzs_per_kg(Decimal(row["price_thousand_uzs"]))
    return calc.sale_amount_uzs(net, price)


def _day_rows(rng: random.Random, clients: list[str], first_client: int) -> list[dict]:
    rows = []
    products = list(SALE_PRICES)
    for i, client in enumerate(clients):
        for _ in range(rng.randint(1, 3)):
            code = rng.choice(products)
            heads = rng.randint(3, 15)
            per_head = PRODUCT_BY_CODE[code].discount_per_head
            gross = _q(heads * (rng.uniform(26, 38) + float(per_head)))
            row = {
                "client": client,
                "product": code,
                "heads": heads,
                "gross_kg": gross,
                "price_thousand_uzs": rng.randint(*SALE_PRICES[code]),
            }
            if (first_client + i) % 7 == 3:  # the accountant overrode the discount
                row["discount_per_head"] = Decimal("0.5")
            rows.append(row)
    return rows


def _payments(
    clients: list[str], debts: dict[str, int], day: date, pattern_shift: int, overpay: bool
) -> tuple[list[dict], list[dict]]:
    """Bank and cash receipts cycling through: in full, half, nothing, 30%, two halves."""
    bank: list[dict] = []
    cash: list[dict] = []
    for i, client in enumerate(clients):
        debt = debts.get(client, 0) // 100_000 * 100_000
        if debt <= 0:
            continue
        pattern = (i + pattern_shift) % 5
        if pattern == 0:
            amount = debt + (500_000 if overpay and i == 0 else 0)
            bank.append(
                {"date": day, "payer": f"{client} MCHJ", "amount_uzs": amount, "client": client}
            )
        elif pattern == 1:
            cash.append(
                {"date": day, "client": client, "amount_uzs": debt // 2 // 100_000 * 100_000}
            )
        elif pattern == 3:
            cash.append(
                {
                    "date": day,
                    "client": client,
                    "amount_uzs": debt * 3 // 10 // 100_000 * 100_000,
                    "payment_method": CARD,
                }
            )
        elif pattern == 4:
            half = debt // 2 // 100_000 * 100_000
            bank.append(
                {"date": day, "payer": f"{client} MCHJ", "amount_uzs": half, "client": client}
            )
            cash.append(
                {"date": day + timedelta(days=3), "client": client, "amount_uzs": debt - half}
            )
    return bank, [c for c in cash if c["amount_uzs"] > 0]


def _build(
    seed: int, number: int, departure: date, shift: int, overpay: bool, correction: bool
) -> bytes:
    rng = random.Random(seed)
    purchases = _purchases(rng, departure, correction)
    heads = sum(r["heads"] for rows in purchases.values() for r in rows)

    sales_days = {}
    debts: dict[str, int] = {}
    arrival = departure + timedelta(days=1)
    for day in (1, 2):
        clients = CLIENTS[(day - 1) * 5 : (day - 1) * 5 + 9] if day == 1 else CLIENTS[4:]
        rows = _day_rows(rng, clients, (day - 1) * 5)
        # cash sale on the spot: no client, paid automatically
        rows.append(
            {
                "client": CASH_CLIENT_NAME,
                "product": "SOV (-1KG)",
                "heads": 2,
                "gross_kg": Decimal("68.4"),
                "price_thousand_uzs": 108,
            }
        )
        rows[0]["paid_thousand_uzs"] = _q(_sale_amount(rows[0]) / 1000 / 2)  # half paid at once
        for row in rows:
            if row["client"] != CASH_CLIENT_NAME:
                debts[row["client"]] = debts.get(row["client"], 0) + _sale_amount(row)
        debts[rows[0]["client"]] -= int(Decimal(rows[0]["paid_thousand_uzs"]) * 1000)
        sales_days[day] = DayData(arrival + timedelta(days=day - 1), rows)

    byproducts = [
        {
            "date": arrival,
            "client": CLIENTS[i],
            "product": code,
            "gross_kg": _q(rng.uniform(30, 140)),
            "price_thousand_uzs": rng.randint(*BYPRODUCT_PRICES[code]),
        }
        for i, code in enumerate(BYPRODUCT_PRICES)
    ]
    for row in byproducts:
        debts[row["client"]] += calc.sale_amount_uzs(
            calc.sale_net_kg(row["gross_kg"], Decimal(0)),
            calc.sale_price_uzs_per_kg(Decimal(row["price_thousand_uzs"])),
        )

    bank, cash = _payments(CLIENTS, debts, arrival + timedelta(days=4), shift, overpay)
    return build_template(
        TemplateData(
            trip={
                "number": number,
                "departure_date": departure,
                "arrival_date": arrival,
                "rate_kzt": RATE_KZT,
                "rate_usd": RATE_USD,
                "note": "Демо-рейс, данные вымышлены",
            },
            purchases=purchases,
            expenses=_expenses(heads),
            days=sales_days,
            byproducts=byproducts,
            bank=bank,
            cash=cash,
            clients=CLIENTS,
        )
    )


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    files = {
        "demo_trip_101.xlsx": _build(101, 101, date(2026, 10, 10), 0, True, False),
        "demo_trip_102.xlsx": _build(102, 102, date(2026, 10, 24), 2, False, True),
    }
    for name, blob in files.items():
        (OUTPUT_DIR / name).write_bytes(blob)
        print(f"Written {OUTPUT_DIR / name}")


if __name__ == "__main__":
    main()
