from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from llm_startup.models import utc_now


class SQLiteRunState:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _connection(self):
        conn = self._connect()
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init(self) -> None:
        with self._connection() as conn:
            self._create_schema(conn)

    @staticmethod
    def _create_schema(conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                status TEXT NOT NULL,
                request TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                metadata_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS run_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                type TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS approvals (
                approval_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                reason TEXT NOT NULL,
                requested_by TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                decided_at TEXT,
                decision_json TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS run_events_by_run ON run_events(run_id, id)")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS conversation_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                sender TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata_json TEXT NOT NULL
            )
            """
        )

    def create_run(
        self, run_id: str, project_id: str, request: str, metadata: dict[str, Any] | None = None
    ) -> None:
        now = utc_now()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO runs
                (run_id, project_id, status, request, created_at, updated_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, project_id, "running", request, now, now, json.dumps(metadata or {})),
            )

    def update_status(self, run_id: str, status: str, metadata: dict[str, Any] | None = None) -> None:
        with self._connection() as conn:
            current = conn.execute("SELECT metadata_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            merged = json.loads(current["metadata_json"]) if current else {}
            if metadata:
                merged.update(metadata)
            conn.execute(
                "UPDATE runs SET status = ?, updated_at = ?, metadata_json = ? WHERE run_id = ?",
                (status, utc_now(), json.dumps(merged), run_id),
            )

    def add_event(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO run_events (run_id, ts, type, payload_json) VALUES (?, ?, ?, ?)",
                (run_id, utc_now(), event_type, json.dumps(payload)),
            )

    def add_conversation_message(
        self,
        run_id: str,
        sender: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO conversation_messages
                (run_id, ts, sender, role, content, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, now, sender, role, content, json.dumps(metadata or {})),
            )
            message_id = cursor.lastrowid
            row = conn.execute(
                "SELECT * FROM conversation_messages WHERE id = ?",
                (message_id,),
            ).fetchone()
        if row is None:
            raise RuntimeError("conversation message was not stored")
        return self._row_to_conversation_message(row)

    def conversation(self, run_id: str) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM conversation_messages
                WHERE run_id = ?
                ORDER BY id ASC
                """,
                (run_id,),
            ).fetchall()
        return [self._row_to_conversation_message(row) for row in rows]

    def create_approval(
        self,
        approval_id: str,
        run_id: str,
        reason: str,
        requested_by: str,
        status: str = "pending",
    ) -> dict[str, Any]:
        now = utc_now()
        with self._connection() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO approvals
                (approval_id, run_id, reason, requested_by, status, created_at, decided_at, decision_json)
                VALUES (?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (approval_id, run_id, reason, requested_by, status, now, json.dumps({})),
            )
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ? AND run_id = ?",
                (approval_id, run_id),
            ).fetchone()
        if row is None:
            raise ValueError(f"approval not found after creation: {approval_id}")
        return self._row_to_approval(row)

    def list_approvals(self, run_id: str) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM approvals WHERE run_id = ? ORDER BY created_at ASC",
                (run_id,),
            ).fetchall()
        return [self._row_to_approval(row) for row in rows]

    def decide_approval(self, run_id: str, approval_id: str, approved: bool) -> dict[str, Any]:
        status = "approved" if approved else "rejected"
        decision = {"approved": approved}
        with self._connection() as conn:
            current = conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ? AND run_id = ?",
                (approval_id, run_id),
            ).fetchone()
            if current is None:
                raise KeyError(approval_id)
            if current["status"] == "pending":
                conn.execute(
                    """
                    UPDATE approvals
                    SET status = ?, decided_at = ?, decision_json = ?
                    WHERE approval_id = ? AND run_id = ?
                    """,
                    (status, utc_now(), json.dumps(decision), approval_id, run_id),
                )
                conn.execute(
                    "INSERT INTO run_events (run_id, ts, type, payload_json) VALUES (?, ?, ?, ?)",
                    (
                        run_id,
                        utc_now(),
                        "approval_decided",
                        json.dumps({"approval_id": approval_id, "approved": approved}),
                    ),
                )
            row = conn.execute(
                "SELECT * FROM approvals WHERE approval_id = ? AND run_id = ?",
                (approval_id, run_id),
            ).fetchone()
        if row is None:
            raise KeyError(approval_id)
        return self._row_to_approval(row)

    def list_runs(self) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute("SELECT * FROM runs ORDER BY created_at DESC").fetchall()
        return [self._row_to_run(row) for row in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return self._row_to_run(row) if row else None

    def delete_run(self, run_id: str) -> dict[str, Any]:
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                raise KeyError(run_id)
            run = self._row_to_run(row)
            conn.execute("DELETE FROM approvals WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM run_events WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM conversation_messages WHERE run_id = ?", (run_id,))
            conn.execute("DELETE FROM runs WHERE run_id = ?", (run_id,))
        return run

    def events(self, run_id: str, *, after_id: int = 0) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT id, ts, type, payload_json FROM run_events WHERE run_id = ? AND id > ? ORDER BY id ASC",
                (run_id, after_id),
            ).fetchall()
        return [
            {"id": row["id"], "ts": row["ts"], "type": row["type"], "payload": json.loads(row["payload_json"])}
            for row in rows
        ]

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "run_id": row["run_id"],
            "project_id": row["project_id"],
            "status": row["status"],
            "request": row["request"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "metadata": json.loads(row["metadata_json"]),
        }

    @staticmethod
    def _row_to_approval(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "approval_id": row["approval_id"],
            "run_id": row["run_id"],
            "reason": row["reason"],
            "requested_by": row["requested_by"],
            "status": row["status"],
            "created_at": row["created_at"],
            "decided_at": row["decided_at"],
            "decision": json.loads(row["decision_json"]),
        }

    @staticmethod
    def _row_to_conversation_message(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "message_id": int(row["id"]),
            "run_id": row["run_id"],
            "ts": row["ts"],
            "sender": row["sender"],
            "role": row["role"],
            "content": row["content"],
            "metadata": json.loads(row["metadata_json"]),
        }
