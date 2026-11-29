"""Fila de e-mails, lista de supressão e eventos, no mesmo SQLite das ligações.

Estados de um e-mail: queued → sent | dry_run | blocked | failed; depois do envio, eventos do
provedor podem mudar para bounced | complained | unsubscribed.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from ..store import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS email_campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile TEXT NOT NULL,
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    brief TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(profile, name)
);
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL,
    profile TEXT NOT NULL,
    email TEXT NOT NULL,
    name TEXT,
    account_id INTEGER,
    conversation_id INTEGER,
    context TEXT,
    status TEXT NOT NULL,
    sender TEXT,
    transport TEXT,
    subject TEXT,
    body TEXT,
    content_source TEXT,
    message_id TEXT,
    provider_id TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    last_error TEXT,
    sent_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(campaign_id, email)
);
CREATE INDEX IF NOT EXISTS emails_due ON emails(status, next_attempt_at);
CREATE INDEX IF NOT EXISTS emails_addr ON emails(email);
CREATE INDEX IF NOT EXISTS emails_msg ON emails(message_id);
CREATE INDEX IF NOT EXISTS emails_provider ON emails(provider_id);
CREATE INDEX IF NOT EXISTS emails_sender ON emails(sender, sent_at);
CREATE TABLE IF NOT EXISTS email_suppressions (
    email TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    source TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_id INTEGER,
    email TEXT,
    event TEXT NOT NULL,
    detail TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_verifications (
    email TEXT PRIMARY KEY,
    result TEXT NOT NULL,
    checked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

SENT_STATES = ("sent", "bounced", "complained", "unsubscribed")


class EmailStore:
    def __init__(self, conn: sqlite3.Connection, lock: threading.RLock | None = None):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.lock = lock or threading.RLock()

    def _exec(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur

    # ---- campanhas e fila ----------------------------------------------------------------
    def campaign(self, profile: str, name: str, source: str, brief: str = "") -> sqlite3.Row:
        with self.lock:
            self.conn.execute("INSERT OR IGNORE INTO email_campaigns (profile, name, source, brief, created_at) "
                              "VALUES (?,?,?,?,?)", (profile, name, source, brief, now_iso()))
            self.conn.commit()
        return self.conn.execute("SELECT * FROM email_campaigns WHERE profile=? AND name=?",
                                 (profile, name)).fetchone()

    def get_campaign(self, campaign_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM email_campaigns WHERE id=?", (campaign_id,)).fetchone()

    def enqueue(self, *, campaign_id: int, profile: str, email: str, name: str = "", account_id: int | None = None,
                conversation_id: int | None = None, context: dict[str, Any] | None = None,
                when: datetime | None = None) -> bool:
        """True se entrou na fila; False se este endereço já está nesta campanha."""
        ts = now_iso()
        cur = self._exec(
            "INSERT OR IGNORE INTO emails (campaign_id, profile, email, name, account_id, conversation_id, context, "
            "status, next_attempt_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,'queued',?,?,?)",
            (campaign_id, profile, email.lower(), name, account_id, conversation_id,
             json.dumps(context or {}, ensure_ascii=False), now_iso(when), ts, ts))
        return cur.rowcount == 1

    def get(self, email_id: int) -> sqlite3.Row:
        return self.conn.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone()

    def update(self, email_id: int, **fields: Any) -> None:
        fields["updated_at"] = now_iso()
        cols = ", ".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE emails SET {cols} WHERE id=?", (*fields.values(), email_id))

    def due(self, now: datetime, limit: int = 200) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM emails WHERE status='queued' AND next_attempt_at<=? "
                                 "ORDER BY next_attempt_at, id LIMIT ?", (now_iso(now), limit)).fetchall()

    def by_message(self, ref: str) -> sqlite3.Row | None:
        ref = ref.strip()
        variants = {ref, ref.strip("<>"), f"<{ref.strip('<>')}>"}
        marks = ",".join("?" * len(variants))
        return self.conn.execute(f"SELECT * FROM emails WHERE message_id IN ({marks}) OR provider_id IN ({marks}) "
                                 "ORDER BY id DESC LIMIT 1", (*variants, *variants)).fetchone()

    def last_sent_to(self, email: str) -> sqlite3.Row | None:
        return self.conn.execute(f"SELECT * FROM emails WHERE email=? AND status IN {SENT_STATES} "
                                 "ORDER BY sent_at DESC LIMIT 1", (email.lower(),)).fetchone()

    def recent(self, limit: int = 50, campaign_id: int | None = None) -> list[sqlite3.Row]:
        if campaign_id:
            return self.conn.execute("SELECT * FROM emails WHERE campaign_id=? ORDER BY id DESC LIMIT ?",
                                     (campaign_id, limit)).fetchall()
        return self.conn.execute("SELECT * FROM emails ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def summary(self, campaign_id: int | None = None) -> dict[str, int]:
        where, args = ("WHERE campaign_id=?", (campaign_id,)) if campaign_id else ("", ())
        rows = self.conn.execute(f"SELECT status, COUNT(*) n FROM emails {where} GROUP BY status", args).fetchall()
        return {r["status"]: r["n"] for r in rows}

    def report(self, group: str = "campaign", campaign_id: int | None = None) -> list[dict[str, Any]]:
        """Retorno por campanha ou por remetente: enviados, respostas, bounces, reclamações, descadastros."""
        key = {"campaign": "c.name", "sender": "e.sender", "day": "substr(e.sent_at, 1, 10)"}[group]
        where, args = ("WHERE e.campaign_id=?", (campaign_id,)) if campaign_id else ("", ())
        rows = self.conn.execute(f"""
            SELECT {key} AS grupo,
                   SUM(e.status IN {SENT_STATES}) AS enviados,
                   SUM(EXISTS(SELECT 1 FROM email_events v WHERE v.email_id=e.id AND v.event='replied')) AS respostas,
                   SUM(e.status='bounced') AS bounces,
                   SUM(e.status='complained') AS reclamacoes,
                   SUM(e.status='unsubscribed') AS descadastros,
                   SUM(e.status='blocked') AS bloqueados,
                   SUM(e.status='queued') AS na_fila,
                   SUM(e.status='dry_run') AS simulados
            FROM emails e JOIN email_campaigns c ON c.id=e.campaign_id {where}
            GROUP BY grupo ORDER BY grupo""", args).fetchall()
        out = []
        for r in rows:
            d = {k: (r[k] or 0) for k in r.keys()}
            d["grupo"] = r["grupo"] or "-"
            sent = d["enviados"] or 0
            for k, label in (("respostas", "taxa_resposta"), ("bounces", "taxa_bounce"),
                             ("reclamacoes", "taxa_reclamacao")):
                d[label] = round(100 * d[k] / sent, 2) if sent else 0.0
            out.append(d)
        return out

    # ---- contagens para limites e reputação ---------------------------------------------------
    def sent_since(self, sender: str, since: datetime) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM emails WHERE sender=? AND status IN {SENT_STATES} "
                                 "AND sent_at>=?", (sender, now_iso(since))).fetchone()[0]

    def sent_since_domain(self, domain: str, since: datetime) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM emails WHERE sender LIKE ? AND status IN {SENT_STATES} "
                                 "AND sent_at>=?", (f"%@{domain.lower()}", now_iso(since))).fetchone()[0]

    def first_send_domain(self, domain: str) -> datetime | None:
        row = self.conn.execute(f"SELECT MIN(sent_at) FROM emails WHERE sender LIKE ? AND status IN {SENT_STATES}",
                                (f"%@{domain.lower()}",)).fetchone()[0]
        return datetime.fromisoformat(row) if row else None

    def verification(self, email: str, since: datetime) -> str | None:
        row = self.conn.execute("SELECT result FROM email_verifications WHERE email=? AND checked_at>=?",
                                (email.lower(), now_iso(since))).fetchone()
        return row[0] if row else None

    def save_verification(self, email: str, result: str) -> None:
        self._exec("INSERT INTO email_verifications (email, result, checked_at) VALUES (?,?,?) "
                   "ON CONFLICT(email) DO UPDATE SET result=excluded.result, checked_at=excluded.checked_at",
                   (email.lower(), result, now_iso()))

    def last_send_at(self, sender: str) -> datetime | None:
        row = self.conn.execute(f"SELECT MAX(sent_at) FROM emails WHERE sender=? AND status IN {SENT_STATES}",
                                (sender,)).fetchone()[0]
        return datetime.fromisoformat(row) if row else None

    def first_send_at(self, sender: str) -> datetime | None:
        row = self.conn.execute(f"SELECT MIN(sent_at) FROM emails WHERE sender=? AND status IN {SENT_STATES}",
                                (sender,)).fetchone()[0]
        return datetime.fromisoformat(row) if row else None

    def sent_to_contact_since(self, email: str, since: datetime) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM emails WHERE email=? AND status IN {SENT_STATES} "
                                 "AND sent_at>=?", (email.lower(), now_iso(since))).fetchone()[0]

    def rates(self, profile: str, since: datetime) -> tuple[int, int, int]:
        """(enviados, bounces, reclamações) do perfil desde `since`."""
        row = self.conn.execute(
            f"SELECT COUNT(*), SUM(status='bounced'), SUM(status='complained') FROM emails "
            f"WHERE profile=? AND status IN {SENT_STATES} AND sent_at>=?", (profile, now_iso(since))).fetchone()
        return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)

    # ---- supressão, eventos e estado -------------------------------------------------------------
    def suppressed(self, email: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM email_suppressions WHERE email=?", (email.lower(),)).fetchone()

    def suppress(self, email: str, reason: str, source: str = "") -> None:
        self._exec("INSERT OR IGNORE INTO email_suppressions (email, reason, source, created_at) VALUES (?,?,?,?)",
                   (email.lower(), reason, source, now_iso()))

    def event(self, email_id: int | None, email: str, event: str, detail: str = "") -> None:
        self._exec("INSERT INTO email_events (email_id, email, event, detail, created_at) VALUES (?,?,?,?,?)",
                   (email_id, email.lower(), event, detail[:1000], now_iso()))

    def get_state(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM email_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_state(self, key: str, value: str | None) -> None:
        if value is None:
            self._exec("DELETE FROM email_state WHERE key=?", (key,))
        else:
            self._exec("INSERT INTO email_state (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=?",
                       (key, value, value))


def day_start(now: datetime, tz) -> datetime:
    local = now.astimezone(tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def hours_ago(now: datetime, hours: float) -> datetime:
    return now - timedelta(hours=hours)
