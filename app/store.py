"""
SQLite persistence for RelayOps incidents, cryptographic SHA-256 audit hash chain,
and generated SRE postmortems.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "relayops.db"
GENESIS_HASH = "0" * 64


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _compute_entry_hash(
    prev_hash: str,
    incident_id: str,
    actor: str,
    action: str,
    status: str,
    detail: str,
    created_at: str,
) -> str:
    payload = f"{prev_hash}|{incident_id}|{actor}|{action}|{status}|{detail}|{created_at}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def init_db() -> None:
    conn = _connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS incident_state (
                id TEXT PRIMARY KEY,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL,
                prev_hash TEXT NOT NULL DEFAULT '',
                entry_hash TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS postmortems (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL,
                title TEXT NOT NULL,
                summary TEXT NOT NULL,
                root_cause TEXT NOT NULL,
                resolution TEXT NOT NULL,
                mttr_seconds INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        # Safe online migration for existing pre-v2 SQLite databases
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(audit_log)").fetchall()}
        if "prev_hash" not in cols:
            conn.execute("ALTER TABLE audit_log ADD COLUMN prev_hash TEXT NOT NULL DEFAULT ''")
        if "entry_hash" not in cols:
            conn.execute("ALTER TABLE audit_log ADD COLUMN entry_hash TEXT NOT NULL DEFAULT ''")

        # Backfill any legacy unsigned rows deterministically so the chain is 100% verifiable
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()
        prev = GENESIS_HASH
        dirty = False
        for r in rows:
            if not r["entry_hash"]:
                eh = _compute_entry_hash(
                    prev,
                    r["incident_id"],
                    r["actor"],
                    r["action"],
                    r["status"],
                    r["detail"],
                    r["created_at"],
                )
                conn.execute(
                    "UPDATE audit_log SET prev_hash = ?, entry_hash = ? WHERE id = ?",
                    (prev, eh, r["id"]),
                )
                prev = eh
                dirty = True
            else:
                prev = r["entry_hash"]
        if dirty:
            conn.commit()
        else:
            conn.commit()
    finally:
        conn.close()


def save_state(key: str, state: dict[str, Any]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    state["updatedAt"] = now
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO incident_state (id, state_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET state_json = excluded.state_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(state), now),
        )
        conn.commit()
    finally:
        conn.close()


def load_state(key: str) -> dict[str, Any] | None:
    conn = _connect()
    try:
        row = conn.execute("SELECT state_json FROM incident_state WHERE id = ?", (key,)).fetchone()
        return json.loads(row["state_json"]) if row else None
    finally:
        conn.close()


def add_audit_entry(incident_id: str, actor: str, action: str, status: str, detail: str) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    try:
        last = conn.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = last["entry_hash"] if last and last["entry_hash"] else GENESIS_HASH
        entry_hash = _compute_entry_hash(prev_hash, incident_id, actor, action, status, detail, now)
        cur = conn.execute(
            """
            INSERT INTO audit_log (incident_id, actor, action, status, detail, created_at, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (incident_id, actor, action, status, detail, now, prev_hash, entry_hash),
        )
        conn.commit()
        return {
            "id": cur.lastrowid,
            "incidentId": incident_id,
            "actor": actor,
            "action": action,
            "status": status,
            "detail": detail,
            "createdAt": now,
            "prevHash": prev_hash,
            "entryHash": entry_hash,
            "shortHash": entry_hash[:10],
        }
    finally:
        conn.close()


def list_audit_entries(limit: int = 25) -> list[dict[str, Any]]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [
            {
                "id": r["id"],
                "incidentId": r["incident_id"],
                "actor": r["actor"],
                "action": r["action"],
                "status": r["status"],
                "detail": r["detail"],
                "createdAt": r["created_at"],
                "prevHash": r["prev_hash"],
                "entryHash": r["entry_hash"],
                "shortHash": (r["entry_hash"] or "")[:10],
            }
            for r in rows
        ]
    finally:
        conn.close()


def verify_audit_chain() -> dict[str, Any]:
    """Cryptographically verifies every row in audit_log against its SHA-256 prev_hash link."""
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id ASC").fetchall()
        expected_prev = GENESIS_HASH
        checked = 0
        latest_hash = GENESIS_HASH
        for r in rows:
            recomputed = _compute_entry_hash(
                expected_prev,
                r["incident_id"],
                r["actor"],
                r["action"],
                r["status"],
                r["detail"],
                r["created_at"],
            )
            if r["prev_hash"] != expected_prev or r["entry_hash"] != recomputed:
                return {
                    "valid": False,
                    "checkedEntries": checked,
                    "totalEntries": len(rows),
                    "brokenId": r["id"],
                    "algorithm": "SHA-256",
                    "latestHash": latest_hash[:12],
                }
            expected_prev = recomputed
            latest_hash = recomputed
            checked += 1

        return {
            "valid": True,
            "checkedEntries": checked,
            "totalEntries": len(rows),
            "algorithm": "SHA-256",
            "latestHash": latest_hash[:12],
        }
    finally:
        conn.close()


def save_postmortem(
    incident_id: str,
    title: str,
    summary: str,
    root_cause: str,
    resolution: str,
    mttr_seconds: int,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO postmortems (incident_id, title, summary, root_cause, resolution, mttr_seconds, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (incident_id, title, summary, root_cause, resolution, mttr_seconds, now),
        )
        conn.commit()
        return {
            "id": cur.lastrowid,
            "incidentId": incident_id,
            "title": title,
            "summary": summary,
            "rootCause": root_cause,
            "resolution": resolution,
            "mttrSeconds": mttr_seconds,
            "createdAt": now,
        }
    finally:
        conn.close()


def list_postmortems(limit: int = 10) -> list[dict[str, Any]]:
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM postmortems ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [
            {
                "id": r["id"],
                "incidentId": r["incident_id"],
                "title": r["title"],
                "summary": r["summary"],
                "rootCause": r["root_cause"],
                "resolution": r["resolution"],
                "mttrSeconds": r["mttr_seconds"],
                "createdAt": r["created_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()
