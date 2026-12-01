# 2-minute demo video script

Setup: `.env` with your Anthropic key, `rm data/invoiceflow.db`, terminal on the left, browser on the right.

| Time | On screen | Say / do |
|---|---|---|
| 0:00–0:12 | The `samples/` folder full of PDFs | "Every month this company gets hundreds of supplier invoices like these, in different layouts, currencies and scan quality. Someone types each one into QuickBooks." |
| 0:12–0:35 | Terminal: `invoiceflow run samples/` | "Claude reads all thirty, every line item, and checks each one against the supplier list and the purchase orders." Point at the summary line. |
| 0:35–0:55 | Review screen, queue at the top | "Seventeen clean invoices go straight through. The others are held, each with the reason: billed more than ordered, a price increase, a total that doesn't add up, a duplicate." |
| 0:55–1:20 | Open the scanned Helix invoice (#27) | "This is a blurry photocopy. Claude flagged the total as hard to read, and the arithmetic check caught the misread. I fix it here, every check re-runs, and it's ready." |
| 1:20–1:35 | Open #15, click Approve | "Approving an invoice with an error needs a written reason, and everything is logged." Show the error, add a note, approve anyway. |
| 1:35–1:50 | Sidebar: Post to QuickBooks, then the QuickBooks sandbox bill list | "Approved invoices post to QuickBooks as bills, with the supplier, lines, tax and PO reference." |
| 1:50–2:00 | README | "I build document automation like this for invoices, purchase orders and claims. Link in my profile." |
