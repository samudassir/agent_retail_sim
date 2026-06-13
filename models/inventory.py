from typing import Dict, Tuple
from config import PRODUCTS, INITIAL_STOCK, REORDER_THRESHOLD


class Inventory:
    def __init__(self):
        self.stock: Dict[str, int] = {p: INITIAL_STOCK for p in PRODUCTS}

    def get_stock(self, product: str) -> int:
        return self.stock.get(product, 0)

    def get_all_stock(self) -> Dict[str, int]:
        return dict(self.stock)

    def sell(self, product: str, quantity: int) -> Tuple[bool, str]:
        if product not in self.stock:
            return False, f"Unknown product: {product}"
        if self.stock[product] < quantity:
            actual = self.stock[product]
            # Sell whatever is available
            self.stock[product] = 0
            return True, f"Only {actual} units available; sold all {actual}"
        self.stock[product] -= quantity
        return True, f"Sold {quantity} units"

    def restock(self, product: str, quantity: int):
        if product in self.stock:
            self.stock[product] += quantity

    def needs_reorder(self, product: str) -> bool:
        return self.stock.get(product, 0) < REORDER_THRESHOLD
