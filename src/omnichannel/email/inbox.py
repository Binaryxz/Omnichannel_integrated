"""Leitura das caixas de prospecção por IMAP: bounces e respostas voltam por e-mail, não por webhook.

- Aviso de não entrega (DSN, MAILER-DAEMON, X-Failed-Recipients) → bounce: suprime o endereço e
  conta para a pausa automática do perfil.
- Resposta a um e-mail nosso (In-Reply-To/References) → o contato respondeu: nada mais automático sai
  para ele, e a resposta vai para a conversa do Chatwoot. Pedido de "remover/descadastrar" → descadastro.
- Resposta automática (férias, "fora do escritório") é ignorada.

Só lê (BODY.PEEK): não marca nada como lido, quem usa a caixa continua vendo tudo.
"""
from __future__ import annotations

import email
import imaplib
import logging
import re
from dataclasses import dataclass
from email.message import Message
from email.policy import default as default_policy

log = logging.getLogger("omnichannel.email.inbox")

ID_RE = re.compile(r"<[^<>\s]+@[^<>\s]+>")
ADDR_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
OPT_OUT_RE = re.compile(r"\b(descadastr\w*|remov\w+ (meu|o meu|meus|da lista|daqui)|n[ãa]o (quero|tenho interesse)|"
                        r"pare de (me )?(mandar|enviar)|unsubscribe|remove me|not interested|stop (emailing|sending))\b",
                        re.IGNORECASE)
AUTO_SUBJECT_RE = re.compile(r"(out of office|fora do escrit[óo]rio|aus[êe]ncia|f[ée]rias|automatic reply|"
                             r"resposta autom[áa]tica|auto[- ]?reply)", re.IGNORECASE)


@dataclass(frozen=True)
class InboxServer:
    address: str
    host: str
    port: int
    username: str
    password: str


@dataclass(frozen=True)
class Bounce:
    recipient: str
    message_id: str
    detail: str


@dataclass(frozen=True)
class Reply:
    from_email: str
    message_ids: tuple[str, ...]
    text: str
    opt_out: bool


def _text(msg: Message) -> str:
    try:
        part = msg.get_body(preferencelist=("plain", "html")) if hasattr(msg, "get_body") else None
        body = part.get_content() if part is not None else ""
    except Exception:
        body = ""
    if not body and not msg.is_multipart():
        try:
            body = msg.get_content()
        except Exception:
            body = str(msg.get_payload())
    body = re.sub(r"<[^>]+>", " ", str(body))
    # corta o histórico citado ("Em ... escreveu:", linhas com ">")
    lines = []
    for line in body.splitlines():
        if line.strip().startswith(">") or re.match(r"^\s*(em|on) .+(escreveu|wrote):\s*$", line, re.IGNORECASE):
            break
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse_bounce(msg: Message) -> Bounce | None:
    sender = str(msg.get("From", "")).lower()
    subject = str(msg.get("Subject", "")).lower()
    is_report = msg.get_content_type() == "multipart/report"
    looks = is_report or "mailer-daemon" in sender or "postmaster" in sender or msg.get("X-Failed-Recipients") \
        or any(k in subject for k in ("undeliver", "delivery status notification", "não entregue",
                                      "returned mail", "delivery failure", "falha na entrega"))
    if not looks:
        return None
    raw = msg.as_string()
    recipient = ""
    if msg.get("X-Failed-Recipients"):
        recipient = str(msg["X-Failed-Recipients"]).split(",")[0].strip()
    m = re.search(r"Final-Recipient:\s*rfc822;\s*<?([^\s>]+)>?", raw, re.IGNORECASE)
    recipient = recipient or (m.group(1) if m else "")
    status = re.search(r"Status:\s*([245]\.\d+\.\d+)", raw, re.IGNORECASE)
    if status and not status.group(1).startswith("5"):
        return None  # atraso (4.x.x) ou entregue (2.x.x): não é bounce definitivo
    own = str(msg.get("Message-ID", "")).strip()
    headers = [i for i in re.findall(r"^Message-ID:\s*(<[^>]+>)", raw, re.IGNORECASE | re.MULTILINE) if i != own]
    ids = [i for i in ID_RE.findall(raw) if i != own]
    message_id = headers[0] if headers else (ids[-1] if ids else "")
    if not recipient and not message_id:
        return None
    detail = (status.group(1) + " " if status else "") + (re.search(r"Diagnostic-Code:\s*(.+)", raw, re.IGNORECASE)
                                                          or re.search(r"(5\d\d[ -].{0,120})", raw) or [""])[0][:200]
    return Bounce(recipient=recipient.lower(), message_id=message_id, detail=detail.strip())


def parse_reply(msg: Message) -> Reply | None:
    refs = " ".join(str(msg.get(h, "")) for h in ("In-Reply-To", "References"))
    ids = tuple(ID_RE.findall(refs))
    if not ids:
        return None
    if str(msg.get("Auto-Submitted", "no")).lower() not in ("", "no") or AUTO_SUBJECT_RE.search(str(msg.get("Subject", ""))) \
            or msg.get("X-Autoreply") or str(msg.get("Precedence", "")).lower() in ("auto_reply", "bulk", "junk"):
        return None
    found = ADDR_RE.findall(str(msg.get("Reply-To") or msg.get("From") or ""))
    text = _text(msg)
    return Reply(from_email=(found[0] if found else "").lower(), message_ids=ids, text=text[:3000],
                 opt_out=bool(OPT_OUT_RE.search(text[:600]) or OPT_OUT_RE.search(str(msg.get("Subject", "")))))


def fetch_new(server: InboxServer, last_uid: str | None, limit: int = 200) -> tuple[list[Message], str]:
    """Mensagens novas desde o último UID visto. Devolve (mensagens, novo marcador "uidvalidity:uid")."""
    conn = imaplib.IMAP4_SSL(server.host, server.port, timeout=30)
    try:
        conn.login(server.username, server.password)
        conn.select("INBOX", readonly=True)
        validity = (conn.response("UIDVALIDITY")[1] or [b"0"])[0]
        validity = validity.decode() if isinstance(validity, bytes) else str(validity)
        start = 1
        if last_uid and last_uid.split(":")[0] == validity:
            start = int(last_uid.split(":")[1]) + 1
        _typ, data = conn.uid("search", None, f"UID {start}:*")
        uids = [int(u) for u in (data[0] or b"").split() if int(u) >= start][-limit:]
        if not last_uid:  # primeira leitura: só marca onde está, não reprocessa a caixa inteira
            return [], f"{validity}:{max(uids) if uids else 0}"
        out = []
        for uid in uids:
            _typ, parts = conn.uid("fetch", str(uid), "(BODY.PEEK[])")
            raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
            if raw:
                out.append(email.message_from_bytes(raw, policy=default_policy))
        return out, f"{validity}:{max(uids) if uids else start - 1}"
    finally:
        try:
            conn.logout()
        except Exception:
            pass
