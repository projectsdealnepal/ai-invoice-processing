# InvoiceFlow: AI invoice processing with Claude

Accounts-payable teams still retype supplier invoices into their accounting system, line by line, and catch over-billing only when someone happens to notice. **InvoiceFlow reads every invoice with Claude, checks it against your suppliers and purchase orders, sends only the problem invoices to a person, and posts the rest to QuickBooks.**

![Review screen](docs/review-screen.png)

## What it does

1. **Receives documents** from a folder or an email inbox: PDFs, scans, photos.
2. **Reads them with Claude**: supplier, invoice number, dates, PO number, currency, every line item, tax, shipping, total. Multi-page invoices, European number formats (`1.094,80`), different date styles and photocopied scans are all handled. Output is forced into a fixed JSON schema, so there is nothing to parse.
3. **Checks every document**, like a careful AP clerk would:

| Check | Catches |
|---|---|
| Duplicate | The same supplier invoice number received twice |
| Supplier | Unknown suppliers (fuzzy name match + tax ID), unexpected currency |
| Arithmetic | Lines that don't multiply out, a subtotal or grand total that doesn't add up |
| PO match | Missing / unknown PO, PO issued to a different supplier, items not on the PO, **billed more than ordered**, **price above the PO** (2% tolerance), partial deliveries |
| Dates | Due date before invoice date, invoice dated in the future |
| Hard to read | Fields Claude marked as uncertain on a poor scan |

4. **Routes the result**: clean invoices are `ready` and go straight through; anything else lands in the **review queue** with the reason in plain words. Reviewers see the document next to the extracted fields, fix what's wrong (every check re-runs), then approve or reject. Approving despite an error requires a written reason, and every action is logged.
5. **Sends approved invoices on**: posted to **QuickBooks Online** as Bills (credit notes as Vendor Credits, suppliers created if missing), or exported as a **CSV** any accounting system can import.

## Results on the included sample set

30 realistic documents from 11 suppliers (USD, GBP, EUR, CAD; US, UK and German formats; 5 photocopied scans; a 2-page invoice; a credit note).

| Documents | Result |
|---|---|
| 17 clean invoices | **17 / 17** passed straight through, no human needed |
| 9 with a planted problem (over-billing, price increase, wrong total, duplicate, unknown supplier, missing PO, wrong PO, bad due date) | **9 / 9** held back with the right reason |
| 2 scans with a simulated misread / unreadable field | **2 / 2** held for review |
| 1 partial delivery, 1 credit note | flagged as information, passed through |

`invoiceflow eval` prints field-by-field accuracy against the answer key in `samples/answers/`.

> **About the bundled results:** the repo ships *simulated* extraction results in `tests/fixtures/recorded/` (built from the answer key, with a misread digit added to one scan) so the tests and the demo run without an API key. Run the samples through Claude yourself (below) to measure real accuracy and replace them with real recordings.

## Quick start

```bash
git clone https://github.com/projectsdealnepal/ai-invoice-processing.git
cd ai-invoice-processing
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q                                    # 24 passed, no API key needed

# Try it without an API key (replays the bundled results)
invoiceflow run samples/ --recorded tests/fixtures/recorded
invoiceflow review                           # opens the review screen at http://localhost:8501
```

### With Claude

```bash
cp .env.example .env                         # add ANTHROPIC_API_KEY
invoiceflow run samples/ --record tests/fixtures/recorded   # read all 30 with Claude, save the results
invoiceflow eval                             # real accuracy against the answer key
invoiceflow status
```

Model is set by `INVOICEFLOW_MODEL` (default `claude-sonnet-5-5`; `claude-haiku-5-5` is cheaper for clean PDFs). The token count of each run is printed so you can see the cost per document.

### Day-to-day commands

```bash
invoiceflow inbox --to incoming/             # download invoice attachments from an email inbox (IMAP)
invoiceflow run incoming/                    # read + check new documents (the same file twice is skipped)
invoiceflow show 15                          # one document: fields, issues, history
invoiceflow approve 15 --override --note "Extra boxes agreed by phone"
invoiceflow reject 19 --note "Unknown supplier"
invoiceflow export-csv --out bills.csv
invoiceflow push-qbo --dry-run               # preview, then without --dry-run to post
```

### QuickBooks Online (free sandbox)

1. Create a free developer account at developer.intuit.com and an app; it comes with a sandbox company.
2. Get an access token for the sandbox from Intuit's OAuth 2.0 Playground.
3. Put `QBO_REALM_ID`, `QBO_ACCESS_TOKEN` and the id of an expense account in `.env`.
4. `invoiceflow push-qbo`. Bills appear in the sandbox under Expenses → Vendors. Non-USD invoices need Multicurrency turned on in the company settings.

## How it's built

```
invoiceflow/
  schema.py       the JSON schema Claude must fill (Pydantic)
  extractor.py    Claude API call: PDF/image in, validated JSON out; retries; recorded-results replay
  reference.py    vendor master + purchase orders, fuzzy vendor matching
  checks.py       every business check above, with severities (error / warning / info)
  pipeline.py     receive -> extract -> check -> store; corrections, approval rules
  store.py        SQLite: documents, original + corrected data, issues, full event history
  exporters.py    CSV export and the QuickBooks Online connector
  inbox.py        IMAP email attachments
  review_app.py   Streamlit review screen
  cli.py          command line
scripts/          sample-set and fixture generators
samples/          30 documents + answer key
tests/            24 tests: checks, pipeline end to end, Claude request shape, QuickBooks calls (mocked)
```

Design choices worth knowing:

- **Claude copies totals as printed, it never fixes them.** The prompt forbids correcting arithmetic, so a wrong invoice stays wrong and the checks catch it.
- **The original extraction is never overwritten.** Corrections are stored separately, so you can always see what the AI read and what a person changed.
- **Reference data sits behind a small interface.** Swap the CSV/JSON for your ERP (QuickBooks vendors, NetSuite or SAP purchase orders) without touching the checks.
- **No document leaves your infrastructure except to the Claude API**, and the database is a single local file.

## Adapting it

Typical changes for a real deployment: connect the vendor list and open POs to the ERP, add three-way matching against goods receipts, add GL coding rules per supplier, post to NetSuite / Xero / SAP instead of QuickBooks, or run it on AWS (S3 upload triggers a Lambda, Postgres instead of SQLite).

---

Built by **Anand Gachhadar**, AI agent & LLM engineer (Python, AWS, Claude / OpenAI). Need document automation for your own invoices, purchase orders or claims? Find me on Upwork.

MIT licensed. All companies and documents in `samples/` are fictional.
