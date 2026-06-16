from sqlalchemy import create_engine, select
import os
from pipeline.sql import dim_fire_sales_table, get_engine
try:
    engine = get_engine()
    with engine.begin() as conn:
        res = conn.execute(select(dim_fire_sales_table)).fetchall()
        print("Fire sales:", res)
except Exception as e:
    print("Error:", e)
