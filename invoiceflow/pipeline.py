"""Receive -> extract -> check -> store. Also re-check after a reviewer edits, approve, reject."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .checks import CheckResult, run_checks
from .config import Settings
from .extractor import Extractor, file_sha256
from .reference import Reference, norm, norm_id
from .schema import InvoiceExtraction
from .store import Store, now

SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


@dataclass
class Processed:
    doc_id: int
    file: str
    status: str
    skipped: bool = False  # same file received before


class Pipeline:
    def __init__(self, settings: Settings, extractor: Extractor, store: Store | None = None, ref: Reference | None = None):
        self.settings = settings
        self.extractor = extractor
        self.store = store or Store(settings.db_path)
        self.ref = ref or Reference.load(settings.vendors_csv, settings.purchase_orders_json)

    def _check(self, data: InvoiceExtraction, exclude_id: int | None = None) -> CheckResult:
        return run_checks(
            data, self.ref,
            find_duplicate=lambda vk, ik: self.store.find_duplicate(vk, ik, exclude_id),
            amount_tolerance=self.settings.amount_tolerance,
            price_tolerance_pct=self.settings.price_tolerance_pct,
        )

    def _keys(self, data: InvoiceExtraction, vendor_id: str | None) -> tuple[str, str]:
        return vendor_id or norm(data.vendor_name), norm_id(data.invoice_number)

    def process(self, path: Path) -> Processed:
        sha = file_sha256(path)
        existing = self.store.by_sha(sha)
        if existing:  # the exact same file again: nothing to do
            return Processed(existing["id"], path.name, existing["status"], skipped=True)
        data = self.extractor.extract(path)
        result = self._check(data)
        vendor_key, invoice_key = self._keys(data, result.vendor_id)
        doc_id = self.store.insert(
            file_name=path.name, file_path=str(path.resolve()), sha256=sha, status=result.status,
            vendor_id=result.vendor_id, vendor_key=vendor_key, invoice_key=invoice_key,
            extracted=data.model_dump(), issues=[i.to_dict() for i in result.issues],
            extractor=getattr(self.extractor, "name", "unknown"), usage=getattr(self.extractor, "last_usage", None),
        )
        self.store.log(doc_id, "checked", f"{result.status}: {len(result.issues)} issue(s)")
        return Processed(doc_id, path.name, result.status)

    def process_folder(self, folder: Path) -> list[Processed]:
        files = sorted(p for p in folder.iterdir() if p.suffix.lower() in SUPPORTED)
        return [self.process(p) for p in files]

    def save_correction(self, doc_id: int, corrected: InvoiceExtraction, note: str | None = None) -> CheckResult:
        """A reviewer fixed some fields: store them and run every check again."""
        result = self._check(corrected, exclude_id=doc_id)
        vendor_key, invoice_key = self._keys(corrected, result.vendor_id)
        self.store.update(doc_id, corrected=corrected.model_dump(), issues=[i.to_dict() for i in result.issues],
                          status=result.status, vendor_id=result.vendor_id, vendor_key=vendor_key, invoice_key=invoice_key)
        self.store.log(doc_id, "corrected", note or f"{result.status}: {len(result.issues)} issue(s)")
        return result

    def approve(self, doc_id: int, note: str | None = None, override_errors: bool = False) -> None:
        doc = self.store.get(doc_id)
        if doc is None:
            raise KeyError(doc_id)
        if doc["status"] in ("duplicate", "rejected", "exported"):
            raise ValueError(f"Document #{doc_id} is {doc['status']} and cannot be approved.")
        errors = [i for i in doc["issues"] if i["severity"] == "error"]
        if errors and not override_errors:
            raise ValueError(f"Document #{doc_id} still has {len(errors)} error(s). Fix them or approve with an override note.")
        if errors and not note:
            raise ValueError("Approving with errors needs a note explaining why.")
        self.store.update(doc_id, status="approved", reviewed_at=now(), review_note=note)
        self.store.log(doc_id, "approved", note)

    def reject(self, doc_id: int, note: str) -> None:
        self.store.update(doc_id, status="rejected", reviewed_at=now(), review_note=note)
        self.store.log(doc_id, "rejected", note)
