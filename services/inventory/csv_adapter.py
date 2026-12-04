"""
CsvAdapter — a store on a different POS that exports CSV with ITS OWN item codes:
    item_code,description,on_hand
The store's "sku_map" in inventory_config.json translates its codes to our SKUs.
"""
import csv
from typing import Dict, List
from services.inventory.base import InventoryAdapter, InsufficientStock
from services.inventory.file_store import LOCK, runtime_path, reset_file


class CsvAdapter(InventoryAdapter):
    def __init__(self, store: str, config: dict):
        super().__init__(store, config)
        self.to_ours   = config.get("sku_map", {})
        self.to_theirs = {v: k for k, v in self.to_ours.items()}

    def _read_rows(self) -> List[dict]:
        with open(runtime_path(self.config["path"]), newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _write_rows(self, rows: List[dict]) -> None:
        with open(runtime_path(self.config["path"]), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["item_code", "description", "on_hand"])
            w.writeheader()
            w.writerows(rows)

    def get_levels(self) -> Dict[str, int]:
        with LOCK:
            levels = {}
            for row in self._read_rows():
                sku = self.to_ours.get(row["item_code"])
                if sku:  # items we don't map are ignored
                    levels[sku] = int(row["on_hand"] or 0)
            return levels

    def adjust(self, changes: Dict[str, int]) -> None:
        with LOCK:
            rows = self._read_rows()
            by_code = {r["item_code"]: r for r in rows}
            for sku, delta in changes.items():
                row = by_code.get(self.to_theirs.get(sku, ""))
                have = int(row["on_hand"]) if row else 0
                if have + delta < 0:
                    raise InsufficientStock(self.store, sku, -delta, have)
            for sku, delta in changes.items():
                row = by_code[self.to_theirs[sku]]
                row["on_hand"] = str(int(row["on_hand"]) + delta)
            self._write_rows(rows)

    def reset(self) -> None:
        with LOCK:
            reset_file(self.config["path"])
