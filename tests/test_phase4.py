import sys
import os
sys.path.append(os.path.join(os.path.dirname(__file__), "..", "pipeline"))


from datetime import datetime, timezone
from sqlalchemy import select
from unittest.mock import patch
from dotenv import load_dotenv

from sql import (
    get_engine, init_db, insert_snapshot_data,
    dim_mayor_table, fact_election_candidates_table,
    dim_bingo_table, fact_bingo_goal_progress_table, dim_bingo_goals_table,
    dim_fire_sales_table, snapshots_table
)
from datamodels import (
    MayorSuccess, Mayor, Current, Candidates,
    BingoSuccess, BingoGoal,
    FireSaleSuccess, FireSaleDetails,
    PlayerCountSuccess,
    BazaarSuccess, Product, QuickStatus, OrderSummary
)
from fetch import FetchResponse
from transform import PackagedData

load_dotenv()

def create_mock_response(
    mayor_name="Diana",
    bingo_active=True,
    fire_sale_active=True,
    player_count_fail=False
):
    mayor_data = MayorSuccess(
        success=True,
        mayor=Mayor(key="diana", name=mayor_name, perks=["Perk1"]),
        current=Current(year=100, candidates=[
            Candidates(key="paul", name="Paul", perks=["Perk2"], votes=1000)
        ])
    )
    
    bingo_data = None
    if bingo_active:
        bingo_data = BingoSuccess(
            success=True,
            id=1,
            start=1000,
            end=2000,
            modifier="test",
            goals=[
                BingoGoal(id="goal1", required_amount=100, progress=10, tiers=[10, 20])
            ]
        )
        
    fire_sale_data = None
    if fire_sale_active:
        fire_sale_data = FireSaleSuccess(
            success=True,
            sales=[
                FireSaleDetails(item_id="DYE", start=100, end=200, amount=10, price=100)
            ]
        )
    else:
        fire_sale_data = FireSaleSuccess(success=True, sales=[])
        
    player_count_data = None if player_count_fail else PlayerCountSuccess(success=True, player_count=50000)
    
    bazaar_data = BazaarSuccess(success=True, last_updated=1000, products={})
    
    return FetchResponse(
        timestamp=datetime.now(timezone.utc),
        fetch_latency_ms=100,
        bazaar=bazaar_data,
        mayor=mayor_data,
        player_count=player_count_data,
        firesales=fire_sale_data,
        bingo=bingo_data
    )

def test_phase4():
    engine = get_engine()
    from sqlalchemy import text
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    init_db(engine)

    # 1. Snapshot 1
    resp1 = create_mock_response(mayor_name="Diana", bingo_active=True, fire_sale_active=True)
    with patch("transform.HypixelRetrieve.fetch_all", return_value=resp1):
        packaged1 = PackagedData()
        insert_snapshot_data(engine, packaged1)
        
    # 2. Snapshot 2: Mayor changes to Paul, fire sale ends, player count fails
    resp2 = create_mock_response(mayor_name="Paul", bingo_active=False, fire_sale_active=False, player_count_fail=True)
    with patch("transform.HypixelRetrieve.fetch_all", return_value=resp2):
        packaged2 = PackagedData()
        insert_snapshot_data(engine, packaged2)

    # Validations
    with engine.connect() as conn:
        mayors = conn.execute(select(dim_mayor_table)).fetchall()
        assert len(mayors) == 2, f"Expected 2 mayor rows, got {len(mayors)}"
        assert len([m for m in mayors if m.valid_to is None]) == 1, "Expected exactly 1 mayor with valid_to IS NULL"
        assert len([m for m in mayors if m.valid_to is not None]) == 1, "Expected exactly 1 mayor with valid_to IS NOT NULL"
        
        candidates = conn.execute(select(fact_election_candidates_table)).fetchall()
        assert len(candidates) == 2, "Expected 2 candidate rows"
        
        bingo_progress = conn.execute(select(fact_bingo_goal_progress_table)).fetchall()
        assert len(bingo_progress) == 1, "Expected 1 bingo progress row"
        
        snapshots = conn.execute(select(snapshots_table).order_by(snapshots_table.c.snapshot_id)).fetchall()
        assert snapshots[0].bingo_dim_id is not None, "Expected bingo_dim_id to be populated in snapshot 1"
        assert snapshots[1].bingo_dim_id is None, "Expected bingo_dim_id to be NULL in snapshot 2"
        
        fire_sales = conn.execute(select(dim_fire_sales_table)).fetchall()
        assert len(fire_sales) == 1, "Expected 1 fire sale row"
        assert fire_sales[0].is_active is False, "Expected fire sale to be inactive in snapshot 2"
        assert fire_sales[0].last_seen_fire_snapshot_id == snapshots[0].snapshot_id, "Expected last_seen to be snapshot 1"
        
        assert snapshots[0].server_population == 50000, "Expected server_population to be 50000"
        assert snapshots[1].server_population is None, "Expected server_population to be NULL when API fails"
        
    print("All Phase 4 tests passed successfully!")

if __name__ == "__main__":
    test_phase4()
