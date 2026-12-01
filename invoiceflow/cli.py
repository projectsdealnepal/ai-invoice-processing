"""Command line.

    invoiceflow run samples/                     read every document with Claude, check it, store it
    invoiceflow run samples/ --recorded DIR      same, replaying saved results (no API key needed)
    invoiceflow status                           summary of everything received
    invoiceflow show 15                          one document: fields + issues + history
    invoiceflow approve 15 --note "..."          approve (add --override to approve despite errors)
    invoiceflow reject 19 --note "..."           reject
    invoiceflow export-csv --out bills.csv       CSV of approved / ready documents
    invoiceflow push-qbo [--dry-run]             post approved / ready documents to QuickBooks Online
    invoiceflow eval                             accuracy against the answer key in samples/answers
    invoiceflow inbox --to incoming/             download invoice attachments from an IMAP inbox
    invoiceflow review                           open the review screen in the browser
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from .config import Settings
from .exporters import EXPORTABLE, QuickBooksClient, QuickBooksConfig, QuickBooksError, to_csv
from .extractor import ClaudeExtractor, RecordedExtractor, save_recording
from .pipeline import Pipeline
from .store import Store, now

ICON = {"ready": "OK ", "approved": "OK ", "needs_review": "!! ", "duplicate": "DUP", "rejected": "X  ", "exported": "-> "}


class RecordingExtractor:
    """Wraps the live extractor and saves each result so the run can be replayed later."""

    def __init__(self, inner, folder: Path) -> None:
        self.inner, self.folder, self.name = inner, folder, getattr(inner, "name", "claude")

    @property
    def last_usage(self):
        return getattr(self.inner, "last_usage", None)

    def extract(self, path: Path):
        result = self.inner.extract(path)
        save_recording(result, self.folder, path)
        return result


def _pipeline(settings: Settings, recorded: str | None = None, record: str | None = None) -> Pipeline:
    if recorded:
        extractor = RecordedExtractor(Path(recorded))
    else:
        extractor = ClaudeExtractor(settings.model)
        if record:
            extractor = RecordingExtractor(extractor, Path(record))
    return Pipeline(settings, extractor)


def _money(x) -> str:
    return f"{x:,.2f}" if isinstance(x, (int, float)) else "-"


def cmd_run(a, s: Settings) -> int:
    p = _pipeline(s, a.recorded, a.record)
    target = Path(a.path)
    files = [target] if target.is_file() else None
    results = [p.process(target)] if files else p.process_folder(target)
    tokens = 0
    for r in results:
        doc = p.store.get(r.doc_id)
        codes = ", ".join(i["code"] for i in doc["issues"]) or "-"
        tag = "(seen before)" if r.skipped else ""
        print(f"{ICON.get(r.status, '   ')} #{r.doc_id:<3} {r.file[:34]:34} {r.status:12} {codes} {tag}")
        if not r.skipped and doc.get("usage"):
            tokens += sum(v or 0 for v in doc["usage"].values())
    counts = Counter(r.status for r in results)
    print(f"\n{len(results)} documents: " + ", ".join(f"{n} {k}" for k, n in counts.most_common()))
    if tokens:
        print(f"Claude tokens used: {tokens:,}")
    return 0


def cmd_status(a, s: Settings) -> int:
    docs = Store(s.db_path).list()
    if not docs:
        print("Nothing received yet. Run: invoiceflow run samples/")
        return 0
    print(f"{'#':>3}  {'status':12} {'vendor':28} {'invoice':12} {'total':>12}  issues")
    for d in docs:
        data = d["data"]
        codes = ", ".join(i["code"] for i in d["issues"] if i["severity"] != "info") or "-"
        print(f"{d['id']:>3}  {d['status']:12} {data['vendor_name'][:28]:28} {data['invoice_number'][:12]:12} "
              f"{data['currency']} {_money(data['total']):>9}  {codes}")
    c = Counter(d["status"] for d in docs)
    straight = sum(1 for d in docs if d["status"] in ("ready",) or (d["status"] in ("approved", "exported") and not d["issues"]))
    print("\n" + ", ".join(f"{n} {k}" for k, n in c.most_common()) + f"  |  straight-through: {straight}/{len(docs)}")
    return 0


def cmd_show(a, s: Settings) -> int:
    store = Store(s.db_path)
    d = store.get(a.id)
    if not d:
        print(f"No document #{a.id}")
        return 1
    print(f"#{d['id']} {d['file_name']}  [{d['status']}]")
    print(json.dumps(d["data"], indent=2))
    print("\nIssues:")
    for i in d["issues"] or [{"severity": "-", "code": "none", "message": ""}]:
        print(f"  {i['severity']:7} {i['code']}: {i['message']}")
    print("\nHistory:")
    for e in store.events(a.id):
        print(f"  {e['at']}  {e['action']}  {e['detail'] or ''}")
    return 0


def cmd_approve(a, s: Settings) -> int:
    p = Pipeline(s, RecordedExtractor(Path(".")))
    try:
        p.approve(a.id, a.note, override_errors=a.override)
    except (ValueError, KeyError) as e:
        print(f"Not approved: {e}")
        return 1
    print(f"#{a.id} approved")
    return 0


def cmd_reject(a, s: Settings) -> int:
    Pipeline(s, RecordedExtractor(Path("."))).reject(a.id, a.note)
    print(f"#{a.id} rejected")
    return 0


def _exportable(store: Store) -> list[dict]:
    return [d for d in store.list() if d["status"] in EXPORTABLE]


def cmd_export_csv(a, s: Settings) -> int:
    store = Store(s.db_path)
    docs = _exportable(store)
    Path(a.out).write_text(to_csv(docs), encoding="utf-8")
    if a.mark:
        for d in docs:
            store.update(d["id"], status="exported", exported_at=now(), export_ref=f"csv:{a.out}")
            store.log(d["id"], "exported", a.out)
    print(f"{len(docs)} documents written to {a.out}")
    return 0


def cmd_push_qbo(a, s: Settings) -> int:
    store = Store(s.db_path)
    docs = _exportable(store)
    if not docs:
        print("Nothing to post: no approved or ready documents.")
        return 0
    try:
        client = QuickBooksClient(QuickBooksConfig.from_env())
    except QuickBooksError as e:
        print(e)
        return 1
    failures = 0
    for d in docs:
        label = f"#{d['id']} {d['data']['vendor_name']} {d['data']['invoice_number']}"
        if a.dry_run:
            print(f"would post {label}: {json.dumps(client.bill_payload(d['data'], '<vendor id>'))[:140]}...")
            continue
        try:
            ref = client.post(d)
        except QuickBooksError as e:
            failures += 1
            print(f"FAILED {label}: {e}")
            store.log(d["id"], "export_failed", str(e))
            continue
        store.update(d["id"], status="exported", exported_at=now(), export_ref=f"qbo:{ref}")
        store.log(d["id"], "exported", f"QuickBooks {ref}")
        print(f"posted {label} -> {ref}")
    return 1 if failures else 0


def cmd_eval(a, s: Settings) -> int:
    from .evaluate import evaluate

    store = Store(s.db_path)
    results = {Path(d["file_name"]).stem: d["extracted"] for d in store.list()}
    if not results:
        print("Run the documents first: invoiceflow run samples/")
        return 1
    rep = evaluate(results, Path(a.answers))
    print(f"Documents: {rep.documents}")
    print(f"Header fields correct: {rep.fields_correct}/{rep.fields_checked} ({rep.field_accuracy:.1%})")
    print(f"Line items correct:    {rep.lines_correct}/{rep.lines_expected} ({rep.line_accuracy:.1%})")
    for name, (ok, n) in rep.by_field.items():
        print(f"  {name:15} {ok}/{n}")
    if rep.misses:
        print("\nDifferences (the checks should flag these for review):")
        for stem, name, got, want in rep.misses:
            print(f"  {stem}: {name} read as {got!r}, expected {want!r}")
    return 0


def cmd_inbox(a, s: Settings) -> int:
    from .inbox import fetch_attachments

    saved = fetch_attachments(Path(a.to))
    print(f"{len(saved)} attachment(s) saved to {a.to}")
    return 0


def cmd_review(a, s: Settings) -> int:
    app = Path(__file__).with_name("review_app.py")
    return subprocess.call([sys.executable, "-m", "streamlit", "run", str(app)])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="invoiceflow", description="AI invoice processing with Claude")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="process a file or a folder")
    r.add_argument("path")
    r.add_argument("--recorded", help="replay saved results from this folder instead of calling Claude")
    r.add_argument("--record", help="save each Claude result to this folder")
    sub.add_parser("status")
    sh = sub.add_parser("show"); sh.add_argument("id", type=int)
    ap = sub.add_parser("approve"); ap.add_argument("id", type=int); ap.add_argument("--note"); ap.add_argument("--override", action="store_true")
    rj = sub.add_parser("reject"); rj.add_argument("id", type=int); rj.add_argument("--note", required=True)
    ex = sub.add_parser("export-csv"); ex.add_argument("--out", default="bills.csv"); ex.add_argument("--mark", action="store_true", help="mark them exported")
    q = sub.add_parser("push-qbo"); q.add_argument("--dry-run", action="store_true")
    ev = sub.add_parser("eval"); ev.add_argument("--answers", default="samples/answers")
    ib = sub.add_parser("inbox"); ib.add_argument("--to", default="incoming")
    sub.add_parser("review")
    a = parser.parse_args(argv)
    handlers = {"run": cmd_run, "status": cmd_status, "show": cmd_show, "approve": cmd_approve, "reject": cmd_reject,
                "export-csv": cmd_export_csv, "push-qbo": cmd_push_qbo, "eval": cmd_eval, "inbox": cmd_inbox,
                "review": cmd_review}
    return handlers[a.cmd](a, Settings.from_env())


if __name__ == "__main__":
    sys.exit(main())
