"""Settings from environment variables (.env is loaded if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path = Path(".env")) -> None:
    if not path.exists():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    db_path: Path
    vendors_csv: Path
    purchase_orders_json: Path
    model: str
    price_tolerance_pct: float
    amount_tolerance: float

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv()
        return cls(
            db_path=Path(os.getenv("INVOICEFLOW_DB", "data/invoiceflow.db")),
            vendors_csv=Path(os.getenv("INVOICEFLOW_VENDORS", "data/vendors.csv")),
            purchase_orders_json=Path(os.getenv("INVOICEFLOW_POS", "data/purchase_orders.json")),
            model=os.getenv("INVOICEFLOW_MODEL", "claude-sonnet-5-5"),
            price_tolerance_pct=float(os.getenv("INVOICEFLOW_PRICE_TOLERANCE_PCT", "2")),
            amount_tolerance=float(os.getenv("INVOICEFLOW_AMOUNT_TOLERANCE", "0.02")),
        )
