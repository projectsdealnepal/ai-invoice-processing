"""Pull invoice attachments from an email inbox (IMAP), e.g. a Gmail account with an app password.

    invoiceflow inbox --to incoming/   then   invoiceflow run incoming/
"""

from __future__ import annotations

import email
import imaplib
import os
import re
from email.header import decode_header
from pathlib import Path

ALLOWED = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}


def _filename(part) -> str | None:
    raw = part.get_filename()
    if not raw:
        return None
    text, enc = decode_header(raw)[0]
    name = text.decode(enc or "utf-8", "replace") if isinstance(text, bytes) else text
    return re.sub(r"[^\w.\- ]+", "_", name).strip() or None


def fetch_attachments(dest: Path, folder: str = "INBOX", mark_seen: bool = True) -> list[Path]:
    host = os.getenv("IMAP_HOST", "imap.gmail.com")
    user, password = os.getenv("IMAP_USER"), os.getenv("IMAP_PASSWORD")
    if not (user and password):
        raise RuntimeError("Set IMAP_USER and IMAP_PASSWORD in .env (for Gmail, use an app password).")
    dest.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    with imaplib.IMAP4_SSL(host) as imap:
        imap.login(user, password)
        imap.select(folder)
        _, ids = imap.search(None, "UNSEEN")
        for msg_id in ids[0].split():
            _, parts = imap.fetch(msg_id, "(RFC822)")
            msg = email.message_from_bytes(parts[0][1])
            for part in msg.walk():
                name = _filename(part)
                if not name or Path(name).suffix.lower() not in ALLOWED:
                    continue
                target = dest / name
                n = 1
                while target.exists():
                    target = dest / f"{Path(name).stem}_{n}{Path(name).suffix}"
                    n += 1
                target.write_bytes(part.get_payload(decode=True))
                saved.append(target)
            if mark_seen:
                imap.store(msg_id, "+FLAGS", "\\Seen")
    return saved
