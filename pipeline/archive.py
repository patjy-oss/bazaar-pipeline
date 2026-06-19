from sql import snapshots_table, bazaar_aggregates_table, order_book_table
from sqlalchemy import Engine, select, delete, and_
from datetime import datetime, timedelta, timezone
import pyarrow.dataset as ds
from loguru import logger
from pathlib import Path
import pandas as pd
import gc


def archive_order_baz(engine: Engine, path: Path):
    time = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    twenty_four_ago = time - timedelta(hours=24)

    select_statement = select(
        snapshots_table.c.snapshot_id, snapshots_table.c.timestamp
    ).where(
        and_(
            snapshots_table.c.timestamp >= twenty_four_ago,
            snapshots_table.c.timestamp < time,
        )
    )

    with engine.begin() as conn:
        snapshot_df = pd.read_sql(select_statement, con=conn)

    if snapshot_df.empty:
        logger.info("No snapshots found for this given range. Exiting.")
        return

    snap_to_timestamp = snapshot_df.set_index("snapshot_id")["timestamp"].to_dict()
    target_range = snapshot_df["snapshot_id"].tolist()

    logger.info(
        f"Found {len(target_range)} snapshots to process. Beginning batch processing."
    )

    CHUNK_SIZE = 50
    total_order_deleted = 0
    total_baz_deleted = 0
    for i in range(0, len(target_range), CHUNK_SIZE):
        staged_range = target_range[i : i + CHUNK_SIZE]

        select_baz = select(bazaar_aggregates_table).where(
            bazaar_aggregates_table.c.snapshot_id.in_(staged_range)
        )
        select_order = select(order_book_table).where(
            order_book_table.c.snapshot_id.in_(staged_range)
        )

        with engine.begin() as conn:
            baz_df = pd.read_sql(select_baz, con=conn)
            order_df = pd.read_sql(select_order, con=conn)

        if baz_df.empty and order_df.empty:
            continue

        try:
            if not baz_df.empty:
                baz_df["timestamp"] = baz_df["snapshot_id"].map(snap_to_timestamp)  # type: ignore
                baz_df["year"] = baz_df["timestamp"].dt.year
                baz_df["month"] = baz_df["timestamp"].dt.month
                baz_df["day"] = baz_df["timestamp"].dt.day

                baz_path = path / "bazaar_aggregates"

                baz_df.to_parquet(
                    path=baz_path,
                    engine="pyarrow",
                    compression="zstd",
                    partition_cols=["year", "month", "day"],
                )

                total_baz_deleted += len(baz_df)

            if not order_df.empty:
                order_df["timestamp"] = order_df["snapshot_id"].map(snap_to_timestamp)  # type: ignore
                order_df["year"] = order_df["timestamp"].dt.year
                order_df["month"] = order_df["timestamp"].dt.month
                order_df["day"] = order_df["timestamp"].dt.day

                order_path = path / "order_book"

                order_df.to_parquet(
                    path=order_path,
                    engine="pyarrow",
                    compression="zstd",
                    partition_cols=["year", "month", "day"],
                )

                total_order_deleted += len(order_df)

        except Exception as ex:
            logger.error(f"Failed writing chunk to Parquet. Halting batch. Error: {ex}")
            return

        try:
            with engine.begin() as conn:
                conn.execute(
                    delete(bazaar_aggregates_table).where(
                        bazaar_aggregates_table.c.snapshot_id.in_(staged_range)
                    )
                )
                conn.execute(
                    delete(order_book_table).where(
                        order_book_table.c.snapshot_id.in_(staged_range)
                    )
                )
        except Exception as ex:
            logger.error(f"Failed deleting chunk from DB. Error: {ex}")
            raise

        del baz_df
        del order_df
        gc.collect()

        logger.debug(f"Successfully archived and deletech batch {i // CHUNK_SIZE}.")

    logger.success(
        f"Archival complete. Archived {total_order_deleted} order rows and {total_baz_deleted} bazaar rows."
    )

    try:
        if (path / "bazaar_aggregates").exists():
            ds_baz = ds.dataset(
                path / "bazaar_aggregates", format="parquet", partitioning="hive"
            )
            logger.info(f"Bazaar parquet schema valid. Files: {len(ds_baz.files)}")

        if (path / "order_book").exists():
            ds_order = ds.dataset(
                path / "order_book", format="parquet", partitioning="hive"
            )
            logger.info(f"Order schema valid. Files: {len(ds_order.files)}")

    except Exception as ex:
        logger.error(f"Post-archival dataset validation failed: {ex}")
