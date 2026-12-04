"""
JsonAdapter — a store whose system exports {"levels": {SKU: qty}} using our SKUs.
"""
import json
from typing import Dict
from services.inventory.base import InventoryAdapter, InsufficientStock
from services.inventory.file_store import LOCK, runtime_path, reset_file


class JsonAdapter(InventoryAdapter):
    def _read(self) -> dict:
        with open(runtime_path(self.config["path"]), encoding="utf-8") as f:
            return json.load(f)

    def get_levels(self) -> Dict[str, int]:
        with LOCK:
            return {k: int(v) for k, v in self._read()["levels"].items()}

    def adjust(self, changes: Dict[str, int]) -> None:
        with LOCK:
            data = self._read()
            levels = data["levels"]
            for sku, delta in changes.items():
                have = int(levels.get(sku, 0))
                if have + delta < 0:
                    raise InsufficientStock(self.store, sku, -delta, have)
            for sku, delta in changes.items():
                levels[sku] = int(levels.get(sku, 0)) + delta
            with open(runtime_path(self.config["path"]), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)

    def reset(self) -> None:
        with LOCK:
            reset_file(self.config["path"])
