"""Build simulated extraction results from the answer key, for offline tests and demos without an API key.

They mimic what a good model returns, including a few realistic problems on the scanned copies
(a misread digit, fields marked hard to read). Replace them with real Claude results any time:

    invoiceflow run samples/ --record tests/fixtures/recorded
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANSWERS = ROOT / "samples" / "answers"
OUT = ROOT / "tests" / "fixtures" / "recorded"

# Scanned copies: simulated reading problems (file stem -> change)
SCAN_NOISE = {
    "26_V004_INV-6573_scan": {"uncertain_fields": ["due_date"]},
    "27_V005_INV-1680_scan": {"total_digit": True, "uncertain_fields": ["total"]},  # 1,094.80 read as 1,894.80
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for f in sorted(ANSWERS.glob("*.json")):
        a = json.loads(f.read_text())
        rec = {k: a[k] for k in ("document_type", "vendor_name", "vendor_tax_id", "invoice_number", "invoice_date",
                                 "due_date", "po_number", "currency", "line_items", "subtotal", "tax_amount", "total")}
        rec["shipping_amount"] = a["shipping_amount"] or None
        rec["uncertain_fields"] = []
        rec["notes"] = None
        noise = SCAN_NOISE.get(f.stem, {})
        if noise.get("total_digit"):
            rec["total"] = round(rec["total"] + 800, 2)
        rec["uncertain_fields"] = noise.get("uncertain_fields", [])
        (OUT / f.name).write_text(json.dumps(rec, indent=2))
    print(f"{len(list(OUT.glob('*.json')))} recorded results in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
