"""End to end on the 30 sample documents: every planted problem is caught, clean documents pass."""

from pathlib import Path

import pytest

from conftest import ANSWERS, SAMPLES, answer
from invoiceflow.schema import InvoiceExtraction

# issue code the checks must raise for each planted problem
PLANTED = {"qty_over_po": "qty_over_po", "price_over_po": "price_over_po", "total_mismatch": "total_mismatch",
           "duplicate": "duplicate", "unknown_vendor": "unknown_vendor", "missing_po": "missing_po",
           "po_vendor_mismatch": "po_vendor_mismatch", "credit_note": "credit_note", "due_before_issue": "due_before_issue",
           "partial_delivery": "partial_delivery"}


def test_every_planted_problem_is_caught(processed):
    for stem, doc in processed.items():
        codes = {i["code"] for i in doc["issues"]}
        for planted in answer(stem)["expected_issues"]:
            assert PLANTED[planted] in codes, f"{stem}: expected {planted}, got {codes}"


def test_clean_documents_go_straight_through(processed):
    clean = [s for s in processed if not answer(s)["expected_issues"] and s not in {"26_V004_INV-6573_scan", "27_V005_INV-1680_scan"}]
    assert len(clean) == 17
    for stem in clean:
        assert processed[stem]["status"] == "ready", (stem, processed[stem]["issues"])


def test_statuses(processed):
    status = {s: d["status"] for s, d in processed.items()}
    assert status["18_V002_INV-2474"] == "duplicate"
    assert status["14_V009_INV-2035"] == "ready"          # partial delivery is information only
    assert status["22_V005_CN-1660"] == "ready"           # credit note
    assert status["27_V005_INV-1680_scan"] == "needs_review"  # misread total caught by the arithmetic check


def test_same_file_twice_is_skipped(pipeline):
    f = SAMPLES / "01_V001_INV-3881.pdf"
    first, second = pipeline.process(f), pipeline.process(f)
    assert second.skipped and second.doc_id == first.doc_id
    assert len(pipeline.store.list()) == 1


def test_reviewer_fix_clears_the_issue(pipeline, processed):
    doc = processed["27_V005_INV-1680_scan"]
    fixed = InvoiceExtraction(**{**doc["extracted"], "total": 1094.80, "uncertain_fields": []})
    result = pipeline.save_correction(doc["id"], fixed, "total corrected from the scan")
    assert result.status == "ready" and result.issues == []
    stored = pipeline.store.get(doc["id"])
    assert stored["data"]["total"] == 1094.80 and stored["extracted"]["total"] == 1894.80  # original kept for audit


def test_correction_does_not_flag_itself_as_duplicate(pipeline, processed):
    doc = processed["03_V003_INV-4440"]
    result = pipeline.save_correction(doc["id"], InvoiceExtraction(**doc["extracted"]))
    assert "duplicate" not in {i.code for i in result.issues}


def test_approval_rules(pipeline, processed):
    over = processed["15_V001_INV-3943"]["id"]
    with pytest.raises(ValueError, match="error"):
        pipeline.approve(over)
    with pytest.raises(ValueError, match="note"):
        pipeline.approve(over, override_errors=True)
    pipeline.approve(over, "Extra boxes agreed by phone", override_errors=True)
    assert pipeline.store.get(over)["status"] == "approved"
    with pytest.raises(ValueError):
        pipeline.approve(processed["18_V002_INV-2474"]["id"])  # duplicates can't be approved
    history = [e["action"] for e in pipeline.store.events(over)]
    assert history[-1] == "approved"


def test_answer_key_covers_every_sample():
    assert {p.stem for p in SAMPLES.glob("*.pdf")} == {p.stem for p in ANSWERS.glob("*.json")}
