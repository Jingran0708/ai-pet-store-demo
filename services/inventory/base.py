"""
services/inventory/base.py
The contract every store inventory system must implement.
All quantities are keyed by OUR catalogue SKU (data/json/products.json);
adapters translate to/from the store system's own item codes.
"""
from abc import ABC, abstractmethod
from typing import Dict


class InsufficientStock(Exception):
    def __init__(self, store: str, sku: str, wanted: int, available: int):
        self.store, self.sku, self.wanted, self.available = store, sku, wanted, available
        super().__init__(f"{store}: only {available} of {sku} left (wanted {wanted})")


class InventoryAdapter(ABC):
    def __init__(self, store: str, config: dict):
        self.store = store
        self.config = config

    @abstractmethod
    def get_levels(self) -> Dict[str, int]:
        """Current on-hand quantity for every SKU this store carries."""

    @abstractmethod
    def adjust(self, changes: Dict[str, int]) -> None:
        """
        Apply quantity changes atomically, e.g. {"CAT005": -2, "CAT006": -1}.
        Must raise InsufficientStock (and change nothing) if any level would go below 0.
        """

    @abstractmethod
    def reset(self) -> None:
        """Restore the demo seed levels."""

    def get_level(self, sku: str) -> int:
        return self.get_levels().get(sku, 0)
