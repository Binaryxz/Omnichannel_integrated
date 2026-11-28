"""Por onde o e-mail sai. Cada remetente aponta para um transporte; não há dependência de um só.

- SmtpTransport: qualquer SMTP. Uso atual: caixas de prospecção do Infraforge (uma por remetente,
  em `EMAIL_MAILBOXES_FILE`). Também serve para MTA próprio ou caixa postal comum.
- BrevoTransport: API transacional do Brevo (só públicos com consentimento/opt-in).
"""
from __future__ import annotations

import smtplib
import ssl
from dataclasses import dataclass
from typing import Protocol

import httpx

from .config import EmailSettings, SmtpServer
from .message import OutgoingEmail


class TransportError(RuntimeError):
    """kind: "recipient" (endereço não existe: suprimir), "sender" (a caixa que envia está no limite,
    restrita ou com senha errada: ela descansa e outra assume) ou "temporary" (tentar de novo)."""

    def __init__(self, message: str, permanent: bool = False, kind: str | None = None):
        super().__init__(message)
        self.kind = kind or ("recipient" if permanent else "temporary")

    @property
    def permanent(self) -> bool:
        return self.kind == "recipient"


# Textos que indicam problema da CAIXA QUE ENVIA (limite, bloqueio, política), não do destinatário.
# Zoho, Microsoft, Google e servidores de prospecção usam 550/554 para os dois casos.
SENDER_HINTS = (
    "limit", "quota", "rate", "too many", "exceeded", "unusual", "suspicious", "suspended", "blocked",
    "disabled", "policy", "spam", "reputation", "authentication", "auth", "not allowed to send", "relay",
    "sender address rejected", "throttl", "try again later", "temporarily",
)
RECIPIENT_HINTS = (
    "5.1.1", "5.1.0", "5.1.10", "user unknown", "unknown user", "no such user", "does not exist",
    "doesn't exist", "mailbox unavailable", "mailbox not found", "invalid recipient", "recipient rejected",
    "address rejected", "recipient address rejected", "not found", "inactive", "unrouteable",
)


def classify_smtp(code: int, text: str | bytes) -> str:
    msg = text.decode(errors="replace") if isinstance(text, bytes) else str(text)
    low = msg.lower()
    if code in (530, 534, 535):              # autenticação: senha da caixa
        return "sender"
    if 400 <= code < 500:
        return "sender" if any(h in low for h in ("limit", "quota", "rate", "too many", "exceeded")) else "temporary"
    if any(h in low for h in RECIPIENT_HINTS) and "sender" not in low:
        return "recipient"
    if any(h in low for h in SENDER_HINTS):
        return "sender"
    return "recipient" if code in (550, 551, 553) else "temporary"


@dataclass(frozen=True)
class Sent:
    provider_id: str


class Transport(Protocol):
    name: str

    def send(self, msg: OutgoingEmail) -> Sent: ...


class SmtpTransport:
    def __init__(self, server: SmtpServer, timeout: float = 30.0):
        self.server = server
        self.name = server.name
        self.timeout = timeout

    def send(self, msg: OutgoingEmail) -> Sent:
        s = self.server
        ctx = ssl.create_default_context()
        try:
            if s.security == "ssl":
                conn = smtplib.SMTP_SSL(s.host, s.port, timeout=self.timeout, context=ctx)
            else:
                conn = smtplib.SMTP(s.host, s.port, timeout=self.timeout)
            with conn:
                conn.ehlo()
                if s.security == "starttls":
                    conn.starttls(context=ctx)
                    conn.ehlo()
                if s.username:
                    conn.login(s.username, s.password)
                refused = conn.send_message(msg.mime(), from_addr=msg.bounce_address, to_addrs=[msg.to_email])
        except smtplib.SMTPRecipientsRefused as exc:
            code, text = next(iter(exc.recipients.values()))
            raise TransportError(f"SMTP {code}: {text!r}", kind=classify_smtp(code, text)) from exc
        except smtplib.SMTPSenderRefused as exc:
            raise TransportError(f"SMTP remetente recusado {exc.smtp_code}: {exc.smtp_error!r}", kind="sender") from exc
        except smtplib.SMTPAuthenticationError as exc:
            raise TransportError(f"SMTP senha recusada para {s.username}: {exc.smtp_code}", kind="sender") from exc
        except smtplib.SMTPResponseException as exc:
            raise TransportError(f"SMTP {exc.smtp_code}: {exc.smtp_error!r}",
                                 kind=classify_smtp(exc.smtp_code, exc.smtp_error)) from exc
        except (smtplib.SMTPException, OSError) as exc:
            raise TransportError(f"SMTP {s.host}: {exc}") from exc
        if refused:
            raise TransportError(f"SMTP recusou {msg.to_email}: {refused}", permanent=True)
        return Sent(provider_id=msg.message_id)


class BrevoTransport:
    name = "brevo"

    def __init__(self, api_url: str, api_key: str, transport: httpx.BaseTransport | None = None):
        headers = {"accept": "application/json"}
        if api_key:  # vazio: o proxy do ambiente injeta a chave
            headers["api-key"] = api_key
        self.http = httpx.Client(base_url=api_url, headers=headers, timeout=30.0, transport=transport)

    def send(self, msg: OutgoingEmail) -> Sent:
        body = {
            "sender": {"name": msg.sender.name, "email": msg.sender.address},
            "to": [{"email": msg.to_email, **({"name": msg.to_name} if msg.to_name else {})}],
            "subject": msg.subject,
            "htmlContent": msg.html,
            "textContent": msg.text,
            "headers": {**msg.headers, "Message-ID": msg.message_id},
            "tags": list(msg.tags),
        }
        if msg.reply_to:
            body["replyTo"] = {"email": msg.reply_to}
        try:
            resp = self.http.post("/v3/smtp/email", json=body)
        except httpx.HTTPError as exc:
            raise TransportError(f"Brevo: {exc}") from exc
        if resp.status_code >= 400:
            raise TransportError(f"Brevo {resp.status_code}: {resp.text[:300]}",
                                 permanent=resp.status_code == 400 and "email" in resp.text.lower())
        return Sent(provider_id=str(resp.json().get("messageId") or msg.message_id))


class BrevoAdmin:
    """Configuração da conta do Brevo pela API: domínio de envio, DNS pedido e webhook de eventos."""

    EVENTS = ["delivered", "hardBounce", "softBounce", "blocked", "spam", "invalid", "deferred", "unsubscribed"]

    def __init__(self, api_url: str, api_key: str, transport: httpx.BaseTransport | None = None):
        headers = {"accept": "application/json"}
        if api_key:
            headers["api-key"] = api_key
        self.http = httpx.Client(base_url=api_url, headers=headers, timeout=30.0, transport=transport)

    def _req(self, method: str, url: str, **kw) -> dict:
        resp = self.http.request(method, url, **kw)
        if resp.status_code >= 400:
            raise RuntimeError(f"Brevo {method} {url} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else {}

    def account(self) -> dict:
        return self._req("GET", "/v3/account")

    def domains(self) -> list[dict]:
        return list(self._req("GET", "/v3/senders/domains").get("domains") or [])

    def domain(self, name: str) -> dict:
        return self._req("GET", f"/v3/senders/domains/{name}")

    def create_domain(self, name: str) -> dict:
        return self._req("POST", "/v3/senders/domains", json={"name": name})

    def authenticate_domain(self, name: str) -> dict:
        return self._req("PUT", f"/v3/senders/domains/{name}/authenticate")

    def webhooks(self) -> list[dict]:
        return list(self._req("GET", "/v3/webhooks", params={"type": "transactional"}).get("webhooks") or [])

    def create_webhook(self, url: str) -> dict:
        return self._req("POST", "/v3/webhooks", json={"url": url, "type": "transactional", "events": self.EVENTS,
                                                       "description": "omnichannel: bounces, spam, descadastro"})


def dns_records(domain_info: dict) -> list[tuple[str, str, str, str]]:
    """(tipo, nome, valor, situação) a partir da resposta do Brevo, para o Gabriel criar no DNS."""
    out = []
    for key, rec in (domain_info.get("dns_records") or {}).items():
        if isinstance(rec, dict):
            out.append((str(rec.get("type") or "TXT"), str(rec.get("host_name") or rec.get("hostname") or key),
                        str(rec.get("value") or ""), "ok" if rec.get("status") else "falta"))
    return out


def build_transports(settings: EmailSettings) -> dict[str, Transport]:
    out: dict[str, Transport] = {name: SmtpTransport(srv) for name, srv in settings.smtp_servers.items()}
    out["brevo"] = BrevoTransport(settings.brevo_api_url, settings.brevo_api_key)
    return out
