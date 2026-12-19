"""
JsonAdapter — a store whose system exports {"levels": {SKU: qty}} using our SKUs.
"""
import json
from typing import Dict
from services.inventory.base import InventoryAdapter, InsufficientStock
from services.inventory.file_store import LOCK, read_live, reset_file, write_live


class JsonAdapter(InventoryAdapter):
    def _read(self) -> dict:
        return json.loads(read_live(self.config["path"]))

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
            write_live(self.config["path"], json.dumps(data, indent=2))

    def reset(self) -> None:
        with LOCK:
            reset_file(self.config["path"])
