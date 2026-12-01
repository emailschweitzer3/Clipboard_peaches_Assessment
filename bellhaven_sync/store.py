from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from .config import DB_PATH
from .match import fingerprint


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path=None) -> sqlite3.Connection:
    db_path = path or DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS proposals (
            fingerprint TEXT PRIMARY KEY,
            classification TEXT NOT NULL,
            subject_key TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            decided_at TEXT,
            reviewer_note TEXT,
            apply_log_json TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL,
            summary_json TEXT NOT NULL
        )
        """
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(proposals)")}
    if "reviewer_name" not in columns:
        conn.execute("ALTER TABLE proposals ADD COLUMN reviewer_name TEXT")
    return conn


def sync_proposals(conn: sqlite3.Connection, proposals: list[dict], summary: dict) -> dict:
    """Insert new rows. Never reopen an approved or rejected fingerprint."""
    now = _now()
    incoming = {fingerprint(proposal): proposal for proposal in proposals}
    existing = {
        row["fingerprint"]: row
        for row in conn.execute("SELECT fingerprint, status FROM proposals")
    }
    inserted = 0
    updated = 0
    skipped_decided = 0
    superseded = 0
    for fp, proposal in incoming.items():
        payload = json.dumps(proposal, sort_keys=True)
        row = existing.get(fp)
        if row is None:
            conn.execute(
                """
                INSERT INTO proposals (
                    fingerprint, classification, subject_key, title, status, payload_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)
                """,
                (fp, proposal["classification"], proposal["subject_key"], proposal["title"], payload, now, now),
            )
            inserted += 1
            continue
        if row["status"] in {"approved", "rejected"}:
            skipped_decided += 1
            continue
        conn.execute(
            """
            UPDATE proposals
               SET classification = ?, subject_key = ?, title = ?, payload_json = ?, updated_at = ?,
                   status = CASE WHEN status = 'superseded' THEN 'pending' ELSE status END
             WHERE fingerprint = ?
            """,
            (proposal["classification"], proposal["subject_key"], proposal["title"], payload, now, fp),
        )
        updated += 1
    for fp, row in existing.items():
        if fp in incoming:
            continue
        if row["status"] == "pending":
            conn.execute(
                "UPDATE proposals SET status = 'superseded', updated_at = ? WHERE fingerprint = ?",
                (now, fp),
            )
            superseded += 1
    conn.execute(
        "INSERT INTO runs (started_at, finished_at, summary_json) VALUES (?, ?, ?)",
        (summary.get("started_at", now), now, json.dumps(summary)),
    )
    conn.commit()
    return {
        "inserted": inserted,
        "updated": updated,
        "skipped_decided": skipped_decided,
        "superseded": superseded,
        "proposed": len(incoming),
    }


def list_proposals(conn: sqlite3.Connection, status: str = "", classification: str = "") -> list[dict]:
    sql = "SELECT * FROM proposals WHERE 1=1"
    args: list[str] = []
    if status:
        sql += " AND status = ?"
        args.append(status)
    if classification:
        sql += " AND classification = ?"
        args.append(classification)
    sql += " ORDER BY CASE classification WHEN 'chow' THEN 0 WHEN 'create' THEN 1 WHEN 'needs_fix' THEN 2 WHEN 'duplicate' THEN 3 WHEN 'divested' THEN 4 ELSE 5 END, title"
    rows = []
    for row in conn.execute(sql, args):
        item = dict(row)
        item["payload"] = json.loads(item["payload_json"])
        item["apply_log"] = json.loads(item["apply_log_json"]) if item["apply_log_json"] else []
        rows.append(item)
    return rows


def get_proposal(conn: sqlite3.Connection, fp: str) -> dict | None:
    row = conn.execute("SELECT * FROM proposals WHERE fingerprint = ?", (fp,)).fetchone()
    if row is None:
        return None
    item = dict(row)
    item["payload"] = json.loads(item["payload_json"])
    item["apply_log"] = json.loads(item["apply_log_json"]) if item["apply_log_json"] else []
    return item


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    tallies = {"pending": 0, "approved": 0, "rejected": 0, "error": 0, "superseded": 0}
    for row in conn.execute("SELECT status, COUNT(*) AS n FROM proposals GROUP BY status"):
        tallies[row["status"]] = row["n"]
    return tallies


def latest_run(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        return None
    item = dict(row)
    item["summary"] = json.loads(item["summary_json"])
    return item


def reopen(conn: sqlite3.Connection, fp: str, reviewer_name: str, note: str = "") -> bool:
    """Put a rejected proposal back in the queue. Approved writes are left alone."""
    row = get_proposal(conn, fp)
    if row is None or row["status"] != "rejected":
        return False
    log = list(row["apply_log"] or [])
    log.append(
        {
            "op": "void",
            "reviewer": reviewer_name,
            "note": note,
            "previous_reviewer": row.get("reviewer_name") or "",
            "previous_note": row.get("reviewer_note") or "",
        }
    )
    conn.execute(
        """
        UPDATE proposals
           SET status = 'pending', reviewer_name = '', reviewer_note = '', decided_at = NULL,
               updated_at = ?, apply_log_json = ?
         WHERE fingerprint = ? AND status = 'rejected'
        """,
        (_now(), json.dumps(log), fp),
    )
    conn.commit()
    return True


def decide(
    conn: sqlite3.Connection,
    fp: str,
    status: str,
    note: str,
    apply_log: list | None,
    reviewer_name: str = "",
) -> None:
    conn.execute(
        """
        UPDATE proposals
           SET status = ?, reviewer_note = ?, reviewer_name = ?, decided_at = ?, updated_at = ?, apply_log_json = ?
         WHERE fingerprint = ?
        """,
        (status, note, reviewer_name, _now(), _now(), json.dumps(apply_log or []), fp),
    )
    conn.commit()
