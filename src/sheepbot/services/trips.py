"""Trip upload services: file storage, preview, save."""

import hashlib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from sheepbot.config import get_settings
from sheepbot.db.models import (
    BotUser,
    Client,
    Expense,
    Payment,
    Product,
    Purchase,
    Sale,
    Trip,
    Upload,
)
from sheepbot.domain import calculations as calc
from sheepbot.domain.calculations import PurchaseLine, SaleLine, TripTotals
from sheepbot.domain.catalog import CASH_CLIENT_NAME
from sheepbot.domain.enums import ANIMAL_TYPE_LABELS, AnimalType, PaymentMethod, UploadStatus
from sheepbot.domain.formatting import fmt_money
from sheepbot.domain.trip_rows import (
    ExpenseRow,
    FileTotalKind,
    PurchaseRow,
    SaleRow,
    ValidatedTrip,
)
from sheepbot.services.clients import get_or_create_client, normalize_client_name

FILE_NAME_MAX = 255
CASH_CLIENT_KEY = normalize_client_name(CASH_CLIENT_NAME)
SALE_PAYMENT_NOTE = "При продаже"


# --- uploads ---


async def create_upload(
    session: AsyncSession, file_name: str, data: bytes, user: BotUser
) -> Upload:
    """Store the file as uploads/<sha256>.xlsx and create a pending upload row."""
    digest = hashlib.sha256(data).hexdigest()
    path = get_settings().uploads_dir / f"{digest}.xlsx"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    upload = Upload(
        file_name=file_name[:FILE_NAME_MAX],
        file_hash=digest,
        stored_path=str(path),
        uploaded_by_id=user.id,
        status=UploadStatus.PENDING,
    )
    session.add(upload)
    await session.flush()
    return upload


async def get_pending_upload(session: AsyncSession, upload_id: int, user: BotUser) -> Upload | None:
    """The upload if it is still pending and belongs to the user (admin may act on any)."""
    upload = await session.get(Upload, upload_id)
    if upload is None or upload.status != UploadStatus.PENDING:
        return None
    if upload.uploaded_by_id != user.id and not user.is_admin:
        return None
    return upload


def read_upload_file(upload: Upload) -> bytes:
    return Path(upload.stored_path).read_bytes()


def set_upload_status(upload: Upload, status: UploadStatus, trip_number: int | None = None) -> None:
    upload.status = status
    if trip_number is not None:
        upload.trip_number = trip_number


# --- calculations over a parsed trip ---


@dataclass(frozen=True, slots=True)
class ComputedExpense:
    row: ExpenseRow
    amount: Decimal
    amount_uzs: int


@dataclass(frozen=True, slots=True)
class ComputedSale:
    row: SaleRow
    product: Product
    price_uzs_per_kg: int
    discount_kg: Decimal
    line: SaleLine
    paid_uzs: int  # sales to the cash client are paid in full


@dataclass(frozen=True, slots=True)
class ComputedPayment:
    date: date
    client: str
    client_key: str
    amount_uzs: int
    method: PaymentMethod
    note: str | None


@dataclass(frozen=True, slots=True)
class ComputedTrip:
    purchases: list[tuple[PurchaseRow, PurchaseLine]]
    expenses: list[ComputedExpense]
    sales: list[ComputedSale]
    payments: list[ComputedPayment]
    totals: TripTotals

    @property
    def payments_uzs(self) -> int:
        return sum(p.amount_uzs for p in self.payments)


async def _products(session: AsyncSession) -> dict[str, Product]:
    return {p.code: p for p in await session.scalars(select(Product))}


def _sale_payments(sales: list[ComputedSale]) -> list[ComputedPayment]:
    """Payments made at the sale, summed per client, date and method."""
    grouped: dict[tuple[str, date, PaymentMethod], ComputedPayment] = {}
    for s in sales:
        if s.paid_uzs <= 0:
            continue
        key = (s.line.client_key, s.row.date, s.row.payment_method)
        known = grouped.get(key)
        amount = s.paid_uzs + (known.amount_uzs if known else 0)
        grouped[key] = ComputedPayment(
            s.row.date,
            s.line.client_name,
            s.line.client_key,
            amount,
            s.row.payment_method,
            SALE_PAYMENT_NOTE,
        )
    return list(grouped.values())


def compute_trip(parsed: ValidatedTrip, products: dict[str, Product]) -> ComputedTrip:
    purchases = []
    for p in parsed.purchases:
        net = calc.purchase_net_kg(p.gross_kg, p.discount_kg)
        amount_kzt = calc.purchase_amount_kzt(net, p.price_kzt)
        line = PurchaseLine(
            animal_type=p.animal_type,
            heads=p.heads,
            gross_kg=p.gross_kg,
            net_kg=net,
            amount_kzt=amount_kzt,
            amount_uzs=calc.to_uzs(amount_kzt, parsed.rate_kzt),
        )
        purchases.append((p, line))

    expenses = []
    for e in parsed.expenses:
        amount = calc.expense_amount(e.qty, e.unit_price)
        rate = calc.currency_rate(e.currency, parsed.rate_kzt, parsed.rate_usd)
        expenses.append(ComputedExpense(e, amount, calc.to_uzs(amount, rate)))

    sales = []
    for s in parsed.sales:
        product = products[s.product_code]
        if s.discount_kg is not None:
            discount = s.discount_kg
        else:
            discount = calc.default_sale_discount_kg(s.heads, product.discount_per_head)
        net = calc.sale_net_kg(s.gross_kg, discount)
        price = calc.sale_price_uzs_per_kg(s.price_thousand_uzs)
        key = normalize_client_name(s.client)
        amount_uzs = calc.sale_amount_uzs(net, price)
        line = SaleLine(
            day=s.day,
            client_key=key,
            client_name=s.client,
            product_code=product.code,
            animal_type=product.animal_type,
            heads=s.heads,
            net_kg=net,
            amount_uzs=amount_uzs,
        )
        paid = amount_uzs if key == CASH_CLIENT_KEY else s.paid_uzs
        sales.append(ComputedSale(s, product, price, discount, line, paid))

    payments = _sale_payments(sales) + [
        ComputedPayment(
            p.date, p.client, normalize_client_name(p.client), p.amount_uzs, p.method, p.note
        )
        for p in parsed.payments
    ]
    totals = calc.trip_totals(
        (line for _, line in purchases),
        (e.amount_uzs for e in expenses),
        (s.line for s in sales),
    )
    return ComputedTrip(purchases, expenses, sales, payments, totals)


def file_total_warnings(parsed: ValidatedTrip, computed: ComputedTrip) -> list[str]:
    """Where Excel's own totals differ from the bot's result (typed-over formulas, stale cache)."""
    warnings = []
    for total in parsed.file_totals:
        match total.kind:
            case FileTotalKind.DAY_AMOUNT:
                lines = [computed.sales[i] for i in total.sales]
                ours = Decimal(sum(s.line.amount_uzs for s in lines))
                theirs = total.value * calc.THOUSAND
                tolerance = Decimal(2 * len(lines) + 1)
                label = f"день {total.ref}"
            case FileTotalKind.PURCHASE_KZT:
                lines = [ln for p, ln in computed.purchases if p.animal_type.value == total.ref]
                ours = sum((ln.amount_kzt for ln in lines), Decimal(0))
                theirs = total.value
                tolerance = Decimal("0.02") * (len(lines) + 1)
                label = f"закуп ({ANIMAL_TYPE_LABELS[AnimalType(total.ref)]}), KZT"
            case FileTotalKind.EXPENSES_UZS:
                ours = Decimal(computed.totals.expenses_uzs)
                theirs = total.value
                tolerance = Decimal(2 * len(computed.expenses) + 1)
                label = "расходы"
        if abs(ours - theirs) > tolerance:
            warnings.append(
                f"Итог в файле не совпадает с расчётом бота: {label} — "
                f"файл {fmt_money(theirs)}, бот {fmt_money(ours)}."
            )
    return warnings


# --- preview and save ---


@dataclass(frozen=True, slots=True)
class TripPreview:
    number: int
    departure_date: date
    totals: TripTotals
    replaces_existing: bool
    new_client_names: list[str]
    warnings: list[str]
    computed: ComputedTrip


def _client_names(computed: ComputedTrip) -> dict[str, str]:
    names: dict[str, str] = {}
    for sale in computed.sales:
        names.setdefault(sale.line.client_key, sale.line.client_name)
    for payment in computed.payments:
        names.setdefault(payment.client_key, payment.client)
    return names


async def build_preview(session: AsyncSession, parsed: ValidatedTrip) -> TripPreview:
    computed = compute_trip(parsed, await _products(session))
    existing = await session.scalar(select(Trip.id).where(Trip.number == parsed.number))

    names = _client_names(computed)
    known = set(await session.scalars(select(Client.name_key).where(Client.name_key.in_(names))))
    return TripPreview(
        number=parsed.number,
        departure_date=parsed.departure_date,
        totals=computed.totals,
        replaces_existing=existing is not None,
        new_client_names=[name for key, name in names.items() if key not in known],
        warnings=file_total_warnings(parsed, computed),
        computed=computed,
    )


async def save_trip(
    session: AsyncSession, parsed: ValidatedTrip, upload: Upload | None, user: BotUser
) -> Trip:
    """Replace a trip with the same number (and its payments); create missing clients; insert rows.

    `upload` is None for trips entered in the Mini App form.
    """
    computed = compute_trip(parsed, await _products(session))

    existing = await session.scalar(select(Trip).where(Trip.number == parsed.number))
    if existing is not None:
        await session.delete(existing)
        await session.flush()

    clients: dict[str, Client] = {}
    for key, name in _client_names(computed).items():
        clients[key] = await get_or_create_client(session, name, user.id)

    trip = Trip(
        number=parsed.number,
        departure_date=parsed.departure_date,
        arrival_date=parsed.arrival_date,
        rate_kzt=parsed.rate_kzt,
        rate_usd=parsed.rate_usd,
        note=parsed.note,
        upload_id=upload.id if upload else None,
        purchases=[
            Purchase(
                row_no=i,
                date=row.date,
                animal_type=row.animal_type,
                heads=row.heads,
                gross_kg=row.gross_kg,
                discount_kg=row.discount_kg,
                net_kg=line.net_kg,
                price_kzt=row.price_kzt,
                amount_kzt=line.amount_kzt,
                amount_uzs=line.amount_uzs,
            )
            for i, (row, line) in enumerate(computed.purchases, start=1)
        ],
        expenses=[
            Expense(
                row_no=i,
                item=e.row.item,
                qty=e.row.qty if e.row.qty is not None else Decimal(1),
                unit_price=e.row.unit_price,
                currency=e.row.currency,
                amount=e.amount,
                amount_uzs=e.amount_uzs,
                note=e.row.note,
            )
            for i, e in enumerate(computed.expenses, start=1)
        ],
        sales=[
            Sale(
                row_no=i,
                day=s.row.day,
                date=s.row.date,
                client=clients[s.line.client_key],
                product=s.product,
                heads=s.row.heads,
                gross_kg=s.row.gross_kg,
                discount_kg=s.discount_kg,
                net_kg=s.line.net_kg,
                price_uzs_per_kg=s.price_uzs_per_kg,
                amount_uzs=s.line.amount_uzs,
                note=s.row.note,
            )
            for i, s in enumerate(computed.sales, start=1)
        ],
        payments=[
            Payment(
                client=clients[p.client_key],
                date=p.date,
                amount_uzs=p.amount_uzs,
                method=p.method,
                note=p.note,
                entered_by_id=user.id,
                is_deleted=False,
            )
            for p in computed.payments
        ],
    )
    session.add(trip)
    if upload is not None:
        set_upload_status(upload, UploadStatus.SAVED, parsed.number)
    await session.flush()
    return trip


# --- trip queries ---


@dataclass(frozen=True, slots=True)
class TripOverview:
    id: int
    number: int
    departure_date: date
    totals: TripTotals


def trip_totals_from_model(trip: Trip) -> TripTotals:
    """Build TripTotals from a Trip ORM instance with loaded purchases, expenses and sales."""
    purchases = (
        PurchaseLine(
            animal_type=p.animal_type,
            heads=p.heads,
            gross_kg=p.gross_kg,
            net_kg=p.net_kg,
            amount_kzt=p.amount_kzt,
            amount_uzs=p.amount_uzs,
        )
        for p in trip.purchases
    )
    expenses_uzs = (e.amount_uzs for e in trip.expenses)
    sales = (
        SaleLine(
            day=s.day,
            client_key=s.client.name_key,
            client_name=s.client.name,
            product_code=s.product.code,
            animal_type=s.product.animal_type,
            heads=s.heads,
            net_kg=s.net_kg,
            amount_uzs=s.amount_uzs,
        )
        for s in trip.sales
    )
    return calc.trip_totals(purchases, expenses_uzs, sales)


def _trip_load_options():
    return (
        selectinload(Trip.purchases),
        selectinload(Trip.expenses),
        selectinload(Trip.sales).selectinload(Sale.client),
        selectinload(Trip.sales).selectinload(Sale.product),
    )


async def get_trip(session: AsyncSession, trip_id: int, with_payments: bool = False) -> Trip | None:
    options = _trip_load_options()
    if with_payments:
        options += (selectinload(Trip.payments).selectinload(Payment.client),)
    stmt = select(Trip).where(Trip.id == trip_id).options(*options)
    return await session.scalar(stmt)


async def trip_id_by_number(session: AsyncSession, number: int) -> int | None:
    return await session.scalar(select(Trip.id).where(Trip.number == number))


async def count_trips(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(Trip)) or 0


async def list_recent_trips(
    session: AsyncSession, limit: int = 10, offset: int = 0
) -> list[TripOverview]:
    stmt = (
        select(Trip)
        .options(*_trip_load_options())
        .order_by(Trip.departure_date.desc(), Trip.number.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = await session.scalars(stmt)
    return [
        TripOverview(
            id=t.id,
            number=t.number,
            departure_date=t.departure_date,
            totals=trip_totals_from_model(t),
        )
        for t in rows
    ]
