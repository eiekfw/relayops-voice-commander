"""
SQLite persistence for RelayOps incidents, audit logs, and generated postmortems.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DATA_DIR / "relayops.db"


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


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
                created_at TEXT NOT NULL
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
        cur = conn.execute(
            """
            INSERT INTO audit_log (incident_id, actor, action, status, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (incident_id, actor, action, status, detail, now),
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
            }
            for r in rows
        ]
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
