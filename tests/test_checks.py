"""Unit tests for individual checks, independent of the sample set."""

from datetime import date

from conftest import ROOT
from invoiceflow.checks import run_checks
from invoiceflow.reference import PurchaseOrder, Reference, Vendor
from invoiceflow.schema import InvoiceExtraction, LineItem

REF = Reference(
    [Vendor("V1", "Acme Bolts Inc.", ["Acme Bolts"], "US", "USD", "US-11-1111111")],
    [PurchaseOrder("PO-1", "V1", "USD", [{"sku": "B-1", "description": "Bolt", "quantity": 10, "unit_price": 2.0}])],
)


def doc(**over) -> InvoiceExtraction:
    base = dict(document_type="invoice", vendor_name="Acme Bolts Inc.", vendor_tax_id=None, invoice_number="A-1",
                invoice_date="2026-10-01", due_date="2026-10-31", po_number="PO-1", currency="USD",
                line_items=[LineItem(sku="B-1", description="Bolt", quantity=10, unit_price=2.0, amount=20.0)],
                subtotal=20.0, tax_amount=1.0, shipping_amount=None, total=21.0, uncertain_fields=[], notes=None)
    base.update(over)
    return InvoiceExtraction(**base)


def codes(d, dup=None):
    return {i.code for i in run_checks(d, REF, find_duplicate=lambda *_: dup, today=date(2026, 11, 1)).issues}


def test_clean():
    assert codes(doc()) == set()


def test_vendor_matched_by_name_variant_and_tax_id():
    assert codes(doc(vendor_name="ACME BOLTS, INC")) == set()
    assert codes(doc(vendor_name="Totally different name", vendor_tax_id="us11-1111111")) == set()


def test_line_math_and_totals():
    bad_line = [LineItem(sku="B-1", description="Bolt", quantity=10, unit_price=2.0, amount=25.0)]
    assert {"line_math", "subtotal_mismatch"} <= codes(doc(line_items=bad_line))
    assert codes(doc(total=99.0)) == {"total_mismatch"}


def test_item_not_on_po_and_partial():
    other = [LineItem(sku="Z-9", description="Washer", quantity=1, unit_price=1.0, amount=1.0)]
    assert "item_not_on_po" in codes(doc(line_items=other, subtotal=1.0, total=2.0))
    half = [LineItem(sku="B-1", description="Bolt", quantity=5, unit_price=2.0, amount=10.0)]
    assert codes(doc(line_items=half, subtotal=10.0, total=11.0)) == {"partial_delivery"}


def test_price_tolerance():
    within = [LineItem(sku="B-1", description="Bolt", quantity=10, unit_price=2.03, amount=20.3)]
    assert "price_over_po" not in codes(doc(line_items=within, subtotal=20.3, total=21.3))


def test_dates_currency_po_and_duplicate():
    assert "future_date" in codes(doc(invoice_date="2027-03-01", due_date="2027-04-01"))
    assert "currency_mismatch" in codes(doc(currency="EUR"))
    assert "po_not_found" in codes(doc(po_number="PO-404"))
    assert codes(doc(), dup=7) == {"duplicate"}


def test_not_an_invoice_is_rejected():
    r = run_checks(doc(document_type="not_an_invoice"), REF, find_duplicate=lambda *_: None)
    assert r.status == "rejected"


def test_reference_loads_from_files():
    ref = Reference.load(ROOT / "data" / "vendors.csv", ROOT / "data" / "purchase_orders.json")
    assert ref.match_vendor("Cedar and Pine Office Goods").vendor.vendor_id == "V003"
    assert ref.match_vendor("Quickstar Trading").vendor is None
    assert ref.po("po 2026 1001").po_number == "PO-2026-1001"
