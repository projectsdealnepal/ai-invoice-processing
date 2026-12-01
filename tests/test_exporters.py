"""CSV export and the QuickBooks connector (against a fake HTTP session)."""

import csv
import io
from collections import defaultdict

import pytest

from invoiceflow.exporters import QuickBooksClient, QuickBooksConfig, QuickBooksError, to_csv


def test_csv_lines_add_up_to_each_total(processed):
    docs = [d for d in processed.values() if d["status"] == "ready"]
    rows = list(csv.DictReader(io.StringIO(to_csv(docs))))
    sums, totals = defaultdict(float), {}
    for r in rows:
        sums[r["Document ID"]] += float(r["Line Amount"])
        totals[r["Document ID"]] = float(r["Bill Total"])
    assert len(totals) == len(docs)
    for doc_id, total in totals.items():
        assert abs(sums[doc_id] - total) < 0.02, doc_id
    assert any(r["Type"] == "Vendor Credit" for r in rows)


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        if self.status != 200:
            return FakeResponse(self.status, {"Fault": "nope"})
        if url.endswith("/query"):
            return FakeResponse(200, {"QueryResponse": {}})
        if url.endswith("/vendor"):
            return FakeResponse(200, {"Vendor": {"Id": "58"}})
        if url.endswith("/bill"):
            return FakeResponse(200, {"Bill": {"Id": "145"}})
        if url.endswith("/vendorcredit"):
            return FakeResponse(200, {"VendorCredit": {"Id": "146"}})
        raise AssertionError(url)


CFG = QuickBooksConfig(realm_id="9130", access_token="tok", expense_account_id="7")


def test_posts_bill_creating_vendor_once(processed):
    s = FakeSession()
    qbo = QuickBooksClient(CFG, session=s)
    doc = processed["01_V001_INV-3881"]
    assert qbo.post(doc) == "Bill:145"
    assert qbo.post(processed["10_V001_INV-3905"]) == "Bill:145"
    posted = [c for c in s.calls if c[1].endswith("/bill")]
    body = posted[0][2]["json"]
    assert body["VendorRef"] == {"value": "58"} and body["DocNumber"] == "INV-3881"
    assert abs(sum(l["Amount"] for l in body["Line"]) - doc["data"]["total"]) < 0.02
    assert sum(c[1].endswith("/vendor") for c in s.calls) == 1  # same supplier: looked up / created once
    assert "sandbox-quickbooks" in posted[0][1]
    assert posted[0][2]["headers"]["Authorization"] == "Bearer tok"


def test_credit_note_and_foreign_currency(processed):
    s = FakeSession()
    ref = QuickBooksClient(CFG, session=s).post(processed["22_V005_CN-1660"])
    assert ref == "VendorCredit:146"
    body = [c for c in s.calls if c[1].endswith("/vendorcredit")][0][2]["json"]
    assert body["CurrencyRef"] == {"value": "EUR"} and all(l["Amount"] > 0 for l in body["Line"])


def test_expired_token_gives_clear_error(processed):
    with pytest.raises(QuickBooksError, match="expired"):
        QuickBooksClient(CFG, session=FakeSession(status=401)).post(processed["01_V001_INV-3881"])
