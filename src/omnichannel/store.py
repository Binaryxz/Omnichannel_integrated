"""Fila de ligações em SQLite. Uma linha por pedido de ligação de uma conversa.

Estados: queued (na fila, inclusive aguardando horário ou nova tentativa) → calling (em ligação)
→ done | no_answer | failed | blocked | dry_run | cancelled.
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ACTIVE = ("queued", "calling")

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile TEXT NOT NULL,
    account_id INTEGER NOT NULL,
    conversation_id INTEGER NOT NULL,
    phone TEXT,
    reason TEXT,
    source TEXT,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    started_at TEXT,
    provider_call_id TEXT,
    last_error TEXT,
    permission_requested_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS calls_status ON calls(status, next_attempt_at);
CREATE INDEX IF NOT EXISTS calls_conv ON calls(account_id, conversation_id);
CREATE INDEX IF NOT EXISTS calls_provider ON calls(provider_call_id);
"""


def now_iso(dt: datetime | None = None) -> str:
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(calls)")}
        if "permission_requested_at" not in cols:     # banco criado por versão anterior
            self.conn.execute("ALTER TABLE calls ADD COLUMN permission_requested_at TEXT")
        self.lock = threading.RLock()

    def active_for(self, account_id: int, conversation_id: int) -> sqlite3.Row | None:
        return self.conn.execute(
            f"SELECT * FROM calls WHERE account_id=? AND conversation_id=? AND status IN {ACTIVE} "
            "ORDER BY id DESC LIMIT 1", (account_id, conversation_id)).fetchone()

    def enqueue(self, *, profile: str, account_id: int, conversation_id: int, reason: str,
                source: str, when: datetime | None = None) -> tuple[sqlite3.Row, bool]:
        """Devolve (linha, criada). Não duplica: se já existe pedido ativo, devolve o existente."""
        with self.lock:
            existing = self.active_for(account_id, conversation_id)
            if existing is not None:
                return existing, False
            ts = now_iso()
            cur = self.conn.execute(
                "INSERT INTO calls (profile, account_id, conversation_id, reason, source, status, "
                "next_attempt_at, created_at, updated_at) VALUES (?,?,?,?,?,'queued',?,?,?)",
                (profile, account_id, conversation_id, reason, source, now_iso(when), ts, ts))
            self.conn.commit()
            return self.get(cur.lastrowid), True

    def restore(self, *, profile: str, account_id: int, conversation_id: int, status: str, attempts: int,
                provider_call_id: str | None = None, started_at: str | None = None,
                next_attempt_at: str | None = None) -> int:
        """Recria uma linha a partir do estado salvo na conversa do Chatwoot."""
        ts = now_iso()
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO calls (profile, account_id, conversation_id, reason, source, status, attempts, "
                "provider_call_id, started_at, next_attempt_at, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (profile, account_id, conversation_id, "retomada pela rodada", "rodada", status, attempts,
                 provider_call_id, started_at, next_attempt_at, ts, ts))
            self.conn.commit()
            return cur.lastrowid

    def get(self, call_id: int) -> sqlite3.Row:
        return self.conn.execute("SELECT * FROM calls WHERE id=?", (call_id,)).fetchone()

    def by_provider_id(self, provider_call_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM calls WHERE provider_call_id=? ORDER BY id DESC LIMIT 1",
                                 (provider_call_id,)).fetchone()

    def update(self, call_id: int, **fields: Any) -> None:
        fields["updated_at"] = now_iso()
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.lock:
            self.conn.execute(f"UPDATE calls SET {cols} WHERE id=?", (*fields.values(), call_id))
            self.conn.commit()

    def due(self, now: datetime | None = None) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM calls WHERE status='queued' AND next_attempt_at<=? ORDER BY next_attempt_at, id",
            (now_iso(now),)).fetchall()

    def make_due(self, phone: str, now: datetime | None = None) -> int:
        with self.lock:
            cur = self.conn.execute("UPDATE calls SET next_attempt_at=?, updated_at=? "
                                    "WHERE status='queued' AND phone=?", (now_iso(now), now_iso(), phone))
            self.conn.commit()
            return cur.rowcount

    def calling(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM calls WHERE status='calling'").fetchall()

    def count_calling(self, profile: str) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM calls WHERE status='calling' AND profile=?",
                                 (profile,)).fetchone()[0]

    def recent(self, limit: int = 50) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM calls ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
