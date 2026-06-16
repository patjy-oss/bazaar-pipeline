# bazaar-pipeline

A scheduled data pipeline that collects and stores live Hypixel SkyBlock game data from the Hypixel API into a local PostgreSQL database, running at one-minute intervals.

## What it does

Every 60 seconds the pipeline fetches five endpoints concurrently and writes a fully atomic snapshot to the database:

| Endpoint | What is stored |
|---|---|
| `/skyblock/bazaar` | Per-product price, volume, order count, and top-7 order book entries |
| `/resources/skyblock/election` | Active mayor and minister (SCD2), current election candidates and vote counts |
| `/counts` | Live SkyBlock server population |
| `/skyblock/firesales` | Active fire sales (written once per sale, not per snapshot) |
| `/resources/skyblock/bingo` | Bingo event metadata and per-snapshot community goal progress |

## Schema overview

```
dim_mayor                  — SCD2 dimension; one row per mayor term
dim_bingo                  — one row per bingo event
dim_bingo_goals            — one row per goal per bingo event (static attributes)
dim_fire_sales             — one row per fire sale (keyed by item_id + start epoch)

snapshots                  — one row per pipeline run; links to dim_mayor and dim_bingo
bazaar_aggregates          — quick-status metrics per product per snapshot
order_book                 — top-7 buy and sell orders per product per snapshot
fact_election_candidates   — candidate votes per snapshot during election windows
fact_bingo_goal_progress   — community goal progress per snapshot (global goals only)
```

## Stack

- **Python** — `httpx`, `pydantic`, `sqlalchemy` (Core), `apscheduler`, `loguru`
- **PostgreSQL** — local instance managed via `scripts/setup_postgres.sh`

## Project layout

```
pipeline/
  main.py          — scheduler entry point
  fetch.py         — concurrent HTTP fetching with retry and rate limit handling
  transform.py     — converts raw API responses into insertable dicts
  sql.py           — schema definitions and all database write logic
  datamodels.py    — pydantic models for all five API responses

scripts/
  setup_postgres.sh — initialises the local Postgres cluster and writes DATABASE_URL to .env
```

## Setup

1. Run `scripts/setup_postgres.sh` to initialise Postgres and populate `.env` with `DATABASE_URL`.
2. Add `HYPIXEL_API_KEY=<your key>` to `.env`.
3. Install dependencies: `pip install -r requirements.txt`
4. Start the pipeline: `python pipeline/main.py`

Logs are written to `logs/pipeline.log` (rotated at 10 MB, retained for 7 days) and to stderr.
