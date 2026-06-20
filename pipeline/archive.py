from sql import snapshots_table, bazaar_aggregates_table, order_book_table
from sqlalchemy import Engine, select, delete, and_, Table
from datetime import datetime, timedelta, timezone
from collections import defaultdict
import pyarrow.dataset as ds
import pyarrow.parquet as pq
from loguru import logger
from pathlib import Path
import pyarrow as pa
import pandas as pd
import shutil
import gc
import os

CHUNK_SIZE = 50

ARCHIVE_TABLES: dict[str, Table] = {
    "bazaar_aggregates": bazaar_aggregates_table,
    "order_book": order_book_table,
}


def _partition_subpath(year: int, month: int, day: int) -> Path:
    return Path(f"year={year}") / f"month={month}" / f"day={day}"


def _write_day_partition(
    engine: Engine,
    table: Table,
    table_name: str,
    snapshot_id: list[int],
    snap_to_timestamp: dict[int, pd.Timestamp],
    staging_root: Path,
    year: int,
    month: int,
    day: int,
):
    staging_part_dir = staging_root / table_name / _partition_subpath(year, month, day)
    staging_file = staging_part_dir / "data.parquet"

    writer: pq.ParquetWriter | None = None
    rows_written = 0

    try:
        for i in range(0, len(snapshot_id), CHUNK_SIZE):
            staged_ids = snapshot_id[i : i + CHUNK_SIZE]

            select_statement = select(table).where(table.c.snapshot_id.in_(staged_ids))
            with engine.connect() as conn:
                df = pd.read_sql(select_statement, con=conn, coerce_float=False)

            if df.empty:
                continue

            df["timestamp"] = df["snapshot_id"].map(snap_to_timestamp)  # type: ignore
            arrow_table = pa.Table.from_pandas(df, preserve_index=False)

            if writer is None:
                staging_part_dir.mkdir(parents=True, exist_ok=True)
                writer = pq.ParquetWriter(
                    where=str(staging_file),
                    schema=arrow_table.schema,
                    compression="zstd",
                )
            writer.write_table(arrow_table)
            rows_written += len(df)

            del df
            del arrow_table
            gc.collect()
    finally:
        if writer is not None:
            writer.close()
    if rows_written == 0:
        return None, 0
    return staging_part_dir, rows_written


def _atomic_replace_dir(staging_dir: Path, live_dir: Path) -> None:
    live_dir.parent.mkdir(parents=True, exist_ok=True)
    if live_dir.exists():
        shutil.rmtree(live_dir)
    os.replace(staging_dir, live_dir)


def archive_order_baz(engine: Engine, path: Path):
    window_end = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    window_start = window_end - timedelta(hours=24)

    select_statement = select(
        snapshots_table.c.snapshot_id, snapshots_table.c.timestamp
    ).where(
        and_(
            snapshots_table.c.timestamp >= window_start,
            snapshots_table.c.timestamp < window_end,
        )
    )

    with engine.connect() as conn:
        snapshots_df = pd.read_sql(select_statement, con=conn)

    if snapshots_df.empty:
        logger.info("No snapshots found for this given range. Exiting.")
        return

    snap_to_timestamp = snapshots_df.set_index("snapshot_id")["timestamp"].to_dict()
    days: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for snapshot_id, ts in snap_to_timestamp.items():
        days[(ts.year, ts.month, ts.day)].append(snapshot_id)

    logger.info(
        f"Found {len(snapshots_df)} snapshots across {len(days)} day-partition(s). "
        "Beginning per-day archival."
    )

    path.mkdir(parents=True, exist_ok=True)

    staging_root = path / ".staging"
    if staging_root.exists():
        shutil.rmtree(staging_root)
    staging_root.mkdir(parents=True, exist_ok=True)

    total_baz_archived = 0
    total_order_archived = 0

    try:
        for year, month, day in sorted(days.keys()):
            snapshot_id = days[(year, month, day)]
            logger.info(
                f"Processing day {year}-{month:02d}-{day:02d} "
                f"({len(snapshot_id)} snapshots)."
            )

            written: dict[str, tuple[Path | None, int]] = {}
            try:
                for table_name, table in ARCHIVE_TABLES.items():
                    written[table_name] = _write_day_partition(
                        engine,
                        table,
                        table_name,
                        snapshot_id,
                        snap_to_timestamp,
                        staging_root,
                        year,
                        month,
                        day,
                    )
            except Exception as ex:
                logger.error(
                    f"Failed writing day {year}-{month:02d}-{day:02d} to staging. "
                    f"Halting. DB rows left intact. Error: {ex}"
                )
                return

            if all(rows == 0 for _, rows in written.values()):
                logger.debug(
                    f"Day {year}-{month:02d}-{day:02d} produced no rows; skipping."
                )
                continue

            try:
                for table_name, (staging_part_dir, rows) in written.items():
                    if staging_part_dir is None or rows == 0:
                        continue

                    live_part_dir = (
                        path / table_name / _partition_subpath(year, month, day)
                    )
                    _atomic_replace_dir(staging_part_dir, live_part_dir)
            except Exception as ex:
                logger.error(
                    f"Failed swapping day {year}-{month:02d}-{day:02d} into live "
                    f"storage. Halting. DB rows left intact. Error: {ex}"
                )
                return

            try:
                with engine.begin() as conn:
                    for i in range(0, len(snapshot_id), CHUNK_SIZE):
                        staged_id = snapshot_id[i : i + CHUNK_SIZE]
                        conn.execute(
                            delete(bazaar_aggregates_table).where(
                                bazaar_aggregates_table.c.snapshot_id.in_(staged_id)
                            )
                        )
                        conn.execute(
                            delete(order_book_table).where(
                                order_book_table.c.snapshot_id.in_(staged_id)
                            )
                        )

            except Exception as ex:
                logger.error(
                    f"Failed deleting day {year}-{month:02d}-{day:02d} from DB after "
                    f"successful archive. Will re-archive (idempotent) next run. "
                    f"Error: {ex}"
                )
                raise

            total_baz_archived += written["bazaar_aggregates"][1]
            total_order_archived += written["order_book"][1]

            logger.debug(
                f"Successfully archived and deleted day {year}-{month:02d}-{day:02d}."
            )

        logger.success(
            f"Archival complete. Archived {total_order_archived} order rows and "
            f"{total_baz_archived} bazaar rows across {len(days)} day-partition(s)."
        )

    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root)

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
