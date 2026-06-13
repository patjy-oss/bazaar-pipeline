import httpx
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class OrderSummary(BaseModel):
    amount: int
    price_per_unit: float = Field(alias="pricePerUnit")
    orders: int


class QuickStatus(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    sell_volume: int
    buy_volume: int
    sell_moving_week: int
    buy_moving_week: int  # !! moving means measures the actual transacted volume sum over past 7 days
    sell_orders: int
    buy_orders: int


class Product(BaseModel):
    product_id: str
    sell_summary: list[OrderSummary]
    buy_summary: list[OrderSummary]
    quick_status: QuickStatus


class BazaarResponse(BaseModel):
    success: bool
    last_updated: int = Field(alias="lastUpdated")
    products: dict[str, Product]


def fetch_bazaar() -> BazaarResponse:
    url = "https://api.hypixel.net/v2/skyblock/bazaar"

    with httpx.Client(timeout=10.0) as client:
        response = client.get(url)
        response.raise_for_status()
        return BazaarResponse.model_validate_json(response.content)


def test():
    data = fetch_bazaar()
    print("Success:", data.success)
    print("Last Updated:", data.last_updated)
    print(f"Loaded {len(data.products)} products!")

    if "BOOSTER_COOKIE" in data.products:
        cookie = data.products["BOOSTER_COOKIE"]
        print(f"Cookie Sell Volume: {cookie.quick_status.sell_volume}")


test()
