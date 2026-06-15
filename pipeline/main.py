import sys
from loguru import logger  # type: ignore
from transform import PackagedData  # type:ignore
from sql import get_engine, init_db, insert_snapshot_data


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


@logger.catch
def main():
    configure_logging()
    logger.info("Starting bazaar pipeline fetch and transform process...")
    
    # 1. Get database engine and initialize tables if they don't exist
    engine = get_engine()
    init_db(engine)
    logger.info("Database schemas initialized/verified.")

    # 2. Fetch and package raw API data
    pipeline = PackagedData()
    
    # 3. Write data transactionally to PostgreSQL
    logger.info("Writing snapshot and facts to database...")
    snapshot_id = insert_snapshot_data(engine, pipeline)
    
    logger.success(
        f"Pipeline run completed! Inserted snapshot ID: {snapshot_id}"
    )


if __name__ == "__main__":
    main()

