"""
Shared helpers for demo adapters that keep their state in local files.
Seed files live in data/inventory/ (committed); the live copy lives in
data/inventory_runtime/ (git-ignored) so orders don't modify the seeds.
Note: on Render's free tier the runtime copy resets whenever the service restarts.
"""
import shutil
import threading
from pathlib import Path

ROOT        = Path(__file__).resolve().parents[2]
RUNTIME_DIR = ROOT / "data" / "inventory_runtime"
LOCK        = threading.RLock()   # one lock for all demo files keeps adjust() atomic


def runtime_path(seed_rel_path: str) -> Path:
    seed = ROOT / seed_rel_path
    live = RUNTIME_DIR / seed.name
    if not live.exists():
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(seed, live)
    return live


def reset_file(seed_rel_path: str) -> None:
    seed = ROOT / seed_rel_path
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(seed, RUNTIME_DIR / seed.name)
