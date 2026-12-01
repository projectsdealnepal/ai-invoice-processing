"""Generate the demo document set: supplier invoices (PDF and scanned), open purchase orders and an answer key.

Every number is deterministic (seeded), so the set is identical on every run.
Some documents carry deliberate problems (wrong totals, duplicates, unknown supplier, quantities over the PO,
missing PO number...) so the demo shows the checks catching them.

    python scripts/make_samples.py
"""

from __future__ import annotations

import io
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
ANSWERS = SAMPLES / "answers"
DATA = ROOT / "data"
BUYER = ("Riverside Manufacturing Inc.", "1200 Harbor Road", "Portland, OR 97210, USA")
rng = random.Random(7)

VENDORS = {
    "V001": dict(name="Northwind Industrial Supply", addr=["4410 Commerce Pkwy", "Dallas, TX 75247, USA"], cur="USD", tax=0.0825, taxlabel="Sales tax 8.25%", tid="US-47-1938274", fmt="us", style="classic", color=colors.HexColor("#1f4e79")),
    "V002": dict(name="Bluepeak Packaging Co.", addr=["88 Industrial Way", "Columbus, OH 43219, USA"], cur="USD", tax=0.0575, taxlabel="Sales tax 5.75%", tid="US-83-2209471", fmt="us", style="modern", color=colors.HexColor("#0e7c86")),
    "V003": dict(name="Cedar & Pine Office Goods", addr=["21 Elm Street", "Burlington, VT 05401, USA"], cur="USD", tax=0.06, taxlabel="Sales tax 6%", tid="US-26-5510938", fmt="us", style="minimal", color=colors.HexColor("#3b5b2a")),
    "V004": dict(name="Atlas Fasteners Ltd", addr=["Unit 7, Riverside Park", "Sheffield S9 2RX, United Kingdom"], cur="GBP", tax=0.20, taxlabel="VAT 20%", tid="GB 284 1937 22", fmt="uk", style="classic", color=colors.HexColor("#7a1f1f")),
    "V005": dict(name="Helix Electronics GmbH", addr=["Industriestraße 14", "70565 Stuttgart, Germany"], cur="EUR", tax=0.19, taxlabel="MwSt. / VAT 19%", tid="DE 318 274 991", fmt="eu", style="european", color=colors.HexColor("#2b2b6f")),
    "V006": dict(name="Summit Safety Gear", addr=["990 Ridge Blvd", "Denver, CO 80216, USA"], cur="USD", tax=0.0, taxlabel="Tax (exempt)", tid="US-91-4402816", fmt="us", style="modern", color=colors.HexColor("#c45508")),
    "V007": dict(name="Orbit Logistics LLC", addr=["3 Freight Terminal Dr", "Memphis, TN 38118, USA"], cur="USD", tax=0.0, taxlabel="Tax", tid="US-55-7781203", fmt="us", style="minimal", color=colors.HexColor("#444444")),
    "V008": dict(name="Lumen Lighting Inc", addr=["250 King St W, Suite 400", "Toronto, ON M5H 1J9, Canada"], cur="CAD", tax=0.05, taxlabel="GST 5%", tid="CA 81927 3341 RT0001", fmt="us", style="classic", color=colors.HexColor("#8a6d00")),
    "V009": dict(name="Granite Tools & Hardware", addr=["1702 Quarry Rd", "Rockford, IL 61109, USA"], cur="USD", tax=0.0625, taxlabel="Sales tax 6.25%", tid="US-38-6620915", fmt="us", style="modern", color=colors.HexColor("#555b6e")),
    "V010": dict(name="Maple Chemical Corp", addr=["600 Laboratory Ln", "Newark, NJ 07114, USA"], cur="USD", tax=0.06625, taxlabel="Sales tax 6.625%", tid="US-72-1184930", fmt="us", style="classic", color=colors.HexColor("#2e6b4f")),
    "X999": dict(name="Quickstar Trading", addr=["Office 12, 5th Floor", "Dubai, United Arab Emirates"], cur="USD", tax=0.0, taxlabel="Tax", tid="", fmt="us", style="minimal", color=colors.HexColor("#222222")),
}

CATALOG = {
    "V001": [("NW-HB-12", "Hex bolt M12 x 60, zinc (box of 100)", 38.50), ("NW-WS-12", "Flat washer M12 (box of 200)", 14.20), ("NW-CB-50", "Cable ties 300mm (pack of 500)", 22.75), ("NW-GL-L", "Nitrile work gloves, size L (pair)", 2.15), ("NW-LUB-5", "Machine lubricant 5L", 46.90)],
    "V002": [("BP-BX-1818", "Corrugated box 18x18x18 in", 1.42), ("BP-TP-48", "Packing tape 48mm x 100m", 3.10), ("BP-STR-12", "Stretch film 18in x 1500ft", 21.60), ("BP-PAL-WD", "Wood pallet 48x40, heat treated", 14.75)],
    "V003": [("CP-PAP-A4", "Copy paper letter, 10 reams", 52.00), ("CP-PEN-BL", "Ballpoint pens blue (box of 50)", 11.40), ("CP-TON-26", "Toner cartridge 26A compatible", 64.99), ("CP-FLD-100", "Manila folders (box of 100)", 18.25)],
    "V004": [("AF-SS-M8", "Stainless socket screw M8x25 (100)", 27.40), ("AF-NUT-M8", "Nyloc nut M8 A2 (100)", 9.85), ("AF-RIV-48", "Blind rivet 4.8x12 (500)", 31.20)],
    "V005": [("HX-PSU-24", "Power supply 24V 10A DIN rail", 89.00), ("HX-REL-4", "Relay module 4-channel", 23.50), ("HX-CBL-5M", "Shielded sensor cable 5m", 12.80), ("HX-PLC-IO", "PLC I/O expansion module", 214.00)],
    "V006": [("SS-HH-W", "Hard hat, white, ratchet", 18.90), ("SS-GG-CL", "Safety goggles, anti-fog", 6.45), ("SS-VEST-L", "Hi-vis vest class 2, L", 9.80), ("SS-EAR-200", "Foam ear plugs (box of 200)", 24.30)],
    "V007": [("OL-FTL", "Full truckload Memphis to Portland", 3150.00), ("OL-LTL", "LTL freight, 4 pallets", 685.00), ("OL-FSC", "Fuel surcharge", 212.40), ("OL-LIFT", "Liftgate service", 85.00)],
    "V008": [("LL-HB-150", "LED high bay 150W 5000K", 129.00), ("LL-TUBE-4", "LED tube 4ft 18W (pack of 10)", 58.50), ("LL-EXIT", "LED exit sign with battery", 41.75)],
    "V009": [("GT-DRL-20", "Cordless drill 20V kit", 149.00), ("GT-BIT-SET", "Drill bit set, cobalt, 29 pc", 62.30), ("GT-WR-SET", "Combination wrench set SAE/metric", 88.40), ("GT-TAPE-25", "Tape measure 25ft", 12.95)],
    "V010": [("MC-IPA-20", "Isopropyl alcohol 99%, 20L", 74.00), ("MC-DEG-5", "Industrial degreaser 5gal", 96.50), ("MC-ABS-25", "Absorbent granules 25lb", 19.80)],
    "X999": [("QS-MISC", "General merchandise", 450.00), ("QS-SVC", "Consulting services", 1200.00)],
}


@dataclass
class Line:
    sku: str
    description: str
    quantity: float
    unit_price: float

    @property
    def amount(self) -> float:
        return round(self.quantity * self.unit_price, 2)


@dataclass
class Doc:
    file: str
    vendor: str
    number: str
    issued: date
    due: date | None
    po: str | None
    lines: list[Line]
    doc_type: str = "invoice"
    shipping: float = 0.0
    scan: bool = False
    total_override: float | None = None  # a deliberate arithmetic error printed on the document
    terms: str = "Net 30"
    expected_issues: list[str] = field(default_factory=list)
    note: str = ""

    @property
    def v(self) -> dict:
        return VENDORS[self.vendor]

    @property
    def subtotal(self) -> float:
        return round(sum(l.amount for l in self.lines), 2)

    @property
    def tax(self) -> float:
        return round(self.subtotal * self.v["tax"], 2)

    @property
    def total(self) -> float:
        return round(self.subtotal + self.tax + self.shipping, 2)


# ----------------------------------------------------------------------------------------------- formatting

def money(x: float, fmt: str) -> str:
    neg = x < 0
    s = f"{abs(x):,.2f}"
    if fmt == "eu":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return f"-{s}" if neg else s


def day(d: date, fmt: str) -> str:
    if fmt == "eu":
        return d.strftime("%d.%m.%Y")
    if fmt == "uk":
        return d.strftime("%d %b %Y")
    return d.strftime("%m/%d/%Y")


SYMBOL = {"USD": "$", "GBP": "£", "EUR": "€", "CAD": "CA$"}


# ------------------------------------------------------------------------------------------------ rendering

def render(doc: Doc) -> bytes:
    v = doc.v
    page = A4 if v["fmt"] in ("eu", "uk") else LETTER
    W, H = page
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=page)
    c.setTitle(f"{doc.doc_type.title()} {doc.number}")
    fmt, cur = v["fmt"], v["cur"]
    title = {"invoice": "INVOICE", "credit_note": "CREDIT NOTE"}[doc.doc_type]
    if v["style"] == "european" and doc.doc_type == "invoice":
        title = "RECHNUNG / INVOICE"

    def header():
        style = v["style"]
        if style == "modern":
            c.setFillColor(v["color"]); c.rect(0, H - 95, W, 95, fill=1, stroke=0)
            c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 20); c.drawString(40, H - 50, v["name"])
            c.setFont("Helvetica", 9)
            c.drawString(40, H - 66, "  ·  ".join(v["addr"]))
            if v["tid"]:
                c.drawString(40, H - 79, f"Tax ID {v['tid']}")
            c.setFont("Helvetica-Bold", 24); c.drawRightString(W - 40, H - 55, title)
            c.setFillColor(colors.black)
            return H - 125
        c.setFillColor(v["color"]); c.setFont("Helvetica-Bold", 18 if style != "minimal" else 14)
        c.drawString(40, H - 55, v["name"])
        c.setFillColor(colors.black); c.setFont("Helvetica", 9)
        y = H - 70
        for a in v["addr"]:
            c.drawString(40, y, a); y -= 12
        if v["tid"]:
            c.drawString(40, y, ("USt-IdNr. / VAT ID: " if style == "european" else "Tax ID: ") + v["tid"]); y -= 12
        c.setFont("Helvetica-Bold", 22 if style != "minimal" else 16)
        c.drawRightString(W - 40, H - 58, title)
        if style == "classic":
            c.setStrokeColor(v["color"]); c.setLineWidth(2); c.line(40, y - 4, W - 40, y - 4); c.setLineWidth(1)
        return y - 20

    def meta(y):
        labels = {
            "us": ["Invoice #", "Invoice date", "Due date", "PO number", "Terms"],
            "uk": ["Invoice No.", "Date", "Payment due", "Your order ref.", "Terms"],
            "eu": ["Rechnungsnr. / No.", "Datum / Date", "Fällig / Due", "Bestellnr. / PO", "Zahlungsziel"],
        }[fmt]
        if doc.doc_type == "credit_note":
            labels = ["Credit note #", labels[1], "Applies to", labels[3], labels[4]]
        values = [doc.number, day(doc.issued, fmt),
                  (day(doc.due, fmt) if doc.due else "-") if doc.doc_type == "invoice" else doc.note,
                  doc.po or "", doc.terms]
        c.setFont("Helvetica-Bold", 9); c.drawString(40, y, "BILL TO")
        c.setFont("Helvetica", 9)
        for i, t in enumerate(BUYER):
            c.drawString(40, y - 13 * (i + 1), t)
        x = W - 230
        for i, (lab, val) in enumerate(zip(labels, values)):
            if lab.startswith(("PO", "Your order", "Bestell")) and not val:
                continue  # documents with no PO simply omit the line
            c.setFont("Helvetica-Bold", 9); c.drawString(x, y - 13 * i, lab)
            c.setFont("Helvetica", 9); c.drawRightString(W - 40, y - 13 * i, val)
        return y - 85

    cols = [40, 120, W - 250, W - 170, W - 40]
    heads = {"eu": ["Art.-Nr.", "Beschreibung / Description", "Menge", "Preis", "Betrag"],
             "uk": ["Code", "Description", "Qty", "Unit price", "Net"],
             "us": ["Item", "Description", "Qty", "Unit price", "Amount"]}[fmt]

    def table_head(y):
        if v["style"] in ("modern", "classic", "european"):
            c.setFillColor(colors.HexColor("#eeeeee")); c.rect(36, y - 5, W - 72, 17, fill=1, stroke=0)
            c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(cols[0], y, heads[0]); c.drawString(cols[1], y, heads[1])
        c.drawRightString(cols[2] + 40, y, heads[2]); c.drawRightString(cols[3] + 55, y, heads[3]); c.drawRightString(cols[4], y, heads[4])
        return y - 18

    y = meta(header())
    y = table_head(y)
    c.setFont("Helvetica", 9)
    page_no = 1
    for i, ln in enumerate(doc.lines):
        if y < 150:
            c.setFont("Helvetica-Oblique", 8); c.drawRightString(W - 40, 40, f"Page {page_no} - continued")
            c.showPage(); page_no += 1
            c.setFont("Helvetica-Bold", 11); c.drawString(40, H - 50, f"{v['name']} - {doc.number} (continued)")
            y = table_head(H - 80); c.setFont("Helvetica", 9)
        if v["style"] == "modern" and i % 2:
            c.setFillColor(colors.HexColor("#f6f8f9")); c.rect(36, y - 4, W - 72, 14, fill=1, stroke=0); c.setFillColor(colors.black)
        qty = f"{ln.quantity:g}".replace(".", ",") if fmt == "eu" else f"{ln.quantity:g}"
        c.drawString(cols[0], y, ln.sku)
        c.drawString(cols[1], y, ln.description[:52])
        c.drawRightString(cols[2] + 40, y, qty)
        c.drawRightString(cols[3] + 55, y, money(ln.unit_price, fmt))
        c.drawRightString(cols[4], y, money(ln.amount, fmt))
        if v["style"] == "classic":
            c.setStrokeColor(colors.HexColor("#dddddd")); c.line(36, y - 5, W - 36, y - 5)
        y -= 15

    total = doc.total_override if doc.total_override is not None else doc.total
    rows = [("Subtotal" if fmt != "eu" else "Zwischensumme / Subtotal", doc.subtotal), (v["taxlabel"], doc.tax)]
    if doc.shipping:
        rows.append(("Shipping" if fmt != "eu" else "Versand / Shipping", doc.shipping))
    rows.append((f"TOTAL {cur}" if fmt != "eu" else f"GESAMT / TOTAL {cur}", total))
    y -= 10
    for j, (lab, val) in enumerate(rows):
        last = j == len(rows) - 1
        c.setFont("Helvetica-Bold" if last else "Helvetica", 11 if last else 9)
        c.drawRightString(W - 150, y, lab)
        c.drawRightString(W - 40, y, (SYMBOL[cur] + " " if last else "") + money(val, fmt))
        y -= 16 if last else 13
    c.setFont("Helvetica", 8)
    foot = {"us": "Please include the invoice number with your payment. Thank you for your business.",
            "uk": "Payment by BACS. Please quote the invoice number as reference.",
            "eu": "Zahlbar ohne Abzug innerhalb von 30 Tagen. / Payable within 30 days without deduction."}[fmt]
    c.drawString(40, 60, foot)
    if page_no > 1:
        c.setFont("Helvetica-Oblique", 8); c.drawRightString(W - 40, 40, f"Page {page_no} of {page_no}")
    c.save()
    return buf.getvalue()


def to_scan(pdf_bytes: bytes, seed: int) -> bytes:
    """Make a PDF look photocopied: rasterize, grayscale, tilt, blur, noise, JPEG artefacts."""
    r = random.Random(seed)
    pdf = pdfium.PdfDocument(pdf_bytes)
    pages = []
    for p in pdf:
        img = p.render(scale=150 / 72).to_pil().convert("L")
        img = img.rotate(r.uniform(-1.8, 1.8), expand=True, fillcolor=245)
        img = img.filter(ImageFilter.GaussianBlur(r.uniform(0.4, 0.8)))
        noise = Image.effect_noise(img.size, r.uniform(10, 18)).convert("L")
        img = Image.blend(img, noise, 0.06)
        jpg = io.BytesIO(); img.save(jpg, "JPEG", quality=r.randint(45, 60)); jpg.seek(0)
        pages.append(Image.open(jpg).convert("RGB"))
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    return out.getvalue()


# --------------------------------------------------------------------------------------------- the document set

def pick(vendor: str, n: int) -> list[Line]:
    items = rng.sample(CATALOG[vendor], k=min(n, len(CATALOG[vendor])))
    return [Line(s, d, float(rng.choice([2, 4, 5, 6, 10, 12, 20, 24, 40, 50])), p) for s, d, p in items]


def build() -> tuple[list[Doc], list[dict]]:
    base = date(2026, 10, 1)
    docs: list[Doc] = []
    pos: list[dict] = []
    po_seq = iter(range(1001, 1100))
    inv_seq = {k: rng.randint(1200, 8800) for k in VENDORS}

    def new_po(vendor: str, lines: list[Line]) -> str:
        po = f"PO-2026-{next(po_seq)}"
        pos.append({"po_number": po, "vendor_id": vendor, "currency": VENDORS[vendor]["cur"],
                    "lines": [{"sku": l.sku, "description": l.description, "quantity": l.quantity, "unit_price": l.unit_price} for l in lines]})
        return po

    def inv_no(vendor: str, prefix: str = "INV-") -> str:
        inv_seq[vendor] += rng.randint(3, 40)
        return f"{prefix}{inv_seq[vendor]}"

    def add(vendor, lines, *, po=True, offset=0, **kw) -> Doc:
        issued = base + timedelta(days=offset)
        po_no = new_po(vendor, [Line(l.sku, l.description, l.quantity, l.unit_price) for l in lines]) if po is True else po
        d = Doc(file="", vendor=vendor, number=kw.pop("number", None) or inv_no(vendor, kw.pop("prefix", "INV-")),
                issued=issued, due=kw.pop("due", issued + timedelta(days=30)), po=po_no, lines=lines, **kw)
        d.file = f"{len(docs) + 1:02d}_{vendor}_{d.number}.pdf".replace("/", "-")
        docs.append(d)
        return d

    # 1-12 clean invoices across every layout, currency and date format
    for i, vid in enumerate(["V001", "V002", "V003", "V004", "V005", "V006", "V008", "V009", "V010", "V001", "V002", "V005"]):
        add(vid, pick(vid, rng.randint(2, 4)), offset=i * 3, shipping=rng.choice([0, 0, 25.0, 48.5]))
    # 13 freight invoice (services, no tax), matches PO
    add("V007", [Line("OL-FTL", CATALOG["V007"][0][1], 1, 3150.00), Line("OL-FSC", CATALOG["V007"][2][1], 1, 212.40)], offset=6)
    # 14 partial delivery: invoiced fewer units than ordered (fine, but noted)
    full = pick("V009", 3); d = add("V009", [Line(l.sku, l.description, max(1, l.quantity // 2), l.unit_price) for l in full], po=new_po("V009", full), offset=9)
    d.expected_issues = ["partial_delivery"]
    # 15 quantity over PO
    ordered = pick("V001", 3); billed = [Line(l.sku, l.description, l.quantity, l.unit_price) for l in ordered]; billed[0].quantity += 10
    add("V001", billed, po=new_po("V001", ordered), offset=11, expected_issues=["qty_over_po"])
    # 16 unit price above PO
    ordered = pick("V006", 3); billed = [Line(l.sku, l.description, l.quantity, l.unit_price) for l in ordered]; billed[1].unit_price = round(billed[1].unit_price * 1.12, 2)
    add("V006", billed, po=new_po("V006", ordered), offset=12, expected_issues=["price_over_po"])
    # 17 printed total does not add up
    d = add("V003", pick("V003", 3), offset=13, expected_issues=["total_mismatch"]); d.total_override = round(d.total + 100.0, 2)
    # 18 duplicate of document 2 (same supplier, same invoice number, resent)
    first = docs[1]
    add(first.vendor, [Line(l.sku, l.description, l.quantity, l.unit_price) for l in first.lines], po=first.po, number=first.number,
        offset=15, shipping=first.shipping, expected_issues=["duplicate"])
    # 19 supplier not in the vendor list
    add("X999", [Line("QS-MISC", "General merchandise", 3, 450.0)], po=None, offset=16, terms="Due on receipt", expected_issues=["unknown_vendor", "missing_po"])
    # 20 no PO number on the invoice
    add("V010", pick("V010", 2), po=None, offset=17, expected_issues=["missing_po"])
    # 21 PO belongs to another supplier
    other_po = next(p for p in pos if p["vendor_id"] == "V002")["po_number"]
    add("V008", pick("V008", 2), po=other_po, offset=18, expected_issues=["po_vendor_mismatch"])
    # 22 credit note against document 5
    src = docs[4]
    cn = add(src.vendor, [Line(src.lines[0].sku, "Return: " + src.lines[0].description, -2, src.lines[0].unit_price)], po=src.po,
             prefix="CN-", offset=20, doc_type="credit_note", due=None, terms="Credit", note=src.number)
    cn.expected_issues = ["credit_note"]
    # 23 long invoice that runs over two pages
    many = [Line(f"NW-{k:03d}", f"Assorted fastener kit #{k}", float(rng.choice([5, 10, 20])), round(rng.uniform(3, 60), 2)) for k in range(1, 39)]
    add("V001", many, offset=21)
    # 24 due date before the invoice date
    add("V002", pick("V002", 2), offset=22, due=base + timedelta(days=10), expected_issues=["due_before_issue"])
    # 25-29 scanned copies (some clean, some with problems), including a two-page scan
    for idx in (0, 3, 4, 14, 22):
        s = docs[idx]
        lines = [Line(l.sku, l.description, l.quantity, l.unit_price) for l in s.lines]
        ordered = [Line(l.sku, l.description, l.quantity, l.unit_price) for l in lines]
        issues: list[str] = []
        if idx == 14:  # the scanned copy keeps the "billed more than ordered" problem
            ordered[0].quantity -= 10
            issues = ["qty_over_po"]
        d = Doc(file="", vendor=s.vendor, number=inv_no(s.vendor), issued=s.issued + timedelta(days=30),
                due=s.issued + timedelta(days=60), po=new_po(s.vendor, ordered), lines=lines,
                shipping=s.shipping, scan=True, expected_issues=issues)
        d.file = f"{len(docs) + 1:02d}_{d.vendor}_{d.number}_scan.pdf"
        docs.append(d)
    # 30 one more clean invoice
    add("V005", pick("V005", 3), offset=40)
    return docs, pos


def answer(doc: Doc) -> dict:
    v = doc.v
    printed_total = doc.total_override if doc.total_override is not None else doc.total
    return {
        "file": doc.file,
        "document_type": doc.doc_type,
        "vendor_name": v["name"],
        "vendor_tax_id": v["tid"] or None,
        "invoice_number": doc.number,
        "invoice_date": doc.issued.isoformat(),
        "due_date": doc.due.isoformat() if doc.due and doc.doc_type == "invoice" else None,
        "po_number": doc.po,
        "currency": v["cur"],
        "line_items": [{"sku": l.sku, "description": l.description, "quantity": l.quantity, "unit_price": l.unit_price, "amount": l.amount} for l in doc.lines],
        "subtotal": doc.subtotal,
        "tax_amount": doc.tax,
        "shipping_amount": doc.shipping,
        "total": printed_total,
        "is_scan": doc.scan,
        "expected_issues": doc.expected_issues,
    }


def main() -> None:
    ANSWERS.mkdir(parents=True, exist_ok=True)
    for old in list(SAMPLES.glob("*.pdf")) + list(ANSWERS.glob("*.json")):
        old.unlink()
    docs, pos = build()
    for i, d in enumerate(docs):
        pdf = render(d)
        (SAMPLES / d.file).write_bytes(to_scan(pdf, seed=i) if d.scan else pdf)
        (ANSWERS / (Path(d.file).stem + ".json")).write_text(json.dumps(answer(d), indent=2))
    (DATA / "purchase_orders.json").write_text(json.dumps(pos, indent=2))
    print(f"{len(docs)} documents ({sum(d.scan for d in docs)} scanned), {len(pos)} purchase orders")


if __name__ == "__main__":
    main()
