from conftest import ANSWERS
from invoiceflow.evaluate import evaluate


def test_accuracy_report_counts_the_planted_misread(processed):
    rep = evaluate({stem: d["extracted"] for stem, d in processed.items()}, ANSWERS)
    assert rep.documents == 30
    assert rep.fields_checked == 300 and rep.fields_correct == 299
    assert rep.misses == [("27_V005_INV-1680_scan", "total", 1894.8, 1094.8)]
    assert rep.line_accuracy == 1.0
