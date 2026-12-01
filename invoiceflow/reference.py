"""Reference data the checks compare against: the vendor master and open purchase orders.

In a real deployment these come from the accounting system (QuickBooks vendors, NetSuite POs...).
Here they are a CSV and a JSON file, loaded through the same small interface.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path


def norm(text: str | None) -> str:
    """Lowercase, '&' -> 'and', drop punctuation and legal suffixes, so 'Cedar & Pine Office Goods, LLC' ~ 'cedar and pine office goods'."""
    t = (text or "").lower().replace("&", " and ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"\b(inc|llc|ltd|limited|gmbh|corp|corporation|co|company)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def norm_id(text: str | None) -> str:
    """Invoice / tax / PO numbers compared without spaces, dashes or case: 'INV-2474' == 'inv 2474'."""
    return re.sub(r"[^A-Za-z0-9]", "", text or "").upper()


@dataclass
class Vendor:
    vendor_id: str
    name: str
    aliases: list[str]
    country: str
    currency: str
    tax_id: str
    qbo_vendor_ref: str = ""


@dataclass
class PurchaseOrder:
    po_number: str
    vendor_id: str
    currency: str
    lines: list[dict] = field(default_factory=list)


@dataclass
class VendorMatch:
    vendor: Vendor | None
    score: float
    method: str  # "tax_id" | "name" | "none"


class Reference:
    def __init__(self, vendors: list[Vendor], pos: list[PurchaseOrder]) -> None:
        self.vendors = vendors
        self.pos = {norm_id(p.po_number): p for p in pos}

    @classmethod
    def load(cls, vendors_csv: Path, pos_json: Path) -> "Reference":
        with vendors_csv.open(newline="", encoding="utf-8") as fh:
            vendors = [Vendor(r["vendor_id"], r["name"], [a for a in r["aliases"].split("|") if a], r["country"],
                              r["currency"], r["tax_id"], r.get("qbo_vendor_ref", "")) for r in csv.DictReader(fh)]
        pos = [PurchaseOrder(**p) for p in json.loads(pos_json.read_text())] if pos_json.exists() else []
        return cls(vendors, pos)

    def vendor_by_id(self, vendor_id: str) -> Vendor | None:
        return next((v for v in self.vendors if v.vendor_id == vendor_id), None)

    def match_vendor(self, name: str, tax_id: str | None = None, threshold: float = 0.86) -> VendorMatch:
        """Tax ID is the strongest signal; otherwise fuzzy-match the name against names and aliases."""
        if tax_id:
            for v in self.vendors:
                if v.tax_id and norm_id(v.tax_id) == norm_id(tax_id):
                    return VendorMatch(v, 1.0, "tax_id")
        target = norm(name)
        best: tuple[float, Vendor | None] = (0.0, None)
        for v in self.vendors:
            for candidate in [v.name, *v.aliases]:
                score = SequenceMatcher(None, target, norm(candidate)).ratio()
                if score > best[0]:
                    best = (score, v)
        if best[1] is not None and best[0] >= threshold:
            return VendorMatch(best[1], round(best[0], 3), "name")
        return VendorMatch(None, round(best[0], 3), "none")

    def po(self, po_number: str | None) -> PurchaseOrder | None:
        return self.pos.get(norm_id(po_number)) if po_number else None
