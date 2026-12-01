"""The structure Claude must return for every document (enforced with JSON-schema structured output)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class LineItem(BaseModel):
    sku: str | None = Field(description="Item code / part number as printed, or null")
    description: str
    quantity: float = Field(description="Negative on credit notes")
    unit_price: float
    amount: float = Field(description="Line total exactly as printed on the document")


class InvoiceExtraction(BaseModel):
    document_type: Literal["invoice", "credit_note", "not_an_invoice"]
    vendor_name: str = Field(description="The supplier who issued the document (not the bill-to customer)")
    vendor_tax_id: str | None
    invoice_number: str = Field(description="Invoice or credit note number exactly as printed")
    invoice_date: str = Field(description="YYYY-MM-DD")
    due_date: str | None = Field(description="YYYY-MM-DD, or null if not printed")
    po_number: str | None = Field(description="Buyer's purchase order number, or null if not printed")
    currency: str = Field(description="ISO 4217 code, e.g. USD, EUR, GBP, CAD")
    line_items: list[LineItem]
    subtotal: float | None
    tax_amount: float | None
    shipping_amount: float | None
    total: float = Field(description="Grand total exactly as printed, even if it does not add up")
    uncertain_fields: list[str] = Field(
        description="Names of fields that were hard to read or ambiguous (blurry scan, smudged digit...). Empty if none.")
    notes: str | None = Field(description="Anything a reviewer should know, or null")

    @field_validator("invoice_date", "due_date")
    @classmethod
    def _iso_date(cls, v: str | None) -> str | None:
        if v is not None:
            date.fromisoformat(v)  # raises if the model returned a non-ISO date
        return v

    @field_validator("currency")
    @classmethod
    def _currency(cls, v: str) -> str:
        return v.strip().upper()
