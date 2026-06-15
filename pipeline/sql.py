import os
from loguru import logger  # type: ignore
from sqlalchemy import (  # type: ignore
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
    create_engine,
    select,
    update,
    insert,
    Engine,
)
from sqlalchemy.dialects.postgresql import ARRAY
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

fact_bingo_goals = Table(
    "fact_bingo_goals",
    metadata,
    Column(
        "snapshot_id", Integer, ForeignKey("snapshots.snapshot_id"), primary_key=True
    ),
    Column(
        "bingo_dim_id", Integer, ForeignKey("dim_bingo.bingo_dim_id"), nullable=False
    ),
    Column("goal_id", String, primary_key=True),
    Column("required_amount", BigInteger, nullable=True),
    Column("progress", BigInteger, nullable=True),
    Column("tiers", ARRAY(BigInteger), nullable=True),
    Index("idx_bingo_goals_snap_goal", "snapshot_id", "goal_id"),
    Index("idx_bingo_goals_dim_id", "bingo_dim_id"),
)

fact_fire_sales = Table(
    "fact_fire_sales",
    metadata,
    Column(
        "snapshot_id", Integer, ForeignKey("snapshots.snapshot_id"), primary_key=True
    ),
    Column("item_id", String, primary_key=True),
    Column("amount", Integer, nullable=False),
    Column("price", Integer, nullable=False),
    Column("start", BigInteger, nullable=False),
    Column("end", BigInteger, nullable=False),
    Index("idx_fire_sales_snap_item", "snapshot_id", "item_id"),
    Index("idx_fire_sales_item_id", "item_id"),
)


def get_engine() -> Engine:
    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        raise ValueError("DATABASE_URL environment variable is not set")
    return create_engine(db_url)


def init_db(engine: None | Engine = None) -> None:
    if engine is None:
        engine = get_engine()
    metadata.create_all(engine)


def update_db(engine: Engine, packaged_data: PackagedData):
    wall_time = packaged_data.response.timestamp

    mayor_dim = packaged_data.get_mayor_dimensional()
    mayor_dim_id = None

    if mayor_dim:
        new_mayor_name = mayor_dim.get("mayor_name", "")

        with engine.begin() as conn:
            select_statement = select(
                dim_mayor.c.mayor_name, dim_mayor.c.mayor_dim_id
            ).where(dim_mayor.c.valid_to.is_(None))
            result_row = conn.execute(select_statement).one_or_none()

            if result_row is None:
                insert_statement = (
                    insert(dim_mayor)
                    .values(**mayor_dim)
                    .returning(dim_mayor.c.mayor_dim_id)
                )
                mayor_dim_id = conn.execute(insert_statement).scalar()
            elif new_mayor_name != result_row.mayor_name:
                conn.execute(
                    update(dim_mayor)
                    .where(dim_mayor.c.valid_to.is_(None))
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
    else:
        with engine.begin() as conn:
            search_row = conn.execute(
                select(dim_mayor.c.mayor_dim_id).where(dim_mayor.c.valid_to.is_(None))
            ).one_or_none()
            mayor_dim_id = search_row.mayor_dim_id if search_row else None

    bingo_dim = packaged_data.get_bingo_dimensional()
    bingo_dim_id = None

    if bingo_dim:
        with engine.begin() as conn:
            insert_statement = insert(dim_bingo).values(**bingo_dim).returning(dim_bingo.c.bingo_dim_id)
            bingo_dim_id = conn.execute(insert_statement).scalar

    fetched_snapshots = packaged_data.get_snapshots()
    snapshot_id = None

    if fetched_snapshots:
        insert_statement = insert(snapshots).values(
            **fetched_snapshots,
            mayor_dim_id = mayor_dim_id,
            bingo_dim_id = bingo_dim_id
        ).returning(snapshots.c.snapshot_id)
        snapshot_id = conn.execute(insert_statement).scalar()
    else:

