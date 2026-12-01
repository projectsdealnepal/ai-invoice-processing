import json
from dataclasses import replace
from pathlib import Path

import pytest

from invoiceflow.config import Settings
from invoiceflow.extractor import RecordedExtractor
from invoiceflow.pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
ANSWERS = SAMPLES / "answers"
RECORDED = ROOT / "tests" / "fixtures" / "recorded"


@pytest.fixture
def settings(tmp_path):
    base = Settings.from_env()
    return replace(base, db_path=tmp_path / "test.db", vendors_csv=ROOT / "data" / "vendors.csv",
                   purchase_orders_json=ROOT / "data" / "purchase_orders.json")


@pytest.fixture
def pipeline(settings):
    return Pipeline(settings, RecordedExtractor(RECORDED))


@pytest.fixture
def processed(pipeline):
    """The whole sample set run once: {file stem: stored document}."""
    pipeline.process_folder(SAMPLES)
    return {Path(d["file_name"]).stem: d for d in pipeline.store.list()}


def answer(stem: str) -> dict:
    return json.loads((ANSWERS / f"{stem}.json").read_text())
