from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from sheepbot.api import texts
from sheepbot.api.auth import CurrentUser, UploadUser
from sheepbot.api.deps import Session
from sheepbot.api.schemas import (
    RowResultOut,
    TotalsOut,
    TripClientRowOut,
    TripEconomicsRowOut,
    TripInput,
    TripListItemOut,
    TripPageOut,
    TripPreviewOut,
    TripProductRowOut,
    TripPurchaseRowOut,
    TripSavedOut,
    TripSummaryOut,
)
from sheepbot.api.trip_form import input_from_parsed, parsed_from_trip, validated
from sheepbot.domain.calculations import TripTotals
from sheepbot.reports.data import PurchaseTypeRow, trip_summary_data
from sheepbot.services import trips

router = APIRouter()


def _opt(value: object | None) -> str | None:
    return None if value is None else str(value)


def _totals_out(t: TripTotals) -> TotalsOut:
    return TotalsOut(
        revenue=str(t.revenue_uzs),
        cost=str(t.cost_uzs),
        profit=str(t.profit_uzs),
        margin_pct=_opt(t.margin_pct),
    )


@router.get("/trips")
async def list_trips(
    _: CurrentUser,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TripPageOut:
    items = await trips.list_recent_trips(session, limit, offset)
    return TripPageOut(
        items=[
            TripListItemOut(
                number=t.number,
                departure_date=t.departure_date,
                purchased_heads=t.totals.purchases.heads,
                revenue=str(t.totals.revenue_uzs),
                cost=str(t.totals.cost_uzs),
                profit=str(t.totals.profit_uzs),
                margin_pct=_opt(t.totals.margin_pct),
            )
            for t in items
        ],
        total=await trips.count_trips(session),
    )


@router.post("/trips/preview")
async def preview_trip(body: TripInput, _: UploadUser, session: Session) -> TripPreviewOut:
    """Validate like an uploaded file and calculate like the bot preview; saves nothing."""
    preview = await trips.build_preview(session, validated(body))
    t, c = preview.totals, preview.computed
    existing = None
    if preview.replaces_existing:
        trip_id = await trips.trip_id_by_number(session, preview.number)
        old = await trips.get_trip(session, trip_id) if trip_id is not None else None
        existing = _totals_out(trips.trip_totals_from_model(old)) if old is not None else None
    return TripPreviewOut(
        number=preview.number,
        replaces_existing=preview.replaces_existing,
        existing=existing,
        new_client_names=preview.new_client_names,
        warnings=preview.warnings,
        purchased_heads=t.purchases.heads,
        purchased_net_kg=str(t.purchases.net_kg),
        purchases_uzs=str(t.purchases.amount_uzs),
        expenses_uzs=str(t.expenses_uzs),
        sold_heads=t.sales.heads,
        sold_net_kg=str(t.sales.net_kg),
        sale_lines=t.sales.lines,
        clients=len(t.sales_by_client),
        payments_count=len(c.payments),
        payments_uzs=str(c.payments_uzs),
        revenue=str(t.revenue_uzs),
        cost=str(t.cost_uzs),
        profit=str(t.profit_uzs),
        margin_pct=_opt(t.margin_pct),
        purchases=[
            RowResultOut(net_kg=str(line.net_kg), amount_uzs=str(line.amount_uzs))
            for _, line in c.purchases
        ],
        expenses=[RowResultOut(amount_uzs=str(e.amount_uzs)) for e in c.expenses],
        sales=[
            RowResultOut(
                net_kg=str(s.line.net_kg),
                amount_uzs=str(s.line.amount_uzs),
                paid_uzs=str(s.paid_uzs),
            )
            for s in c.sales
        ],
    )


@router.put("/trips/{number}")
async def save_trip(
    number: int,
    body: TripInput,
    user: UploadUser,
    session: Session,
    upload_id: Annotated[int | None, Query()] = None,
) -> TripSavedOut:
    """Create the trip, or replace the trip with this number (as a re-uploaded file does).

    `upload_id` comes from `POST /uploads/parse` when the form was filled from a file; the trip
    is then linked to that upload and the upload is marked saved.
    """
    parsed = validated(body)
    if parsed.number != number:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, texts.TRIP_NUMBER_MISMATCH)
    upload = None
    if upload_id is not None:
        upload = await trips.get_pending_upload(session, upload_id, user)
        if upload is None:
            raise HTTPException(status.HTTP_409_CONFLICT, texts.UPLOAD_EXPIRED)
    await trips.save_trip(session, parsed, upload, user)
    await session.commit()
    return TripSavedOut(number=number)


@router.get("/trips/{number}/input")
async def trip_input(number: int, _: UploadUser, session: Session) -> TripInput:
    """The stored trip in the form's shape, for editing."""
    trip_id = await trips.trip_id_by_number(session, number)
    trip = (
        await trips.get_trip(session, trip_id, with_payments=True) if trip_id is not None else None
    )
    if trip is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, texts.TRIP_NOT_FOUND)
    return input_from_parsed(parsed_from_trip(trip))


def _purchase_out(row: PurchaseTypeRow) -> TripPurchaseRowOut:
    return TripPurchaseRowOut(
        type_label=row.type_label,
        heads=row.heads,
        net_kg=str(row.net_kg),
        amount_kzt=str(row.amount_kzt),
        amount_uzs=str(row.amount_uzs),
    )


@router.get("/trips/{number}")
async def get_trip(number: int, _: CurrentUser, session: Session) -> TripSummaryOut:
    """Same figures as the upload preview and the trip summary report."""
    trip_id = await trips.trip_id_by_number(session, number)
    data = await trip_summary_data(session, trip_id) if trip_id is not None else None
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, texts.TRIP_NOT_FOUND)
    return TripSummaryOut(
        number=data.number,
        departure_date=data.departure_date,
        arrival_date=data.arrival_date,
        rate_kzt=str(data.rate_kzt),
        rate_usd=str(data.rate_usd),
        note=data.note,
        purchases=[_purchase_out(row) for row in data.purchases_by_type],
        purchase_total=_purchase_out(data.purchase_totals),
        expenses_uzs=str(data.expenses_uzs),
        sales_by_product=[
            TripProductRowOut(
                product_name=row.product_name,
                heads=row.heads,
                net_kg=str(row.net_kg),
                avg_price_uzs=str(row.avg_price_uzs),
                amount_uzs=str(row.amount_uzs),
            )
            for row in data.sales_by_product
        ],
        sales_by_client=[
            TripClientRowOut(
                client_name=row.client_name,
                heads=row.heads,
                net_kg=str(row.net_kg),
                amount_uzs=str(row.amount_uzs),
            )
            for row in data.sales_by_client
        ],
        economics=[
            TripEconomicsRowOut(
                type_label=row.type_label,
                purchased_heads=row.purchased_heads,
                sold_heads=row.sold_heads,
                cost_per_kg=_opt(row.cost_per_kg),
                avg_sale_price=_opt(row.avg_sale_price),
                diff_per_kg=_opt(row.diff_per_kg),
            )
            for row in data.type_economics
        ],
        revenue=str(data.revenue_uzs),
        cost=str(data.cost_uzs),
        profit=str(data.profit_uzs),
        margin_pct=_opt(data.margin_pct),
    )
