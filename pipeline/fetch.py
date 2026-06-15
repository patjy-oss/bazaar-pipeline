import os
import random
from dotenv import load_dotenv
import httpx
from typing import Any
from pydantic import BaseModel, TypeAdapter
from loguru import logger
from datamodels import (
    BazaarResponse,
    BazaarSuccess,
    MayorResponse,
    MayorSuccess,
    PlayerCountResponse,
    PlayerCountSuccess,
    FireSaleResponse,
    FireSaleSuccess,
    BingoResponse,
    BingoSuccess,
)
from datetime import datetime, timezone
import time
from concurrent.futures import ThreadPoolExecutor

load_dotenv()

MAX_RETRIES = 5


class FetchResponse(BaseModel):
    timestamp: datetime
    fetch_latency_ms: int
    bazaar: BazaarSuccess | None
    mayor: MayorSuccess | None
    player_count: PlayerCountSuccess | None
    firesales: FireSaleSuccess | None
    bingo: BingoSuccess | None


class HypixelRetrieve:
    RESOURCE_MAP: dict[str, tuple[str, TypeAdapter]] = {
        "bazaar": (
            "https://api.hypixel.net/v2/skyblock/bazaar",
            TypeAdapter(BazaarResponse),
        ),
        "mayor": (
            "https://api.hypixel.net/v2/resources/skyblock/election",
            TypeAdapter(MayorResponse),
        ),
        "player_count": (
            "https://api.hypixel.net/v2/counts",
            TypeAdapter(PlayerCountResponse),
        ),
        "firesales": (
            "https://api.hypixel.net/v2/skyblock/firesales",
            TypeAdapter(FireSaleResponse),
        ),
        "bingo": (
            "https://api.hypixel.net/v2/resources/skyblock/bingo",
            TypeAdapter(BingoResponse),
        ),
    }

    def __init__(self) -> None:
        api_key = os.getenv("HYPIXEL_API_KEY")
        if not api_key:
            raise RuntimeError(
                "HYPIXEL_API_KEY is not set — cannot initialise HTTP client"
            )
        self.client = httpx.Client(headers={"API-Key": api_key}, timeout=10.0)

    def fetch(self, resource_type: str) -> tuple[str, Any | None, int]:
        if resource_type not in self.RESOURCE_MAP:
            raise ValueError(f"Unknown resource type: {resource_type}")

        url, adapter = self.RESOURCE_MAP[resource_type]
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                time_start = time.perf_counter()
                response = self.client.get(url)
                time_end = time.perf_counter()

                response.raise_for_status()

                remaining = response.headers.get("RateLimit-Remaining")
                if remaining:
                    try:
                        if int(remaining) <= 5:
                            wait = (
                                float(response.headers.get("RateLimit-Reset"))
                                if response.headers.get("RateLimit-Reset")
                                else 10.0
                            )
                            logger.warning(
                                f"Rate limit low (Remaining {remaining}) for {resource_type}"
                            )
                            time.sleep(wait)
                    except ValueError:
                        pass

                parsed_model = adapter.validate_json(response.content)

                latency = int((time_end - time_start) * 1000)
                logger.info(f"Fetched {resource_type} successfully in {latency}ms")

                return (
                    resource_type,
                    parsed_model if parsed_model.success else None,
                    latency,
                )
            except httpx.HTTPStatusError as err:
                status_code = err.response.status_code
                if status_code < 500 and status_code not in (429, 408):
                    logger.error(
                        f"{resource_type.capitalize()} Client Error {status_code}: {err}"
                    )
                    return (resource_type, None, 0)

                logger.warning(
                    f"Server error {status_code} for {resource_type} (Attempt {attempt}/ {MAX_RETRIES}"
                )

            except httpx.RequestError as err:
                logger.error(f"{resource_type.capitalize()} Network Error: {err}")
                return (resource_type, None, 0)
            except Exception:
                logger.exception(f"Unexpected parsing error for {resource_type}")
                return (resource_type, None, 0)

            if attempt < MAX_RETRIES:
                sleep_time = (2**attempt) + random.uniform(0, 1)
                logger.info(f"Retrying {resource_type} in {sleep_time:.2f} seconds...")
                time.sleep(sleep_time)

        logger.error(
            f"Completely failed to fetch {resource_type} after {MAX_RETRIES} attempts."
        )
        return (resource_type, None, 0)

    def fetch_all(self):
        wall_time = datetime.now(timezone.utc)

        fetched_data = {}
        bazaar_latency = 0

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [
                executor.submit(self.fetch, resource_type)
                for resource_type in self.RESOURCE_MAP.keys()
            ]
            for future in futures:
                resource_type, model, latency = future.result()
                fetched_data[resource_type] = model
                if resource_type == "bazaar":
                    bazaar_latency = latency

        return FetchResponse(
            timestamp=wall_time,
            fetch_latency_ms=bazaar_latency,
            **fetched_data,
        )

    def __enter__(self) -> "HypixelRetrieve":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()
