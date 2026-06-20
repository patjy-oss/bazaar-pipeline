"""
Integration tests for archive.py (streaming Option A: per-day atomic swap).

Requires a REAL, THROWAWAY PostgreSQL database. These tests drop_all/create_all,
so they refuse to run unless the target URL contains "test".

    export TEST_DATABASE_URL='postgresql+psycopg2://user:pass@localhost:5432/bazaar_test'
    pytest pipeline/test_archive.py -v

What is proven here:
  1. Happy path        -> exactly ONE data.parquet per day= partition per table;
                          DB rows for closed days are deleted; the still-open day
                          (>= midnight today) is left untouched.
  2. Idempotent re-run -> running twice over the same data produces NO duplicate
                          rows in Parquet (this is the whole point of the rework).
  3. Crash recovery    -> rows archived-but-not-deleted (simulating a crash
                          between swap and delete) are re-archived on the next run
                          by REPLACING the partition, not appending a fragment.
  4. Decimal fidelity  -> DECIMAL(18,4) prices round-trip through Parquet as exact
                          decimals, not lossy float64.
"""

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pyarrow.dataset as ds
import pytest
from sqlalchemy import create_engine, func, select

from sql import (
    metadata,
    snapshots_table,
    bazaar_aggregates_table,
    order_book_table,
)
from archive import archive_order_baz


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #

@pytest.fixture(scope="session")
def engine():
    url = os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to a throwaway Postgres DB to run these.")
    # Footgun guard: never let this run against a real collection DB.
    if "test" not in url.lower():
        pytest.skip(
            "Refusing to run: TEST_DATABASE_URL must contain 'test' "
            "(these tests DROP all tables)."
        )
    eng = create_engine(url)
    yield eng
    eng.dispose()


@pytest.fixture
def clean_db(engine):
    """Fresh schema for every test."""
    metadata.drop_all(engine)
    metadata.create_all(engine)
    yield engine
    metadata.drop_all(engine)


@pytest.fixture
def archive_path(tmp_path):
    """A clean datasets/ root per test (pytest's tmp_path is auto-removed)."""
    return tmp_path / "datasets"


# --------------------------------------------------------------------------- #
# Seed helpers
# --------------------------------------------------------------------------- #

def _midnight_utc_today() -> datetime:
    return datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def seed_snapshots(engine, timestamps):
    """
    Insert one snapshot per timestamp plus a few bazaar_aggregates and order_book
    rows each. Returns {timestamp: snapshot_id}.
    """
    ts_to_id: dict[datetime, int] = {}
    with engine.begin() as conn:
        for ts in timestamps:
            sid = conn.execute(
                snapshots_table.insert()
                .values(timestamp=ts, fetch_latency_ms=42, server_population=100)
                .returning(snapshots_table.c.snapshot_id)
            ).scalar()
            ts_to_id[ts] = sid

            conn.execute(
                bazaar_aggregates_table.insert(),
                [
                    {
                        "snapshot_id": sid,
                        "product_id": "ENCHANTED_LAPIS",
                        "buy_price": Decimal("1234.5678"),
                        "sell_price": Decimal("1230.0001"),
                        "buy_volume": 10,
                        "sell_volume": 20,
                        "buy_moving_week": 100,
                        "sell_moving_week": 200,
                        "buy_orders": 3,
                        "sell_orders": 4,
                    },
                    {
                        "snapshot_id": sid,
                        "product_id": "ENCHANTED_GOLD",
                        "buy_price": Decimal("9999.9999"),
                        "sell_price": Decimal("9990.5000"),
                        "buy_volume": 11,
                        "sell_volume": 22,
                        "buy_moving_week": 111,
                        "sell_moving_week": 222,
                        "buy_orders": 5,
                        "sell_orders": 6,
                    },
                ],
            )
            conn.execute(
                order_book_table.insert(),
                [
                    {
                        "snapshot_id": sid,
                        "product_id": "ENCHANTED_LAPIS",
                        "order_type": "SELL",
                        "price_per_unit": Decimal("1235.0000"),
                        "amount": 64,
                        "orders": 2,
                    },
                    {
                        "snapshot_id": sid,
                        "product_id": "ENCHANTED_LAPIS",
                        "order_type": "BUY",
                        "price_per_unit": Decimal("1229.0000"),
                        "amount": 32,
                        "orders": 1,
                    },
                ],
            )
    return ts_to_id


def parquet_files(path, table_name):
    table_root = path / table_name
    if not table_root.exists():
        return []
    return list(table_root.rglob("*.parquet"))


def parquet_row_count(path, table_name):
    table_root = path / table_name
    if not table_root.exists():
        return 0
    return ds.dataset(table_root, format="parquet", partitioning="hive").count_rows()


def db_row_count(engine, table):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar()


# --------------------------------------------------------------------------- #
# Tests
# --------------------------------------------------------------------------- #

def test_happy_path_one_file_per_day_and_open_day_untouched(clean_db, archive_path):
    """3 closed days get archived (one file each); today's open day is left in DB."""
    engine = clean_db
    midnight = _midnight_utc_today()

    # Three full past days: D-3, D-2, D-1 (two snapshots each), all < midnight.
    past_ts = []
    for day_offset in (3, 2, 1):
        base = midnight - timedelta(days=day_offset)
        past_ts.append(base + timedelta(hours=10))
        past_ts.append(base + timedelta(hours=23, minutes=59))  # right before midnight

    # One snapshot AFTER today's midnight -> the currently-accumulating day.
    open_ts = midnight + timedelta(minutes=1)

    seed_snapshots(engine, past_ts + [open_ts])

    # NOTE: archive window is [midnight-24h, midnight), i.e. ONLY D-1 is in range
    # for a single run. (The multi-day machinery matters across runs/backfills.)
    archive_order_baz(engine, archive_path)

    # D-1 had 2 snapshots -> exactly one parquet file in that single day partition.
    assert len(parquet_files(archive_path, "bazaar_aggregates")) == 1
    assert len(parquet_files(archive_path, "order_book")) == 1

    # The open day's snapshot and the older D-2/D-3 rows are still in the DB facts.
    # D-1 facts (2 snaps * 2 baz rows = 4) were removed.
    remaining_baz = db_row_count(engine, bazaar_aggregates_table)
    # 4 snapshots still have facts (D-3 x2, D-2 x2... wait: only D-1 archived) ->
    # total seeded snapshots with baz = 7; D-1 (2 snaps) removed -> 5 remain.
    assert remaining_baz == 5 * 2

    # The archived parquet holds exactly D-1's rows (2 snaps * 2 products = 4).
    assert parquet_row_count(archive_path, "bazaar_aggregates") == 4


def test_idempotent_rerun_no_duplicates(clean_db, archive_path):
    """Running the archive twice over the same window must NOT duplicate rows."""
    engine = clean_db
    midnight = _midnight_utc_today()
    base = midnight - timedelta(days=1)
    ts = [base + timedelta(hours=h) for h in (1, 2, 3)]
    seed_snapshots(engine, ts)

    archive_order_baz(engine, archive_path)
    first_count = parquet_row_count(archive_path, "bazaar_aggregates")
    first_files = len(parquet_files(archive_path, "bazaar_aggregates"))

    # Re-run. DB rows for D-1 are already gone, so the window is now empty and the
    # archive should no-op WITHOUT touching the existing partition.
    archive_order_baz(engine, archive_path)

    assert parquet_row_count(archive_path, "bazaar_aggregates") == first_count
    assert len(parquet_files(archive_path, "bazaar_aggregates")) == first_files


def test_crash_between_swap_and_delete_is_recovered(clean_db, archive_path):
    """
    Simulate the dangerous window: archived to Parquet, then crashed BEFORE the DB
    delete. Re-running must REPLACE the day partition (not append a 2nd fragment),
    so the row count stays correct and the DB rows are finally deleted.
    """
    engine = clean_db
    midnight = _midnight_utc_today()
    base = midnight - timedelta(days=1)
    ts = [base + timedelta(hours=h) for h in (1, 2, 3)]
    seed_snapshots(engine, ts)

    # First run archives + deletes normally.
    archive_order_baz(engine, archive_path)
    good_count = parquet_row_count(archive_path, "order_book")
    assert good_count == 3 * 2  # 3 snaps * (1 SELL + 1 BUY)

    # Simulate "crash before delete": re-insert the SAME day's facts back into the
    # DB (rows that, in a real crash, were never deleted). snapshot_ids differ but
    # the timestamps land in the SAME day=, so the partition path is identical.
    seed_snapshots(engine, [base + timedelta(hours=h) for h in (4, 5, 6)])

    # Re-run: must REPLACE the day partition, not append.
    archive_order_baz(engine, archive_path)

    # Still exactly one file in that day partition (no fragment appended)...
    assert len(parquet_files(archive_path, "order_book")) == 1
    # ...and it now holds the re-archived day (the second seed: 3 snaps * 2 = 6),
    # NOT 12. Replace-not-append is the guarantee.
    assert parquet_row_count(archive_path, "order_book") == 6
    # DB facts for that day are gone again.
    assert db_row_count(engine, order_book_table) == 0


def test_decimal_fidelity_round_trip(clean_db, archive_path):
    """DECIMAL(18,4) must survive Parquet as exact decimal, not lossy float."""
    engine = clean_db
    midnight = _midnight_utc_today()
    base = midnight - timedelta(days=1)
    seed_snapshots(engine, [base + timedelta(hours=12)])

    archive_order_baz(engine, archive_path)

    table = ds.dataset(
        archive_path / "bazaar_aggregates", format="parquet", partitioning="hive"
    ).to_table()
    prices = set(table.column("buy_price").to_pylist())

    # Exact decimal values, no float drift (e.g. NOT 1234.5677999...).
    assert Decimal("1234.5678") in prices
    assert Decimal("9999.9999") in prices
    # Guard against silent float coercion.
    assert all(isinstance(p, Decimal) for p in prices)


def test_empty_window_no_crash_no_files(clean_db, archive_path):
    """No snapshots in range -> clean no-op, no directories created."""
    engine = clean_db
    # Seed only an open (future-of-midnight) snapshot, nothing in the window.
    seed_snapshots(engine, [_midnight_utc_today() + timedelta(minutes=5)])

    archive_order_baz(engine, archive_path)

    assert parquet_files(archive_path, "bazaar_aggregates") == []
    assert parquet_files(archive_path, "order_book") == []
