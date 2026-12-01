"""The Claude extractor builds the right request and handles the reply, using a fake client (no network)."""

import json
from types import SimpleNamespace

import pytest

from conftest import RECORDED, SAMPLES
from invoiceflow.extractor import ClaudeExtractor


class FakeMessages:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def create(self, **kw):
        self.calls.append(kw)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=r)],
                               usage=SimpleNamespace(input_tokens=1500, output_tokens=400))


def fake(replies):
    return SimpleNamespace(messages=FakeMessages(replies))


RECORDED_JSON = (RECORDED / "05_V005_INV-1621.json").read_text()


def test_request_shape_and_parsing():
    client = fake([RECORDED_JSON])
    ex = ClaudeExtractor("claude-sonnet-5-5", client=client)
    out = ex.extract(SAMPLES / "05_V005_INV-1621.pdf")
    call = client.messages.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    block = call["messages"][0]["content"][0]
    assert block["type"] == "document" and block["source"]["media_type"] == "application/pdf"
    fmt = call["output_config"]["format"]
    assert fmt["type"] == "json_schema" and "line_items" in fmt["schema"]["properties"]
    assert "Never correct arithmetic" in call["system"]
    assert out.currency == "EUR" and out.total == 1094.8
    assert ex.last_usage == {"input_tokens": 1500, "output_tokens": 400}


def test_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_: None)
    client = fake([RuntimeError("overloaded"), RECORDED_JSON])
    assert ClaudeExtractor("m", client=client).extract(SAMPLES / "05_V005_INV-1621.pdf").invoice_number == "INV-1621"
    assert len(client.messages.calls) == 2


def test_gives_up_with_clear_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda *_: None)
    bad = json.dumps({**json.loads(RECORDED_JSON), "invoice_date": "13.10.2026"})  # not ISO: rejected by the schema
    with pytest.raises(RuntimeError, match="Extraction failed"):
        ClaudeExtractor("m", client=fake([bad, bad, bad])).extract(SAMPLES / "05_V005_INV-1621.pdf")
