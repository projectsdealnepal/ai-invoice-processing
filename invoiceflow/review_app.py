"""Review screen (Streamlit): see each document next to what the AI read, fix fields, approve or reject.

    invoiceflow review        (or: streamlit run invoiceflow/review_app.py)
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import pypdfium2 as pdfium
import streamlit as st
from PIL import Image

from invoiceflow.config import Settings
from invoiceflow.exporters import EXPORTABLE, QuickBooksClient, QuickBooksConfig, QuickBooksError, to_csv
from invoiceflow.extractor import ClaudeExtractor, RecordedExtractor
from invoiceflow.pipeline import Pipeline
from invoiceflow.schema import InvoiceExtraction, LineItem
from invoiceflow.store import now

st.set_page_config(page_title="InvoiceFlow review", page_icon="🧾", layout="wide")
settings = Settings.from_env()

STATUS_LABEL = {"needs_review": "🟠 Needs review", "ready": "🟢 Ready", "approved": "✅ Approved",
                "duplicate": "🔁 Duplicate", "rejected": "⛔ Rejected", "exported": "📤 Exported"}
SEVERITY = {"error": "🔴", "warning": "🟠", "info": "🔵"}


@st.cache_resource
def get_pipeline(mode: str) -> Pipeline:
    extractor = RecordedExtractor(Path("tests/fixtures/recorded")) if mode == "recorded" else ClaudeExtractor(settings.model)
    return Pipeline(settings, extractor)


@st.cache_data(show_spinner=False)
def page_images(path: str, mtime: float) -> list[Image.Image]:
    p = Path(path)
    if p.suffix.lower() != ".pdf":
        return [Image.open(p)]
    return [page.render(scale=1.6).to_pil() for page in pdfium.PdfDocument(str(p))]


has_key = bool(os.getenv("ANTHROPIC_API_KEY"))
mode = "claude" if has_key else "recorded"
pipe = get_pipeline(mode)
store = pipe.store

# ------------------------------------------------------------------------------------------------ sidebar
with st.sidebar:
    st.title("🧾 InvoiceFlow")
    st.caption(f"Reading with **{settings.model}**" if has_key else "No ANTHROPIC_API_KEY: replaying recorded results")
    folder = st.text_input("Folder to process", "samples")
    if st.button("Process new documents", type="primary", width="stretch"):
        with st.spinner("Reading documents..."):
            results = pipe.process_folder(Path(folder))
        new = [r for r in results if not r.skipped]
        st.success(f"{len(new)} new, {len(results) - len(new)} already received")
    docs = store.list()
    counts = pd.Series([d["status"] for d in docs]).value_counts() if docs else pd.Series(dtype=int)
    st.divider()
    c1, c2 = st.columns(2)
    c1.metric("Received", len(docs))
    c2.metric("Needs review", int(counts.get("needs_review", 0)))
    c1.metric("Ready / approved", int(counts.get("ready", 0) + counts.get("approved", 0)))
    c2.metric("Duplicates", int(counts.get("duplicate", 0)))
    st.divider()
    show = st.multiselect("Show", list(STATUS_LABEL), default=["needs_review", "ready", "approved", "duplicate"],
                          format_func=STATUS_LABEL.get)

    exportable = [d for d in docs if d["status"] in EXPORTABLE]
    st.subheader("Send to accounting")
    st.download_button(f"Download CSV ({len(exportable)})", to_csv(exportable), "bills.csv", "text/csv",
                       width="stretch", disabled=not exportable)
    if st.button(f"Post to QuickBooks ({len(exportable)})", width="stretch", disabled=not exportable):
        try:
            qbo = QuickBooksClient(QuickBooksConfig.from_env())
            for d in exportable:
                ref = qbo.post(d)
                store.update(d["id"], status="exported", exported_at=now(), export_ref=f"qbo:{ref}")
                store.log(d["id"], "exported", f"QuickBooks {ref}")
            st.success(f"Posted {len(exportable)} documents")
            st.rerun()
        except QuickBooksError as e:
            st.error(str(e))

# ------------------------------------------------------------------------------------------------- queue
st.header("Review queue")
ORDER = {"needs_review": 0, "ready": 1, "approved": 2, "duplicate": 3, "rejected": 4, "exported": 5}
queue = sorted((d for d in docs if d["status"] in show), key=lambda d: (ORDER.get(d["status"], 9), d["id"]))
if not queue:
    st.info("Nothing here. Process a folder from the sidebar.")
    st.stop()

table = pd.DataFrame([{
    "#": d["id"], "Status": STATUS_LABEL.get(d["status"], d["status"]), "Vendor": d["data"]["vendor_name"],
    "Invoice": d["data"]["invoice_number"], "Date": d["data"]["invoice_date"],
    "Total": f"{d['data']['currency']} {d['data']['total']:,.2f}",
    "Issues": ", ".join(i["code"] for i in d["issues"] if i["severity"] != "info") or "-",
} for d in queue])
st.dataframe(table, hide_index=True, width="stretch", height=min(38 * (len(table) + 1), 420))

ids = [d["id"] for d in queue]
default = next((i for i, d in enumerate(queue) if d["status"] == "needs_review"), 0)
if st.session_state.get("open_doc") not in ids:
    st.session_state["open_doc"] = ids[default]
doc_id = st.selectbox("Open document", ids, key="open_doc",
                      format_func=lambda i: next(f"#{d['id']}  {d['data']['vendor_name']}  {d['data']['invoice_number']}"
                                                 for d in queue if d["id"] == i))
doc = store.get(doc_id)
data = doc["data"]

# ------------------------------------------------------------------------------------------------ detail
left, right = st.columns([1.05, 1])
with left:
    st.subheader(doc["file_name"])
    path = Path(doc["file_path"])
    if path.exists():
        for img in page_images(str(path), path.stat().st_mtime):
            st.image(img, width="stretch")
    else:
        st.warning(f"File not found: {path}")

with right:
    st.subheader(STATUS_LABEL.get(doc["status"], doc["status"]))
    for issue in doc["issues"]:
        st.markdown(f"{SEVERITY[issue['severity']]} **{issue['code']}**: {issue['message']}")
    if not doc["issues"]:
        st.markdown("🟢 All checks passed.")
    locked = doc["status"] in ("exported", "duplicate", "rejected")

    with st.form(f"edit-{doc_id}"):
        a, b = st.columns(2)
        vendor = a.text_input("Vendor", data["vendor_name"], disabled=locked)
        number = b.text_input("Invoice number", data["invoice_number"], disabled=locked)
        inv_date = a.text_input("Invoice date (YYYY-MM-DD)", data["invoice_date"], disabled=locked)
        due = b.text_input("Due date", data.get("due_date") or "", disabled=locked)
        po = a.text_input("PO number", data.get("po_number") or "", disabled=locked)
        currency = b.text_input("Currency", data["currency"], disabled=locked)
        lines = st.data_editor(pd.DataFrame(data["line_items"]), num_rows="dynamic", width="stretch",
                               disabled=locked, key=f"lines-{doc_id}")
        c, d_, e = st.columns(3)
        subtotal = c.number_input("Subtotal", value=float(data.get("subtotal") or 0), format="%.2f", disabled=locked)
        tax = d_.number_input("Tax", value=float(data.get("tax_amount") or 0), format="%.2f", disabled=locked)
        ship = e.number_input("Shipping", value=float(data.get("shipping_amount") or 0), format="%.2f", disabled=locked)
        total = st.number_input("Total", value=float(data["total"]), format="%.2f", disabled=locked)
        save = st.form_submit_button("Save corrections and re-check", disabled=locked)
    if save:
        try:
            corrected = InvoiceExtraction(
                document_type=data["document_type"], vendor_name=vendor, vendor_tax_id=data.get("vendor_tax_id"),
                invoice_number=number, invoice_date=inv_date, due_date=due or None, po_number=po or None,
                currency=currency, subtotal=subtotal, tax_amount=tax, shipping_amount=ship or None, total=total,
                line_items=[LineItem(**{k: (None if pd.isna(v) else v) for k, v in row.items()})
                            for row in lines.to_dict("records") if row.get("description")],
                uncertain_fields=[], notes=data.get("notes"))
            result = pipe.save_correction(doc_id, corrected, "edited in review screen")
            st.success(f"Saved. Now: {result.status} ({len(result.issues)} issue(s))")
            st.rerun()
        except Exception as ex:  # bad date or number typed in
            st.error(f"Could not save: {ex}")

    if not locked:
        note = st.text_input("Note (required to approve with errors or to reject)", key=f"note-{doc_id}")
        x, y, z = st.columns(3)
        if x.button("Approve", type="primary", width="stretch"):
            try:
                pipe.approve(doc_id, note or None)
                st.rerun()
            except ValueError as ex:
                st.error(str(ex))
        if y.button("Approve anyway", width="stretch", help="Override errors; needs a note"):
            try:
                pipe.approve(doc_id, note or None, override_errors=True)
                st.rerun()
            except ValueError as ex:
                st.error(str(ex))
        if z.button("Reject", width="stretch"):
            if not note:
                st.error("Add a note saying why.")
            else:
                pipe.reject(doc_id, note)
                st.rerun()

    with st.expander("History"):
        for ev in store.events(doc_id):
            st.write(f"{ev['at']}  **{ev['action']}**  {ev['detail'] or ''}")
