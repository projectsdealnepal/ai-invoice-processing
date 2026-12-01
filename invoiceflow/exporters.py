"""Send approved documents onward: a CSV any accounting system can import, or QuickBooks Online via its API.

QuickBooks setup (free): create an app at developer.intuit.com, connect it to a sandbox company, and get
tokens from Intuit's OAuth 2.0 Playground. Put them in .env (see .env.example).
"""

from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass
from typing import Any

import requests

EXPORTABLE = ("approved", "ready")  # "ready" = passed every check, so it can go straight through

CSV_COLUMNS = ["Document ID", "Type", "Vendor", "Vendor ID", "Bill No", "Bill Date", "Due Date", "PO Number", "Currency",
               "Line No", "Item", "Description", "Quantity", "Unit Price", "Line Amount", "Bill Total"]


def to_csv(docs: list[dict]) -> str:
    """One row per line item; tax and shipping become their own rows so every bill adds up to its total."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_COLUMNS)
    for d in docs:
        data = d["data"]
        kind = "Vendor Credit" if data["document_type"] == "credit_note" else "Bill"
        head = [d["id"], kind, data["vendor_name"], d.get("vendor_id") or "", data["invoice_number"], data["invoice_date"],
                data.get("due_date") or "", data.get("po_number") or "", data["currency"]]
        rows = [(l.get("sku") or "", l["description"], l["quantity"], l["unit_price"], l["amount"]) for l in data["line_items"]]
        if data.get("tax_amount"):
            rows.append(("TAX", "Tax", 1, data["tax_amount"], data["tax_amount"]))
        if data.get("shipping_amount"):
            rows.append(("SHIPPING", "Shipping", 1, data["shipping_amount"], data["shipping_amount"]))
        for n, r in enumerate(rows, start=1):
            w.writerow([*head, n, *r, data["total"]])
    return out.getvalue()


# ---------------------------------------------------------------------------------------------- QuickBooks


class QuickBooksError(RuntimeError):
    pass


@dataclass
class QuickBooksConfig:
    realm_id: str
    access_token: str
    expense_account_id: str
    sandbox: bool = True
    minor_version: str = "75"
    home_currency: str = "USD"

    @classmethod
    def from_env(cls) -> "QuickBooksConfig":
        missing = [k for k in ("QBO_REALM_ID", "QBO_ACCESS_TOKEN", "QBO_EXPENSE_ACCOUNT_ID") if not os.getenv(k)]
        if missing:
            raise QuickBooksError("QuickBooks is not configured. Missing in .env: " + ", ".join(missing))
        return cls(os.environ["QBO_REALM_ID"], os.environ["QBO_ACCESS_TOKEN"], os.environ["QBO_EXPENSE_ACCOUNT_ID"],
                   sandbox=os.getenv("QBO_ENVIRONMENT", "sandbox") != "production",
                   home_currency=os.getenv("QBO_HOME_CURRENCY", "USD"))


def refresh_access_token(client_id: str, client_secret: str, refresh_token: str, session=None) -> dict:
    """Swap a refresh token for a new access token (they last one hour)."""
    s = session or requests.Session()
    r = s.post("https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer",
               data={"grant_type": "refresh_token", "refresh_token": refresh_token},
               auth=(client_id, client_secret), headers={"Accept": "application/json"}, timeout=30)
    if r.status_code != 200:
        raise QuickBooksError(f"Token refresh failed ({r.status_code}): {r.text[:200]}")
    return r.json()


class QuickBooksClient:
    def __init__(self, cfg: QuickBooksConfig, session=None) -> None:
        self.cfg = cfg
        self.s = session or requests.Session()
        host = "sandbox-quickbooks.api.intuit.com" if cfg.sandbox else "quickbooks.api.intuit.com"
        self.base = f"https://{host}/v3/company/{cfg.realm_id}"
        self._vendor_cache: dict[str, str] = {}

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.cfg.access_token}", "Accept": "application/json",
                "Content-Type": "application/json"}

    def _call(self, method: str, path: str, **kw) -> dict:
        r = self.s.request(method, f"{self.base}/{path}", headers=self._headers(),
                           params={"minorversion": self.cfg.minor_version, **kw.pop("params", {})}, timeout=30, **kw)
        if r.status_code == 401:
            raise QuickBooksError("QuickBooks rejected the access token (expired?). Refresh it and try again.")
        if r.status_code >= 400:
            raise QuickBooksError(f"QuickBooks error {r.status_code}: {r.text[:300]}")
        return r.json()

    def vendor_ref(self, name: str) -> str:
        """Find the vendor by display name, or create it."""
        if name in self._vendor_cache:
            return self._vendor_cache[name]
        safe = name.replace("'", "\\'")
        found = self._call("GET", "query", params={"query": f"select Id from Vendor where DisplayName = '{safe}'"})
        vendors = found.get("QueryResponse", {}).get("Vendor", [])
        vid = vendors[0]["Id"] if vendors else self._call("POST", "vendor", json={"DisplayName": name})["Vendor"]["Id"]
        self._vendor_cache[name] = vid
        return vid

    def bill_payload(self, data: dict[str, Any], vendor_id: str) -> dict:
        credit = data["document_type"] == "credit_note"
        account = {"AccountRef": {"value": self.cfg.expense_account_id}}
        lines = []
        for l in data["line_items"]:
            desc = f"{l['sku']} - {l['description']}" if l.get("sku") else l["description"]
            lines.append({"DetailType": "AccountBasedExpenseLineDetail", "Amount": round(abs(l["amount"]), 2),
                          "Description": f"{desc} ({abs(l['quantity']):g} x {l['unit_price']:.2f})",
                          "AccountBasedExpenseLineDetail": account})
        for label, key in (("Tax", "tax_amount"), ("Shipping", "shipping_amount")):
            if data.get(key):
                lines.append({"DetailType": "AccountBasedExpenseLineDetail", "Amount": round(abs(data[key]), 2),
                              "Description": label, "AccountBasedExpenseLineDetail": account})
        payload = {"VendorRef": {"value": vendor_id}, "TxnDate": data["invoice_date"], "DocNumber": data["invoice_number"][:21],
                   "Line": lines, "PrivateNote": f"PO {data.get('po_number') or '-'} | imported by InvoiceFlow"}
        if data["currency"] != self.cfg.home_currency:  # needs Multicurrency turned on in the QuickBooks company
            payload["CurrencyRef"] = {"value": data["currency"]}
        if data.get("due_date") and not credit:
            payload["DueDate"] = data["due_date"]
        return payload

    def post(self, doc: dict) -> str:
        """Create a Bill (or a VendorCredit for credit notes). Returns the QuickBooks id."""
        data = doc["data"]
        vendor_id = self.vendor_ref(data["vendor_name"])
        entity = "vendorcredit" if data["document_type"] == "credit_note" else "bill"
        result = self._call("POST", entity, json=self.bill_payload(data, vendor_id))
        key = "VendorCredit" if entity == "vendorcredit" else "Bill"
        return f"{key}:{result[key]['Id']}"
