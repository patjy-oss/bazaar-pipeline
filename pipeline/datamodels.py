from __future__ import annotations
from pydantic import (  # type: ignore
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
    ValidationError,
)  # type: ignore
from pydantic.alias_generators import to_camel  # type: ignore
from typing import Any, Literal, Union, Annotated
from decimal import Decimal


ORDER_BOOK_DEPTH = 7


class APIError(BaseModel):
    success: Literal[False]
    cause: str


def extract_perk(perks: Any) -> Any:
    if isinstance(perks, str):
        return perks

    if isinstance(perks, list):
        safe_names = []
        for perk in perks:
            if isinstance(perk, str):
                safe_names.append(perk)
            elif isinstance(perk, dict):
                name = perk.get("name")
                if isinstance(name, str):
                    safe_names.append(name)
        return safe_names

    if isinstance(perks, dict):
        name = perks.get("name")
        if isinstance(name, str):
            return name
        return ""

    return ""


class OrderSummary(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    amount: int
    price_per_unit: Decimal
    orders: int


class QuickStatus(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    sell_price: Decimal
    buy_price: Decimal
    sell_volume: int
    buy_volume: int
    sell_moving_week: int
    buy_moving_week: int  # !! moving means measures the actual transacted volume sum over past 7 days
    sell_orders: int
    buy_orders: int


class Product(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    product_id: str
    sell_summary: list[OrderSummary]
    buy_summary: list[OrderSummary]
    quick_status: QuickStatus

    @field_validator("sell_summary", "buy_summary", mode="before")
    @classmethod
    def filter_invalid_summaries(cls, v: Any) -> Any:
        if not isinstance(v, list):
            return v

        valid_summaries = []
        for item in v[:ORDER_BOOK_DEPTH]:
            try:
                valid_summaries.append(OrderSummary.model_validate(item))
            except ValidationError:
                pass
        return valid_summaries


class BazaarSuccess(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="ignore"
    )

    success: Literal[True]
    last_updated: int
    products: dict[str, Product]

    @field_validator("products", mode="before")
    @classmethod
    def filter_invalid_products(cls, v: Any) -> Any:
        if not isinstance(v, dict):
            return v

        valid_products = {}
        for key, product_data in v.items():
            try:
                valid_products[key] = Product.model_validate(product_data)
            except ValidationError:
                pass
        return valid_products


BazaarResponse = Annotated[
    Union[BazaarSuccess, APIError], Field(discriminator="success")
]


class Minister(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    key: str
    name: str
    perk: str = ""

    @field_validator("perk", mode="before")
    @classmethod
    def extract_perk_name(cls, perk: Any) -> str:
        res = extract_perk(perk)
        if isinstance(res, str):
            return res
        return ""


class Mayor(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    key: str
    name: str
    perks: list[str] = Field(default_factory=list)
    minister: Minister | None = None

    @field_validator("perks", mode="before")
    @classmethod
    def extract_perk_names(cls, perks: Any) -> list[str]:
        res = extract_perk(perks)
        if isinstance(res, list):
            return res
        if isinstance(res, str) and res:
            return [res]
        return []


class Candidates(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    key: str
    name: str
    perks: list[str] = Field(default_factory=list)
    votes: int

    @field_validator("perks", mode="before")
    @classmethod
    def extract_perk_names(cls, perks: Any) -> list[str]:
        res = extract_perk(perks)
        if isinstance(res, list):
            return res
        if isinstance(res, str) and res:
            return [res]
        return []


class Current(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    year: int
    candidates: list[Candidates]


class MayorSuccess(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="ignore"
    )

    success: Literal[True]
    mayor: Mayor
    current: Current | None = None


MayorResponse = Annotated[Union[MayorSuccess, APIError], Field(discriminator="success")]


class PlayerCountSuccess(
    BaseModel,
):
    success: Literal[True]
    player_count: int | None = None

    @model_validator(mode="before")
    @classmethod
    def player_count_skyblock(cls, data: Any) -> Any:
        if isinstance(data, dict):
            games = data.get("games")
            if isinstance(games, dict):
                game_dict = games.get("SKYBLOCK")
                if isinstance(game_dict, dict):
                    player_count = game_dict.get("players")
                    if isinstance(player_count, int) and player_count >= 0:
                        data["player_count"] = player_count
        return data


PlayerCountResponse = Annotated[
    Union[PlayerCountSuccess, APIError], Field(discriminator="success")
]


class FireSaleDetails(BaseModel):
    item_id: str
    start: int
    end: int
    amount: int
    price: int


class FireSaleSuccess(BaseModel):
    success: Literal[True]
    sales: list[FireSaleDetails] = Field(default_factory=list)

    @field_validator("sales", mode="before")
    @classmethod
    def filter_null_sales(cls, v: Any) -> Any:
        if isinstance(v, list):
            return [item for item in v if item is not None]
        return v


FireSaleResponse = Annotated[
    Union[FireSaleSuccess, APIError], Field(discriminator="success")
]


class BingoGoal(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    id: str
    required_amount: int | None = None
    progress: int | None = None
    tiers: list[int] | None = None


class BingoSuccess(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="ignore"
    )

    success: Literal[True]
    id: int
    start: int
    end: int
    modifier: str
    goals: list[BingoGoal] = Field(default_factory=list)


BingoResponse = Annotated[Union[BingoSuccess, APIError], Field(discriminator="success")]
