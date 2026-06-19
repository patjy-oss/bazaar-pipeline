from sql import get_engine, init_db, insert_snapshot_data, get_last_snapshot_timestamp
from apscheduler.schedulers.blocking import BlockingScheduler
from datetime import datetime, timezone, timedelta
from archive import archive_order_baz
from transform import PackagedData
from loguru import logger
from pathlib import Path
import sys

INTERVAL_SECONDS = 60

path = Path(__file__).parent.parent / "datasets"


def configure_logging():
    logger.remove()

    logger.add(
        sys.stderr,
        format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
        level="INFO",
    )

    logger.add(
        "logs/pipeline.log",
        rotation="10 MB",
        retention="7 days",
        compression="zip",
        level="DEBUG",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}",
    )


def run_pipeline(engine) -> None:
    pipeline = PackagedData()
    snapshot_id = insert_snapshot_data(engine, pipeline)
    logger.success(f"Inserted snapshot id {snapshot_id}")


def next_minute_boundary() -> datetime:
    now = datetime.now(timezone.utc)

    floored = now.replace(second=0, microsecond=0)
    return floored + timedelta(seconds=60)


@logger.catch
def main():
    configure_logging()
    logger.info("Starting bazaar pipeline fetch and transform process...")

    engine = get_engine()
    init_db(engine)
    logger.info("Database schemas initialized/verified.")

    now = datetime.now(timezone.utc)
    last_timestamp = get_last_snapshot_timestamp(engine)
    if last_timestamp is not None:
        age = (now - last_timestamp).total_seconds()
        logger.info(f"Last snapshot was {age} seconds ago (at {last_timestamp})")
        if age < INTERVAL_SECONDS:
            logger.warning(
                f"Last snapshot was only {age} seconds ago; skipping immediate fire to avoid duplication"
            )
        else:
            logger.info(
                f"Last snapshot was {age} seconds ago; safe to fire immediately if needed"
            )
    else:
        logger.info("No prior snapshots exist; fresh start")

    start_time = next_minute_boundary()
    logger.info(f"Scheduler will fire first job at {start_time} UTC")

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        run_pipeline,
        trigger="interval",
        seconds=INTERVAL_SECONDS,
        args=[engine],
        next_run_time=start_time,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        archive_order_baz,
        trigger="cron",
        args=[engine, path],
        hour=0,
        minute=5,
        misfire_grace_time=None,
    )

    scheduler.start()


if __name__ == "__main__":
    main()
