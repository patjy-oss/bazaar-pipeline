import os
from datetime import datetime
from loguru import logger
from sqlalchemy import (
    MetaData,
    Table,
    Column,
    Integer,
    String,
    BigInteger,
    Numeric,
    DateTime,
    ForeignKey,
    Index,
    UniqueConstraint,
    create_engine,
    select,
    update,
    Engine,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, insert
from transform import PackagedData

metadata = MetaData()

dim_mayor = Table(
    "dim_mayor",
    metadata,
    Column("mayor_dim_id", Integer, primary_key=True, autoincrement=True),
    Column("mayor_key", String, nullable=False),
    Column("mayor_name", String, nullable=False),
    Column("perks", ARRAY(String), nullable=False),
    Column("minister_key", String, nullable=True),
    Column("minister_name", String, nullable=True),
    Column("minister_perk", String, nullable=True),
    Column("valid_from", DateTime(timezone=True), nullable=False),
    Column("valid_to", DateTime(timezone=True), nullable=True),
    Index("idx_dim_mayor_key", "mayor_key"),
    Index("idx_dim_mayor_valid_from", "valid_from"),
    Index("idx_dim_mayor_valid_to", "valid_to"),
)

dim_bingo = Table(
    "dim_bingo",
    metadata,
    Column("bingo_dim_id", Integer, primary_key=True, autoincrement=True),
    Column("bingo_id", Integer, nullable=False),
    Column("start", BigInteger, nullable=False),
    Column("end", BigInteger, nullable=False),
    Column("modifier", String, nullable=False),
    Index("idx_dim_bingo_id", "bingo_id"),
    Index("idx_dim_bingo_start", "start"),
    UniqueConstraint("bingo_id", name="uq_dim_bingo_info"),
)

snapshots = Table(
    "snapshots",
    metadata,
    Column("snapshot_id", Integer, primary_key=True, autoincrement=True),
    Column("timestamp", DateTime(timezone=True), unique=True, nullable=False),
    Column("bazaar_last_updated", BigInteger, nullable=True),
    Column("fetch_latency_ms", Integer, nullable=False),
    Column("server_population", Integer, nullable=False),
    Column(
        "mayor_dim_id", Integer, ForeignKey("dim_mayor.mayor_dim_id"), nullable=True
    ),
    Column(
        "bingo_dim_id", Integer, ForeignKey("dim_bingo.bingo_dim_id"), nullable=True
    ),
    Index("idx_snapshots_timestamp", "timestamp"),
)

bazaar_aggregates = Table(
    "bazaar_aggregates",
    metadata,
    Column(
        "snapshot_id", Integer, ForeignKey("snapshots.snapshot_id"), primary_key=True
    ),
    Column("product_id", String, primary_key=True),
    Column("buy_price", Numeric(18, 4), nullable=False),
    Column("sell_price", Numeric(18, 4), nullable=False),
    Column("buy_volume", BigInteger, nullable=False),
    Column("sell_volume", BigInteger, nullable=False),
    Column("buy_moving_week", BigInteger, nullable=False),
    Column("sell_moving_week", BigInteger, nullable=False),
    Column("buy_orders", Integer, nullable=False),
    Column("sell_orders", Integer, nullable=False),
    Index("idx_bazaar_aggregates_prod_snap", "product_id", "snapshot_id"),
)

order_book = Table(
    "order_book",
    metadata,
    Column(
        "snapshot_id", Integer, ForeignKey("snapshots.snapshot_id"), primary_key=True
    ),
    Column("product_id", String, primary_key=True),
    Column("order_type", String, primary_key=True),  # 'BUY' or 'SELL'
    Column("price_per_unit", Numeric(18, 4), primary_key=True),
    Column("amount", Integer, nullable=False),
    Column("orders", Integer, nullable=False),
    Index("idx_order_book_prod_snap", "product_id", "snapshot_id"),
)

fact_election_candidates = Table(
    "fact_election_candidates",
    metadata,
    Column(
        "snapshot_id", Integer, ForeignKey("snapshots.snapshot_id"), primary_key=True
    ),
    Column("year", Integer, nullable=False),
    Column("candidate_key", String, primary_key=True),
    Column("candidate_name", String, nullable=False),
    Column("perks", ARRAY(String), nullable=False),
    Column("votes", BigInteger, nullable=False),
    Index("idx_election_candidates_snap_key", "snapshot_id", "candidate_key"),
    Index("idx_election_candidates_year", "year"),
)
dim_bingo_goals = Table(
    "dim_bingo_goals",
    metadata,
    Column("bingo_goal_dim_id", Integer, primary_key=True, autoincrement=True),
    Column(
        "bingo_dim_id", Integer, ForeignKey("dim_bingo.bingo_dim_id"), nullable=False
    ),
    Column("goal_id", String, nullable=False),
    Column("goal_type", String, nullable=False),  # 'GLOBAL' or 'PERSONAL'
    Column("required_amount", Integer, nullable=True),  # PERSONAL only
    Column("tiers", ARRAY(BigInteger), nullable=True),  # GLOBAL only
    UniqueConstraint("bingo_dim_id", "goal_id", name="uq_bingo_goal"),
    Index("idx_dim_bingo_goals_dim_id", "bingo_dim_id"),
    Index("idx_dim_bingo_goals_goal_id", "goal_id"),
)

fact_bingo_goal_progress = Table(
    "fact_bingo_goal_progress",
    metadata,
    Column(
        "snapshot_id", Integer, ForeignKey("snapshots.snapshot_id"), primary_key=True
    ),
    Column(
        "bingo_goal_dim_id",
        Integer,
        ForeignKey("dim_bingo_goals.bingo_goal_dim_id"),
        primary_key=True,
    ),
    Column("progress", BigInteger, nullable=False),
    Index("idx_bingo_progress_snap", "snapshot_id"),
    Index("idx_bingo_progress_goal_dim", "bingo_goal_dim_id"),
)

dim_fire_sales = Table(
    "dim_fire_sales",
    metadata,
    Column("fire_sale_dim_id", Integer, primary_key=True, autoincrement=True),
    Column("item_id", String, nullable=False),
    Column("amount", Integer, nullable=False),
    Column("price", Integer, nullable=False),
    Column("start", BigInteger, nullable=False),
    Column("end", BigInteger, nullable=False),
    Column(
        "first_seen_snapshot_id",
        Integer,
        ForeignKey("snapshots.snapshot_id"),
        nullable=False,
    ),
    UniqueConstraint("item_id", "start", name="uq_fire_sale_item_start"),
    Index("idx_dim_fire_sales_item_id", "item_id"),
    Index("idx_dim_fire_sales_start", "start"),
)


def get_engine() -> Engine:
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        logger.error("DATABASE_URL environment variable is not set")
        raise ValueError("DATABASE_URL environment variable is not set")
    recycle_time = 3600
    logger.debug(
        f"Creating database engine with pool_recycle={recycle_time}s and pool_pre_ping=True..."
    )
    engine = create_engine(db_url, pool_recycle=recycle_time, pool_pre_ping=True)
    logger.debug("Database engine created successfully with daemon-safe pool settings.")
    return engine


def init_db(engine: None | Engine = None) -> None:
    if engine is None:
        logger.debug("No engine provided to init_db, getting a new engine")
        engine = get_engine()
    logger.info("Initializing database schemas...")
    metadata.create_all(engine)
    logger.info("Database schemas initialized.")


def get_last_snapshot_timestamp(engine: Engine) -> datetime | None:
    with engine.begin() as conn:
        select_statement = select(func.max(snapshots.c.timestamp))
        last_timestamp = conn.execute(select_statement).scalar()

        return last_timestamp


def insert_snapshot_data(engine: Engine, packaged_data: PackagedData) -> int:
    wall_time = packaged_data.response.timestamp
    logger.info(f"Starting database update for snapshot timestamp: {wall_time}")

    mayor_dim = packaged_data.get_mayor_dimensional()
    bingo_dim = packaged_data.get_bingo_dimensional()
    fetched_snapshots = packaged_data.get_snapshots()
    baz_aggregates = packaged_data.get_bazaar_aggregates()
    ord_book = packaged_data.get_order_book()
    fire_sales = packaged_data.get_fire_sales()
    bingo_goals_dim = packaged_data.get_bingo_goals_dim()
    bingo_goals_fact = packaged_data.get_bingo_goals_fact()
    candidates = packaged_data.get_mayor_fact()

    with engine.begin() as conn:
        mayor_dim_id = None
        if mayor_dim:
            new_mayor_name = mayor_dim.get("mayor_name", "")

            select_statement = select(
                dim_mayor.c.mayor_name, dim_mayor.c.mayor_dim_id
            ).where(dim_mayor.c.valid_to.is_(None))
            result_row = conn.execute(select_statement).one_or_none()

            if result_row is None:
                logger.info(
                    f"No active mayor found. Inserting initial mayor: {new_mayor_name}"
                )
                insert_statement = (
                    insert(dim_mayor)
                    .values(**mayor_dim)
                    .returning(dim_mayor.c.mayor_dim_id)
                )
                mayor_dim_id = conn.execute(insert_statement).scalar()
            elif new_mayor_name != result_row.mayor_name:
                logger.info(
                    f"Mayor transition detected: {result_row.mayor_name} -> {new_mayor_name}. "
                    "Updating valid_to and inserting new mayor row."
                )
                conn.execute(
                    update(dim_mayor)
                    .where(dim_mayor.c.mayor_dim_id == result_row.mayor_dim_id)
                    .values(valid_to=wall_time)
                )
                insert_statement = (
                    insert(dim_mayor)
                    .values(**mayor_dim)
                    .returning(dim_mayor.c.mayor_dim_id)
                )
                mayor_dim_id = conn.execute(insert_statement).scalar()
            else:
                mayor_dim_id = result_row.mayor_dim_id
                logger.debug(
                    f"Active mayor unchanged: {new_mayor_name} (dim_id: {mayor_dim_id})"
                )
        else:
            search_row = conn.execute(
                select(dim_mayor.c.mayor_dim_id).where(dim_mayor.c.valid_to.is_(None))
            ).one_or_none()
            mayor_dim_id = search_row.mayor_dim_id if search_row else None
            if search_row:
                logger.warning(
                    f"Mayor data missing from raw API response. "
                    f"Mapping to last known active mayor (dim_id: {mayor_dim_id})."
                )
            else:
                logger.warning(
                    "Mayor data missing and no active mayor found in the database."
                )

        bingo_dim_id = None
        if bingo_dim:
            insert_statement = insert(dim_bingo).values(**bingo_dim)

            upsert_statement = insert_statement.on_conflict_do_nothing(
                constraint="uq_dim_bingo_info"
            ).returning(dim_bingo.c.bingo_dim_id)

            bingo_dim_id = conn.execute(upsert_statement).scalar()
            if bingo_dim_id is None:
                select_statement = select(dim_bingo.c.bingo_dim_id).where(
                    dim_bingo.c.bingo_id == bingo_dim["bingo_id"]
                )
                bingo_dim_id = conn.execute(select_statement).scalar()
                logger.debug(
                    f"Bingo event {bingo_dim['bingo_id']} already exists (dim_id: {bingo_dim_id})"
                )
            else:
                logger.info(
                    f"Inserted new bingo event {bingo_dim['bingo_id']} (dim_id: {bingo_dim_id})"
                )
        else:
            logger.debug("No active bingo event detected.")

        snapshot_insert_statement = (
            insert(snapshots)
            .values(
                **fetched_snapshots,
                mayor_dim_id=mayor_dim_id,
                bingo_dim_id=bingo_dim_id,
            )
            .returning(snapshots.c.snapshot_id)
        )
        snapshot_id = conn.execute(snapshot_insert_statement).scalar()

        if snapshot_id is None:
            raise RuntimeError("Failed to insert snapshot: no snapshot_id was returned")

        logger.debug(f"Inserted snapshot record (snapshot_id: {snapshot_id})")

        baz_data = [{"snapshot_id": snapshot_id, **b} for b in baz_aggregates]
        ord_data = [{"snapshot_id": snapshot_id, **o} for o in ord_book]
        candidate_data = [{"snapshot_id": snapshot_id, **c} for c in candidates]
        fire_sales_data = [
            {**fire_sale, "first_seen_snapshot_id": snapshot_id}
            for fire_sale in fire_sales
        ]
        bingo_goals_dim_data = [
            {"bingo_dim_id": bingo_dim_id, **bingo_goal}
            for bingo_goal in bingo_goals_dim
        ]

        if fire_sales:
            insert_statement = insert(dim_fire_sales)

            upsert_statement = insert_statement.on_conflict_do_nothing(
                constraint="uq_fire_sale_item_start"
            ).returning(dim_fire_sales.c.item_id)

            result = conn.execute(upsert_statement, fire_sales_data).all()
            inserted_ids = set(result)

            logger.info(f"Inserted Fire Sale for item ids: {inserted_ids}")
            ## avoid finding conflict, overhead
        else:
            logger.debug("No new fire sales")

        if bingo_goals_dim:
            insert_statement = insert(dim_bingo_goals)

            upsert_statement = insert_statement.on_conflict_do_nothing(
                constraint="uq_bingo_goal"
            ).returning(dim_bingo_goals.c.bingo_goal_dim_id)

            result = conn.execute(upsert_statement, bingo_goals_dim_data).all()
            inserted_ids = set(result)

            logger.info(f"Inserted bingo goals for ids: {inserted_ids}")
            ## avoid finding conflict, overhead
        else:
            logger.debug("No data on goals")

        if bingo_goals_fact:
            fact_bingo_goal_progress_data = []
            for global_goal in bingo_goals_fact:
                select_statement = select(dim_bingo_goals.c.bingo_goal_dim_id).where(
                    (global_goal["goal_id"] == dim_bingo_goals.c.goal_id)
                    & (dim_bingo_goals.c.bingo_dim_id == bingo_dim_id)
                )
                bing_dim_id_local = conn.execute(select_statement).scalar()
                fact_bingo_goal_progress_data.append(
                    {
                        "snapshot_id": snapshot_id,
                        "bingo_goal_dim_id": bing_dim_id_local,
                        "progress": global_goal["progress"],
                    }
                )

            conn.execute(
                insert(fact_bingo_goal_progress), fact_bingo_goal_progress_data
            )
            logger.debug(
                f"Inserted {len(fact_bingo_goal_progress_data)} bingo progress entries"
            )
        else:
            logger.debug("No data on goal progress")

        if baz_data:
            conn.execute(insert(bazaar_aggregates), baz_data)
            logger.debug(f"Inserted {len(baz_data)} bazaar aggregate entries.")

        if ord_data:
            conn.execute(insert(order_book), ord_data)
            logger.debug(f"Inserted {len(ord_data)} order book entries.")

        if candidate_data:
            conn.execute(insert(fact_election_candidates), candidate_data)
            logger.debug(f"Inserted {len(candidate_data)} election candidates.")

    logger.debug(f"Database update complete for snapshot ID: {snapshot_id}")
    return snapshot_id
