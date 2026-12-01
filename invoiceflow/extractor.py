"""Turn a PDF or image into an InvoiceExtraction.

ClaudeExtractor  - the real thing: sends the document to the Claude API and gets schema-valid JSON back.
RecordedExtractor - replays saved results (tests, offline demos, CI); no API key needed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import time
from pathlib import Path
from typing import Protocol

from .schema import InvoiceExtraction

SYSTEM_PROMPT = """You extract data from supplier documents for an accounts-payable team.

Rules:
- Return exactly what is printed. Never correct arithmetic: if the printed total does not add up, return the printed total.
- Dates as YYYY-MM-DD. Read European dates (13.10.2026) and written dates (10 Oct 2026) correctly.
- Numbers as plain decimals: "1.094,80" (European) is 1094.80; "1,094.80" is 1094.80.
- The vendor is the company that ISSUED the document, never the bill-to / ship-to customer.
- Credit notes: document_type "credit_note", quantities and amounts negative.
- po_number: the buyer's purchase order / order reference / Bestellnr. if printed, otherwise null. Do not guess.
- Multi-page documents: include every line item from every page.
- Put a field name in uncertain_fields when you could not read it with confidence (blur, smudge, cut off).
- If the document is not an invoice or credit note, set document_type "not_an_invoice"."""


class Extractor(Protocol):
    name: str

    def extract(self, path: Path) -> InvoiceExtraction: ...


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _content_block(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode()
    mime = mimetypes.guess_type(path.name)[0] or "application/pdf"
    if mime == "application/pdf":
        return {"type": "document", "source": {"type": "base64", "media_type": mime, "data": data}}
    if mime in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
        return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}
    raise ValueError(f"Unsupported file type: {path.name}")


class ClaudeExtractor:
    """Reads documents with the Claude API. Needs ANTHROPIC_API_KEY in the environment."""

    name = "claude"

    def __init__(self, model: str, client=None, max_retries: int = 2) -> None:
        if client is None:
            import anthropic  # imported lazily so tests and offline demos don't need the key

            client = anthropic.Anthropic()
        self.client = client
        self.model = model
        self.max_retries = max_retries
        self.last_usage: dict | None = None

    def _schema(self) -> dict:
        from anthropic import transform_schema

        return transform_schema(InvoiceExtraction.model_json_schema())

    def extract(self, path: Path) -> InvoiceExtraction:
        request = dict(
            model=self.model,
            max_tokens=8000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": [
                _content_block(path),
                {"type": "text", "text": "Extract this document."},
            ]}],
            output_config={"format": {"type": "json_schema", "schema": self._schema()}},
        )
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.client.messages.create(**request)
                text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
                usage = getattr(response, "usage", None)
                self.last_usage = {"input_tokens": getattr(usage, "input_tokens", None),
                                   "output_tokens": getattr(usage, "output_tokens", None)}
                return InvoiceExtraction.model_validate_json(text)
            except Exception as exc:  # network blip, overload, or (rarely) invalid output: retry with backoff
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"Extraction failed for {path.name}: {last_error}") from last_error


class RecordedExtractor:
    """Replays extraction results saved as JSON (one file per document, named <document stem>.json)."""

    name = "recorded"

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def extract(self, path: Path) -> InvoiceExtraction:
        recorded = self.folder / f"{path.stem}.json"
        if not recorded.exists():
            raise FileNotFoundError(f"No recorded result for {path.name} in {self.folder}")
        return InvoiceExtraction.model_validate(json.loads(recorded.read_text()))


def save_recording(result: InvoiceExtraction, folder: Path, document: Path) -> None:
    """Save a live Claude result so the same run can be replayed later without the API."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{document.stem}.json").write_text(result.model_dump_json(indent=2))
