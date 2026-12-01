"""SQLite storage: one row per received document, its extraction, issues and review/export history."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id            INTEGER PRIMARY KEY,
    file_name     TEXT NOT NULL,
    file_path     TEXT NOT NULL,
    sha256        TEXT NOT NULL UNIQUE,
    status        TEXT NOT NULL,
    vendor_id     TEXT,
    vendor_key    TEXT,
    invoice_key   TEXT,
    extracted     TEXT NOT NULL,
    corrected     TEXT,
    issues        TEXT NOT NULL,
    extractor     TEXT NOT NULL,
    usage         TEXT,
    created_at    TEXT NOT NULL,
    reviewed_at   TEXT,
    review_note   TEXT,
    exported_at   TEXT,
    export_ref    TEXT
);
CREATE INDEX IF NOT EXISTS idx_dup ON documents(vendor_key, invoice_key);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id),
    at          TEXT NOT NULL,
    action      TEXT NOT NULL,
    detail      TEXT
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ------------------------------------------------------------------ reads
    def by_sha(self, sha: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM documents WHERE sha256 = ?", (sha,)).fetchone()
        return self._row(row)

    def get(self, doc_id: int) -> dict | None:
        return self._row(self.conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone())

    def list(self, status: str | None = None) -> list[dict]:
        sql = "SELECT * FROM documents" + (" WHERE status = ?" if status else "") + " ORDER BY id"
        return [self._row(r) for r in self.conn.execute(sql, (status,) if status else ())]

    def find_duplicate(self, vendor_key: str, invoice_key: str, exclude_id: int | None = None) -> int | None:
        row = self.conn.execute(
            "SELECT id FROM documents WHERE vendor_key = ? AND invoice_key = ? AND status NOT IN ('rejected', 'duplicate') "
            "AND id != ? ORDER BY id LIMIT 1", (vendor_key, invoice_key, exclude_id or -1)).fetchone()
        return row["id"] if row else None

    def events(self, doc_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM events WHERE document_id = ? ORDER BY id", (doc_id,))]

    # ----------------------------------------------------------------- writes
    def insert(self, **cols: Any) -> int:
        cols = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in cols.items()}
        cols.setdefault("created_at", now())
        keys = ", ".join(cols)
        cur = self.conn.execute(f"INSERT INTO documents ({keys}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
        self.conn.commit()
        self.log(cur.lastrowid, "received", cols.get("file_name"))
        return cur.lastrowid

    def update(self, doc_id: int, **cols: Any) -> None:
        cols = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in cols.items()}
        sets = ", ".join(f"{k} = ?" for k in cols)
        self.conn.execute(f"UPDATE documents SET {sets} WHERE id = ?", (*cols.values(), doc_id))
        self.conn.commit()

    def log(self, doc_id: int, action: str, detail: str | None = None) -> None:
        self.conn.execute("INSERT INTO events (document_id, at, action, detail) VALUES (?,?,?,?)", (doc_id, now(), action, detail))
        self.conn.commit()

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        d = dict(row)
        for k in ("extracted", "corrected", "issues", "usage"):
            if d.get(k):
                d[k] = json.loads(d[k])
        d["data"] = d.get("corrected") or d["extracted"]  # what reviewers and exports work with
        return d
