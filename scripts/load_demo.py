"""Load the demo trips (with their payments) into an empty database.

Usage: python scripts/load_demo.py [--reset] [--yes]

Trips go through the same parser and save service as the bot; payments come from the files.
Refuses to run when trips already exist unless --reset is given; --reset empties all business
tables (users and products stay) after confirmation.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from sheepbot.config import get_settings
from sheepbot.db.models import BotUser, Client, Payment, Trip
from sheepbot.db.seed import seed
from sheepbot.db.session import get_engine, get_sessionmaker, init_db
from sheepbot.excel.parser import parse_trip_workbook
from sheepbot.services import balances, trips, users

DEMO_DIR = Path(__file__).resolve().parent.parent / "assets" / "demo"
DEMO_FILES = ("demo_trip_101.xlsx", "demo_trip_102.xlsx")
BUSINESS_TABLES = "payment, sale, purchase, expense, trip, upload, client"


def _confirm_reset(assume_yes: bool) -> bool:
    if assume_yes:
        return True
    url = get_settings().database_url.rsplit("@", 1)[-1]
    answer = input(f"Delete all trips, clients, uploads and payments in {url}? Type 'yes': ")
    return answer.strip() == "yes"


async def _load_trips(session: AsyncSession, admin: BotUser) -> None:
    for name in DEMO_FILES:
        data = (DEMO_DIR / name).read_bytes()
        upload = await trips.create_upload(session, name, data, admin)
        result = await asyncio.to_thread(parse_trip_workbook, data)
        if result.trip is None or result.errors:
            raise SystemExit(f"{name}: parse failed: {result.errors[:5]}")
        await trips.save_trip(session, result.trip, upload, admin)


async def _summary(session: AsyncSession) -> str:
    all_balances = await balances.all_balances(session)
    trip_count = await session.scalar(select(func.count()).select_from(Trip))
    client_count = await session.scalar(
        select(func.count()).select_from(Client).where(Client.is_system.is_(False))
    )
    payment_count = await session.scalar(select(func.count()).select_from(Payment))
    debt = sum(b.balance for b in all_balances if b.balance > 0)
    credit = -sum(b.balance for b in all_balances if b.balance < 0)
    return (
        f"Trips: {trip_count}, clients: {client_count}, payments: {payment_count}\n"
        f"Total debt: {debt:,} UZS, total credit: {credit:,} UZS"
    )


async def main(reset: bool, assume_yes: bool) -> int:
    await init_db()
    settings = get_settings()
    try:
        async with get_sessionmaker()() as session:
            has_trips = await session.scalar(select(func.count()).select_from(Trip))
            if has_trips and not reset:
                print("The database already has trips. Use --reset to replace all business data.")
                return 1
            if reset:
                if not _confirm_reset(assume_yes):
                    print("Cancelled.")
                    return 1
                await session.execute(text(f"TRUNCATE {BUSINESS_TABLES} RESTART IDENTITY CASCADE"))

            await seed(session)
            admin = await users.get_by_telegram_id(session, settings.admin_telegram_id)
            assert admin is not None
            await _load_trips(session, admin)
            await session.commit()
            print(await _summary(session))
    finally:
        await get_engine().dispose()
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="empty business tables first")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.reset, args.yes)))
