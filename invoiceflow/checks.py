"""Business checks run on every extracted document.

Each finding has a severity:
  error   - must be fixed or overridden by a person before posting (wrong totals, billed more than ordered...)
  warning - needs a person to look (unknown supplier, no PO, hard-to-read fields...)
  info    - worth knowing, does not block (partial delivery, credit note)
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Callable

from .reference import Reference, norm, norm_id
from .schema import InvoiceExtraction


@dataclass
class Issue:
    code: str
    severity: str  # error | warning | info
    message: str
    field: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CheckResult:
    status: str  # ready | needs_review | duplicate | rejected
    vendor_id: str | None
    issues: list[Issue]

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]


def _close(a: float | None, b: float | None, tol: float) -> bool:
    return a is not None and b is not None and abs(a - b) <= tol


def _money(x: float) -> str:
    return f"{x:,.2f}"


def run_checks(
    doc: InvoiceExtraction,
    ref: Reference,
    *,
    find_duplicate: Callable[[str, str], int | None],
    amount_tolerance: float = 0.02,
    price_tolerance_pct: float = 2.0,
    today: date | None = None,
) -> CheckResult:
    """find_duplicate(vendor_key, invoice_number) returns the id of an earlier document with the same keys, or None."""
    today = today or date.today()
    issues: list[Issue] = []
    add = lambda *a, **k: issues.append(Issue(*a, **k))  # noqa: E731

    if doc.document_type == "not_an_invoice":
        add("not_an_invoice", "error", "This document is not an invoice or credit note.")
        return CheckResult("rejected", None, issues)

    # --- supplier -------------------------------------------------------------------------------------------
    match = ref.match_vendor(doc.vendor_name, doc.vendor_tax_id)
    vendor = match.vendor
    if vendor is None:
        add("unknown_vendor", "warning", f"'{doc.vendor_name}' is not in the vendor list. Add the supplier or reject the invoice.",
            "vendor_name")
    elif vendor.currency != doc.currency:
        add("currency_mismatch", "warning", f"Invoice is in {doc.currency}; {vendor.name} normally bills in {vendor.currency}.",
            "currency")

    # --- duplicate: same supplier + same invoice number already processed -----------------------------------
    vendor_key = vendor.vendor_id if vendor else norm(doc.vendor_name)
    dup_id = find_duplicate(vendor_key, norm_id(doc.invoice_number))
    if dup_id is not None:
        add("duplicate", "error", f"Invoice {doc.invoice_number} from this supplier was already received (document #{dup_id}).",
            "invoice_number")
        return CheckResult("duplicate", vendor.vendor_id if vendor else None, issues)

    # --- arithmetic ------------------------------------------------------------------------------------------
    for n, line in enumerate(doc.line_items, start=1):
        expected = round(line.quantity * line.unit_price, 2)
        if not _close(expected, line.amount, max(amount_tolerance, abs(expected) * 0.0005)):
            add("line_math", "error", f"Line {n}: {line.quantity:g} x {_money(line.unit_price)} = {_money(expected)}, "
                f"but the line shows {_money(line.amount)}.", f"line_items[{n - 1}]")
    lines_sum = round(sum(l.amount for l in doc.line_items), 2)
    if doc.subtotal is not None and not _close(lines_sum, doc.subtotal, amount_tolerance):
        add("subtotal_mismatch", "error", f"Lines add up to {_money(lines_sum)}, subtotal shows {_money(doc.subtotal)}.", "subtotal")
    base = doc.subtotal if doc.subtotal is not None else lines_sum
    expected_total = round(base + (doc.tax_amount or 0) + (doc.shipping_amount or 0), 2)
    if not _close(expected_total, doc.total, amount_tolerance):
        add("total_mismatch", "error", f"Subtotal + tax + shipping = {_money(expected_total)}, but the total shows "
            f"{_money(doc.total)} (difference {_money(doc.total - expected_total)}).", "total")

    # --- dates -----------------------------------------------------------------------------------------------
    issued = date.fromisoformat(doc.invoice_date)
    if issued > today + timedelta(days=1):
        add("future_date", "warning", f"Invoice date {issued} is in the future.", "invoice_date")
    if doc.due_date and date.fromisoformat(doc.due_date) < issued:
        add("due_before_issue", "warning", f"Due date {doc.due_date} is before the invoice date {doc.invoice_date}.", "due_date")

    # --- purchase order matching -----------------------------------------------------------------------------
    if doc.document_type == "credit_note":
        add("credit_note", "info", "Credit note: will be posted as a vendor credit.")
    if not doc.po_number:
        if doc.document_type == "invoice":
            add("missing_po", "warning", "No PO number on the invoice. Confirm who ordered this.", "po_number")
    else:
        po = ref.po(doc.po_number)
        if po is None:
            add("po_not_found", "warning", f"PO {doc.po_number} does not exist in the system.", "po_number")
        elif vendor and po.vendor_id != vendor.vendor_id:
            owner = ref.vendor_by_id(po.vendor_id)
            add("po_vendor_mismatch", "error", f"PO {po.po_number} was issued to {owner.name if owner else po.vendor_id}, "
                f"not {vendor.name}.", "po_number")
        elif doc.document_type == "invoice":
            issues.extend(_match_lines(doc, po, price_tolerance_pct))

    # --- fields the model could not read with confidence -----------------------------------------------------
    if doc.uncertain_fields:
        add("low_confidence", "warning", "Hard to read: " + ", ".join(doc.uncertain_fields) + ". Check against the document.",
            doc.uncertain_fields[0])

    severities = {i.severity for i in issues}
    status = "needs_review" if severities & {"error", "warning"} else "ready"
    return CheckResult(status, vendor.vendor_id if vendor else None, issues)


def _match_lines(doc: InvoiceExtraction, po, price_tolerance_pct: float) -> list[Issue]:
    """Two-way match: every invoiced line must be on the PO, at no more than the ordered quantity and price."""
    out: list[Issue] = []
    by_sku = {norm_id(l["sku"]): l for l in po.lines if l.get("sku")}
    by_desc = {norm(l["description"]): l for l in po.lines}
    partial = False
    for n, line in enumerate(doc.line_items, start=1):
        ordered = by_sku.get(norm_id(line.sku)) if line.sku else None
        ordered = ordered or by_desc.get(norm(line.description))
        where = f"line_items[{n - 1}]"
        if ordered is None:
            out.append(Issue("item_not_on_po", "warning", f"Line {n} ({line.description}) is not on PO {po.po_number}.", where))
            continue
        if line.quantity > ordered["quantity"] + 1e-9:
            out.append(Issue("qty_over_po", "error", f"Line {n}: billed {line.quantity:g}, ordered {ordered['quantity']:g} "
                             f"on PO {po.po_number}.", where))
        elif line.quantity < ordered["quantity"] - 1e-9:
            partial = True
        limit = ordered["unit_price"] * (1 + price_tolerance_pct / 100)
        if line.unit_price > limit + 1e-9:
            pct = (line.unit_price / ordered["unit_price"] - 1) * 100
            out.append(Issue("price_over_po", "error", f"Line {n}: unit price {_money(line.unit_price)} is {pct:.1f}% above "
                             f"the PO price {_money(ordered['unit_price'])}.", where))
    if partial:
        out.append(Issue("partial_delivery", "info", f"Fewer units billed than ordered on PO {po.po_number} (partial delivery)."))
    return out
