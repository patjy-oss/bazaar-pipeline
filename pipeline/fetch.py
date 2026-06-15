import os
from dotenv import load_dotenv
import httpx  # type: ignore
from typing import Any
from pydantic import BaseModel, TypeAdapter  # type: ignore
from loguru import logger  # type: ignore
from datamodels import (  # type: ignore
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
        try:
            time_start = time.perf_counter()
            response = self.client.get(url)
            time_end = time.perf_counter()

            response.raise_for_status()
            parsed_model = adapter.validate_json(response.content)

            latency = int((time_end - time_start) * 1000)
            logger.info(f"Fetched {resource_type} successfully in {latency}ms")

            return (
                resource_type,
                parsed_model if parsed_model.success else None,
                latency,
            )
        except httpx.HTTPError as err:
            logger.error(f"{resource_type.capitalize()} Network Error: {err}")
            return (resource_type, None, 0)
        except Exception:
            logger.exception(f"Unexpected parsing error for {resource_type}")
            return (resource_type, None, 0)

    def fetch_all(self):
        wall_time = datetime.now(timezone.utc)

        fetched_data = {}
        latencies = 0

        with ThreadPoolExecutor(max_workers=5) as executor:
            futures = [
                executor.submit(self.fetch, resource_type)
                for resource_type in self.RESOURCE_MAP.keys()
            ]
            for future in futures:
                resource_type, model, latency = future.result()
                fetched_data[resource_type] = model
                latencies += latency

        return FetchResponse(
            timestamp=wall_time,
            fetch_latency_ms=int(latencies / len(self.RESOURCE_MAP)),
            **fetched_data,
        )

    def __enter__(self) -> "HypixelRetrieve":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self.client.close()
