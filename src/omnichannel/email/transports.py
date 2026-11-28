"""Por onde o e-mail sai. Cada remetente aponta para um transporte; não há dependência de um só.

- SmtpTransport: qualquer SMTP (MTA próprio como KumoMTA/Postal, ou caixa postal). Sem conta de
  terceiro para aprovar o envio: a reputação é do seu domínio e do seu IP.
- BrevoTransport: API transacional do Brevo (público com consentimento/opt-in).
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
    def __init__(self, message: str, permanent: bool = False):
        super().__init__(message)
        self.permanent = permanent   # destinatário recusado de vez (ex.: 550 usuário não existe)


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
            raise TransportError(f"SMTP {code}: {text!r}", permanent=500 <= code < 600) from exc
        except smtplib.SMTPResponseException as exc:
            raise TransportError(f"SMTP {exc.smtp_code}: {exc.smtp_error!r}",
                                 permanent=exc.smtp_code in (550, 551, 553)) from exc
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
