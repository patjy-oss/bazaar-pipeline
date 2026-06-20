from loguru import logger
from pydantic_core.core_schema import plain_serializer_function_ser_schema
from fetch import HypixelRetrieve
from datamodels import ORDER_BOOK_DEPTH
from itertools import repeat, chain


class PackagedData:
    def __init__(self) -> None:
        with HypixelRetrieve() as client:
            self.response = client.fetch_all()

    def get_snapshots(self) -> dict:
        server_population = (
            self.response.player_count.player_count
            if (
                self.response.player_count
                and self.response.player_count.player_count is not None
            )
            else None
        )
        if server_population is None:
            logger.warning(
                "server_population is NULL for this snapshot "
                "(player count API failed or returned no value); "
                "check Hypixel server status or HYPIXEL_API_KEY. "
                "Snapshot will still be written with server_population=NULL."
            )
        return dict(
            timestamp=self.response.timestamp,
            bazaar_last_updated=(
                self.response.bazaar.last_updated if self.response.bazaar else None
            ),
            fetch_latency_ms=self.response.fetch_latency_ms,
            server_population=server_population,
        )

    def get_bazaar_aggregates(self) -> list[dict]:
        baz = self.response.bazaar
        if baz is None:
            return []

        return [
            {
                "product_id": product.product_id,
                "buy_price": product.quick_status.buy_price,
                "sell_price": product.quick_status.sell_price,
                "buy_volume": product.quick_status.buy_volume,
                "sell_volume": product.quick_status.sell_volume,
                "buy_moving_week": product.quick_status.buy_moving_week,
                "sell_moving_week": product.quick_status.sell_moving_week,
                "buy_orders": product.quick_status.buy_orders,
                "sell_orders": product.quick_status.sell_orders,
            }
            for product in baz.products.values()
        ]

    def get_order_book(self) -> list[dict]:
        baz = self.response.bazaar
        if baz is None:
            return []

        order_book = []
        p = baz.products
        for product in p.values():
            if product is None:
                continue

            packaged_sell_summary = zip(
                repeat("SELL"), product.sell_summary[:ORDER_BOOK_DEPTH]
            )
            packaged_buy_summary = zip(
                repeat("BUY"), product.buy_summary[:ORDER_BOOK_DEPTH]
            )

            bs_summary = chain(packaged_sell_summary, packaged_buy_summary)

            order_book.extend(
                [
                    {
                        "product_id": product.product_id,
                        "order_type": order[0],
                        "price_per_unit": order[1].price_per_unit,
                        "amount": order[1].amount,
                        "orders": order[1].orders,
                    }
                    for order in bs_summary
                ]
            )

        return order_book

    def get_mayor_dimensional(self) -> dict:
        mayor_response = self.response.mayor
        if mayor_response is None:
            return {}

        mayor = mayor_response.mayor
        return {
            "mayor_key": mayor.key,
            "mayor_name": mayor.name,
            "perks": mayor.perks,
            "minister_key": mayor.minister.key if mayor.minister else None,
            "minister_name": mayor.minister.name if mayor.minister else None,
            "minister_perk": mayor.minister.perk if mayor.minister else None,
            "valid_from": self.response.timestamp,
            "valid_to": None,
        }

    def get_mayor_fact(self) -> list[dict]:
        mayor_response = self.response.mayor
        if mayor_response is None or mayor_response.current is None:
            return []

        current = mayor_response.current
        return [
            {
                "year": current.year,
                "candidate_key": candidate.key,
                "candidate_name": candidate.name,
                "perks": candidate.perks,
                "votes": candidate.votes,
            }
            for candidate in current.candidates
        ]

    def get_fire_sales(self) -> list[dict]:
        fire_sale_response = self.response.firesales
        if fire_sale_response is None or fire_sale_response.sales is None:
            return []

        sale_items = fire_sale_response.sales
        return [
            {
                "item_id": item.item_id,
                "amount": item.amount,
                "price": item.price,
                "start": item.start,
                "end": item.end,
            }
            for item in sale_items
        ]

    def get_bingo_dimensional(self) -> dict:
        bingo_response = self.response.bingo
        if bingo_response is None:
            return {}

        return {
            "bingo_id": bingo_response.id,
            "start": bingo_response.start,
            "end": bingo_response.end,
            "modifier": bingo_response.modifier,
        }

    def get_bingo_goals_dim(self) -> list[dict]:
        bingo_response = self.response.bingo
        if bingo_response is None or not bingo_response.goals:
            return []

        return [
            {
                "goal_id": goal.id,
                "goal_type": "GLOBAL" if goal.tiers is not None else "PERSONAL",
                "required_amount": (
                    goal.required_amount if goal.required_amount is not None else None
                ),
                "tiers": goal.tiers if goal.tiers is not None else None,
            }
            for goal in bingo_response.goals
        ]

    def get_bingo_goals_fact(self) -> list[dict]:
        bingo_response = self.response.bingo
        if bingo_response is None or not bingo_response.goals:
            return []

        global_goals = []
        for goal in bingo_response.goals:
            if goal.progress is not None:
                global_goals.append({"goal_id": goal.id, "progress": goal.progress})
        return global_goals
