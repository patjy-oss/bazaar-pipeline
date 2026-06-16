import os
from datetime import datetime
from loguru import logger
from sqlalchemy import (
    Boolean,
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

dim_mayor_table = Table(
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

dim_bingo_table = Table(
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

snapshots_table = Table(
    "snapshots",
    metadata,
    Column("snapshot_id", Integer, primary_key=True, autoincrement=True),
    Column("timestamp", DateTime(timezone=True), unique=True, nullable=False),
    Column("bazaar_last_updated", BigInteger, nullable=True),
    Column("fetch_latency_ms", Integer, nullable=False),
    Column("server_population", Integer, nullable=True),
    Column(
        "mayor_dim_id", Integer, ForeignKey("dim_mayor.mayor_dim_id"), nullable=True
    ),
    Column(
        "bingo_dim_id", Integer, ForeignKey("dim_bingo.bingo_dim_id"), nullable=True
    ),
    Index("idx_snapshots_timestamp", "timestamp"),
)

bazaar_aggregates_table = Table(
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

order_book_table = Table(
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

fact_election_candidates_table = Table(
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
dim_bingo_goals_table = Table(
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

fact_bingo_goal_progress_table = Table(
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

dim_fire_sales_table = Table(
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
    Column(
        "last_seen_fire_snapshot_id",
        Integer,
        ForeignKey("snapshots.snapshot_id"),
        nullable=True,
    ),
    Column("is_active", Boolean, nullable=False, default=True),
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
        select_statement = select(func.max(snapshots_table.c.timestamp))
        last_timestamp = conn.execute(select_statement).scalar()

        return last_timestamp


def insert_snapshot_data(engine: Engine, packaged_data: PackagedData) -> int:
    wall_time = packaged_data.response.timestamp
    logger.info(f"Starting database update for snapshot timestamp: {wall_time}")

    raw_mayor = packaged_data.get_mayor_dimensional()
    raw_bingo = packaged_data.get_bingo_dimensional()
    raw_snapshots = packaged_data.get_snapshots()
    raw_bazaar = packaged_data.get_bazaar_aggregates()
    raw_order_book = packaged_data.get_order_book()
    raw_fire_sales = packaged_data.get_fire_sales()
    raw_bingo_goals_dim = packaged_data.get_bingo_goals_dim()
    raw_bingo_goals_fact = packaged_data.get_bingo_goals_fact()
    raw_candidates = packaged_data.get_mayor_fact()

    with engine.begin() as conn:
        mayor_dim_id = None
        if raw_mayor:
            new_mayor_name = raw_mayor.get("mayor_name", "")

            select_statement = select(
                dim_mayor_table.c.mayor_name, dim_mayor_table.c.mayor_dim_id
            ).where(dim_mayor_table.c.valid_to.is_(None))
            result_row = conn.execute(select_statement).one_or_none()

            if result_row is None:
                logger.info(
                    f"No active mayor found. Inserting initial mayor: {new_mayor_name}"
                )
                insert_statement = (
                    insert(dim_mayor_table)
                    .values(**raw_mayor)
                    .returning(dim_mayor_table.c.mayor_dim_id)
                )
                mayor_dim_id = conn.execute(insert_statement).scalar()
            # Using mayor_name instead of mayor_key for SCD detection.
            # This is intentional: mayor_key may be identical across different election terms
            # for the same candidate, but a true transition is marked by a change in the active mayor's name.
            elif new_mayor_name != result_row.mayor_name:
                logger.info(
                    f"Mayor transition detected: {result_row.mayor_name} -> {new_mayor_name}. "
                    "Updating valid_to and inserting new mayor row."
                )
                conn.execute(
                    update(dim_mayor_table)
                    .where(dim_mayor_table.c.mayor_dim_id == result_row.mayor_dim_id)
                    .values(valid_to=wall_time)
                )
                insert_statement = (
                    insert(dim_mayor_table)
                    .values(**raw_mayor)
                    .returning(dim_mayor_table.c.mayor_dim_id)
                )
                mayor_dim_id = conn.execute(insert_statement).scalar()
            else:
                mayor_dim_id = result_row.mayor_dim_id
                logger.debug(
                    f"Active mayor unchanged: {new_mayor_name} (dim_id: {mayor_dim_id})"
                )
        else:
            search_row = conn.execute(
                select(dim_mayor_table.c.mayor_dim_id).where(
                    dim_mayor_table.c.valid_to.is_(None)
                )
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
        if raw_bingo:
            insert_statement = insert(dim_bingo_table).values(**raw_bingo)

            upsert_statement = insert_statement.on_conflict_do_nothing(
                constraint="uq_dim_bingo_info"
            ).returning(dim_bingo_table.c.bingo_dim_id)

            bingo_dim_id = conn.execute(upsert_statement).scalar()
            if bingo_dim_id is None:
                select_statement = select(dim_bingo_table.c.bingo_dim_id).where(
                    dim_bingo_table.c.bingo_id == raw_bingo["bingo_id"]
                )
                bingo_dim_id = conn.execute(select_statement).scalar()
                logger.debug(
                    f"Bingo event {raw_bingo['bingo_id']} already exists (dim_id: {bingo_dim_id})"
                )
            else:
                logger.info(
                    f"Inserted new bingo event {raw_bingo['bingo_id']} (dim_id: {bingo_dim_id})"
                )
        else:
            logger.debug("No active bingo event detected.")

        snapshot_insert_statement = (
            insert(snapshots_table)
            .values(
                **raw_snapshots,
                mayor_dim_id=mayor_dim_id,
                bingo_dim_id=bingo_dim_id,
            )
            .returning(snapshots_table.c.snapshot_id)
        )
        snapshot_id = conn.execute(snapshot_insert_statement).scalar()

        if snapshot_id is None:
            raise RuntimeError("Failed to insert snapshot: no snapshot_id was returned")

        logger.debug(f"Inserted snapshot record (snapshot_id: {snapshot_id})")

        bazaar_records = [{"snapshot_id": snapshot_id, **b} for b in raw_bazaar]
        order_book_records = [{"snapshot_id": snapshot_id, **o} for o in raw_order_book]
        candidate_records = [{"snapshot_id": snapshot_id, **c} for c in raw_candidates]
        bingo_goal_dim_records = [
            {"bingo_dim_id": bingo_dim_id, **bingo_goal}
            for bingo_goal in raw_bingo_goals_dim
        ]

        if raw_fire_sales:
            active_keys = [(sale["item_id"], sale["start"]) for sale in raw_fire_sales]

            fire_sale_records = [
                {
                    **sales,
                    "first_seen_snapshot_id": snapshot_id,
                    "last_seen_fire_snapshot_id": snapshot_id,
                    "is_active": True,
                }
                for sales in raw_fire_sales
            ]
            insert_statement = insert(dim_fire_sales_table)

            upsert_statement = insert_statement.on_conflict_do_nothing(
                constraint="uq_fire_sale_item_start"
            ).returning(dim_fire_sales_table.c.item_id)

            conn.execute(upsert_statement, fire_sale_records)
            logger.debug(
                f"Fire sale insert pass complete ({len(fire_sale_records)} in response)"
            )

            for sale in fire_sale_records:
                conn.execute(
                    update(dim_fire_sales_table)
                    .where(
                        (dim_fire_sales_table.c.item_id == sale["item_id"])
                        & (dim_fire_sales_table.c.start == sale["start"])
                    )
                    .values(last_seen_fire_snapshot_id=snapshot_id, is_active=True)
                )
            logger.debug("fire sale last_seen update sweep complete.")

            active = select(
                dim_fire_sales_table.c.item_id, dim_fire_sales_table.c.start
            ).where(dim_fire_sales_table.c.is_active)
            active_rows = conn.execute(active).all()

            for row in active_rows:
                if (row.item_id, row.start) not in active_keys:
                    conn.execute(
                        update(dim_fire_sales_table)
                        .where(
                            (dim_fire_sales_table.c.item_id == row.item_id)
                            & (dim_fire_sales_table.c.start == row.start)
                        )
                        .values(is_active=False)
                    )
                    logger.info(
                        f"Fire sale deactivated (sold out or expired): "
                        f"item_id={row.item_id}, start={row.start}"
                    )
        else:
            result = conn.execute(
                update(dim_fire_sales_table)
                .where(dim_fire_sales_table.c.is_active)
                .values(is_active=False)
                .returning(dim_fire_sales_table.c.item_id)
            )
            deactivated = result.all()
            if deactivated:
                logger.info(
                    f"No fire sales in API response. Deactivated: {[r.item_id for r in deactivated]}"
                )
            else:
                logger.debug("No active fire sales.")

        if raw_bingo_goals_dim:
            insert_statement = insert(dim_bingo_goals_table)

            upsert_statement = insert_statement.on_conflict_do_nothing(
                constraint="uq_bingo_goal"
            ).returning(dim_bingo_goals_table.c.bingo_goal_dim_id)

            result = conn.execute(upsert_statement, bingo_goal_dim_records).all()
            inserted_ids = set(result)

            logger.info(f"Inserted bingo goals for ids: {inserted_ids}")
            ## avoid finding conflict, overhead
        else:
            logger.debug("No data on goals")

        if raw_bingo_goals_fact:
            bingo_goal_progress_records = []
            for global_goal in raw_bingo_goals_fact:
                select_statement = select(
                    dim_bingo_goals_table.c.bingo_goal_dim_id
                ).where(
                    (global_goal["goal_id"] == dim_bingo_goals_table.c.goal_id)
                    & (dim_bingo_goals_table.c.bingo_dim_id == bingo_dim_id)
                )
                bing_dim_id_local = conn.execute(select_statement).scalar()

                if bing_dim_id_local is None:
                    logger.warning(
                        f"Could not resolve bingo_goal_dim_id for goal_id={global_goal['goal_id']}, skipping"
                    )
                    continue

                bingo_goal_progress_records.append(
                    {
                        "snapshot_id": snapshot_id,
                        "bingo_goal_dim_id": bing_dim_id_local,
                        "progress": global_goal["progress"],
                    }
                )

            conn.execute(
                insert(fact_bingo_goal_progress_table), bingo_goal_progress_records
            )
            logger.debug(
                f"Inserted {len(bingo_goal_progress_records)} bingo progress entries"
            )
        else:
            logger.debug("No data on goal progress")

        if bazaar_records:
            conn.execute(insert(bazaar_aggregates_table), bazaar_records)
            logger.debug(f"Inserted {len(bazaar_records)} bazaar aggregate entries.")

        if order_book_records:
            conn.execute(insert(order_book_table), order_book_records)
            logger.debug(f"Inserted {len(order_book_records)} order book entries.")

        if candidate_records:
            conn.execute(insert(fact_election_candidates_table), candidate_records)
            logger.debug(f"Inserted {len(candidate_records)} election candidates.")

    logger.debug(f"Database update complete for snapshot ID: {snapshot_id}")
    return snapshot_id
