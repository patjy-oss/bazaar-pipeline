from pydantic import BaseModel, ConfigDict, Field, field_validator, ValidationError
from typing import Literal, Any

class Product(BaseModel):
    id: str
    price: float

class BazaarSuccess(BaseModel):
    success: Literal[True]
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
            except ValidationError as e:
                print(f"Skipping invalid product {key}: {e.errors()[0]['msg']}")
        return valid_products

data = {
    "success": True,
    "products": {
        "apple": {"id": "apple", "price": 1.2},
        "banana": {"id": "banana", "price": "invalid"},
        "cherry": {"id": "cherry", "price": 2.5}
    }
}

b = BazaarSuccess.model_validate(data)
print("Valid products:", b.products.keys())
