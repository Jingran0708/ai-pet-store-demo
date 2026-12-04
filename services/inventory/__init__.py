"""
services/inventory — per-store inventory behind one interface.

Each store can run a different system (POS, e-commerce platform, spreadsheet).
Every system gets an adapter implementing InventoryAdapter; the rest of the app
(AI tools, quotes, orders) only talks to services.inventory_service.

To connect a real system later (Square, Shopify, Lightspeed...):
  1. write services/inventory/<system>_adapter.py implementing InventoryAdapter
  2. register it in ADAPTER_TYPES below
  3. point the store at it in data/json/inventory_config.json
"""
from services.inventory.base import InventoryAdapter, InsufficientStock
from services.inventory.json_adapter import JsonAdapter
from services.inventory.csv_adapter import CsvAdapter

ADAPTER_TYPES = {
    "json": JsonAdapter,
    "csv":  CsvAdapter,
}

__all__ = ["InventoryAdapter", "InsufficientStock", "ADAPTER_TYPES"]
