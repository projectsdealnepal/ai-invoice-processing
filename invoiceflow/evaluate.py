"""Accuracy report: compare extraction results with the answer key, field by field."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .reference import norm, norm_id

HEADER_FIELDS = ["document_type", "vendor_name", "invoice_number", "invoice_date", "due_date", "po_number", "currency",
                 "subtotal", "tax_amount", "total"]


def _same(field_name: str, got, want) -> bool:
    if want is None or want == 0 and field_name in ("tax_amount", "shipping_amount"):
        return got in (None, 0, 0.0)
    if isinstance(want, (int, float)):
        return got is not None and abs(float(got) - float(want)) <= 0.01
    if field_name == "vendor_name":
        return norm(got) == norm(want)
    if field_name in ("invoice_number", "po_number"):
        return norm_id(got) == norm_id(want)
    return got == want


@dataclass
class Report:
    documents: int = 0
    fields_checked: int = 0
    fields_correct: int = 0
    lines_expected: int = 0
    lines_correct: int = 0
    by_field: dict = field(default_factory=dict)
    misses: list = field(default_factory=list)

    @property
    def field_accuracy(self) -> float:
        return self.fields_correct / self.fields_checked if self.fields_checked else 0.0

    @property
    def line_accuracy(self) -> float:
        return self.lines_correct / self.lines_expected if self.lines_expected else 0.0


def evaluate(results: dict[str, dict], answers_dir: Path) -> Report:
    """results: {document file stem: extracted dict}."""
    rep = Report()
    for f in sorted(answers_dir.glob("*.json")):
        want = json.loads(f.read_text())
        got = results.get(f.stem)
        if got is None:
            continue
        rep.documents += 1
        for name in HEADER_FIELDS:
            ok = _same(name, got.get(name), want.get(name))
            stats = rep.by_field.setdefault(name, [0, 0])
            stats[0] += ok
            stats[1] += 1
            rep.fields_checked += 1
            rep.fields_correct += ok
            if not ok:
                rep.misses.append((f.stem, name, got.get(name), want.get(name)))
        rep.lines_expected += len(want["line_items"])
        got_lines = got.get("line_items", [])
        for i, wl in enumerate(want["line_items"]):
            gl = got_lines[i] if i < len(got_lines) else None
            if gl and all(_same(k, gl.get(k), wl[k]) for k in ("quantity", "unit_price", "amount")):
                rep.lines_correct += 1
    return rep
