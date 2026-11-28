"""Configuração do canal de e-mail.

Segredos e endereços vêm do ambiente (`.env`); as regras por agente vêm da seção `email:` de cada
perfil em `config/profiles.yaml` (conta do Chatwoot, horário e idioma são herdados do perfil).

Transportes (por onde o e-mail sai) são independentes entre si, e cada remetente aponta para um:
- `smtp`: qualquer servidor SMTP. Servidor próprio (KumoMTA, Postal, Haraka) ou caixa postal.
  Definido por `EMAIL_SMTP_<NOME>=smtp+starttls://usuario:senha@host:587` (ou `smtps://...:465`).
- `brevo` (padrão): API transacional do Brevo (`EMAIL_BREVO_API_KEY`). Públicos `contacts` (quem já
  falou com a Binary XZ), `consent` e `newsletter`. Os termos do Brevo proíbem lista fria: o público
  `cold` só sai por SMTP próprio.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import yaml

MODES = ("off", "dry-run", "on")
AUDIENCES = ("contacts", "consent", "newsletter", "cold")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class SmtpServer:
    name: str
    host: str
    port: int
    username: str
    password: str
    security: str  # "starttls" | "ssl" | "none"

    @classmethod
    def from_url(cls, name: str, url: str) -> "SmtpServer":
        u = urlparse(url)
        security = {"smtp+starttls": "starttls", "smtps": "ssl", "smtp": "none"}.get(u.scheme)
        if security is None or not u.hostname:
            raise ValueError(f"EMAIL_SMTP_{name.upper()}: use smtp+starttls://, smtps:// ou smtp://")
        default_port = {"starttls": 587, "ssl": 465, "none": 25}[security]
        return cls(name=name, host=u.hostname, port=u.port or default_port,
                   username=unquote(u.username or ""), password=unquote(u.password or ""), security=security)


@dataclass(frozen=True)
class EmailSettings:
    mode: str
    public_url: str                 # URL pública do plugin (link de descadastro)
    unsubscribe_secret: str
    webhook_token: str              # ?token= dos webhooks de eventos (Brevo, MTA próprio)
    brevo_api_url: str
    brevo_api_key: str
    smtp_servers: dict[str, SmtpServer]
    anthropic_model: str

    @classmethod
    def from_env(cls) -> "EmailSettings":
        mode = _env("EMAIL_MODE", "dry-run")
        if mode not in MODES:
            raise ValueError(f"EMAIL_MODE deve ser um de {MODES}, recebido {mode!r}")
        servers = {}
        for key, value in os.environ.items():
            if key.startswith("EMAIL_SMTP_") and value.strip():
                name = key[len("EMAIL_SMTP_"):].lower()
                servers[name] = SmtpServer.from_url(name, value.strip())
        return cls(
            mode=mode,
            public_url=_env("EMAIL_PUBLIC_URL").rstrip("/"),
            unsubscribe_secret=_env("EMAIL_UNSUBSCRIBE_SECRET"),
            webhook_token=_env("EMAIL_WEBHOOK_TOKEN"),
            brevo_api_url=_env("EMAIL_BREVO_API_URL", "https://api.brevo.com").rstrip("/"),
            brevo_api_key=_env("EMAIL_BREVO_API_KEY"),
            smtp_servers=servers,
            anthropic_model=_env("EMAIL_AI_MODEL", "claude-opus-5-5"),
        )


@dataclass(frozen=True)
class EmailLabels:
    trigger: str = "enviar-email"
    sent: str = "email-enviado"
    bounced: str = "email-invalido"
    blocked: str = "email-bloqueado"
    opt_out: str = "nao-enviar-email"


@dataclass(frozen=True)
class Sender:
    address: str
    name: str
    transport: str   # nome de um EMAIL_SMTP_<NOME> ou "brevo"

    @property
    def domain(self) -> str:
        return self.address.rsplit("@", 1)[-1].lower()


@dataclass(frozen=True)
class Warmup:
    """Aquecimento por remetente: começa em `start` por dia e sobe `step` por dia até o limite."""
    start: int = 15
    step: int = 5
    daily_max: int = 50

    def cap(self, days_active: int) -> int:
        return max(0, min(self.daily_max, self.start + self.step * max(0, days_active)))


@dataclass(frozen=True)
class EmailProfile:
    name: str
    enabled: bool
    audience: str
    account_id: int
    inbox_ids: tuple[int, ...]
    language: str
    timezone: str
    business_hours: str
    business_days: str
    senders: tuple[Sender, ...]
    reply_to: str
    bounce_address: str              # envelope (Return-Path); vazio = o próprio remetente
    unsubscribe_mailto: str
    company_name: str
    physical_address: str            # rodapé obrigatório (LGPD/CAN-SPAM/boas práticas)
    signature: str
    brief_file: str                  # prompt com a oferta e o tom (prompts/email_<perfil>.md)
    ai_effort: str
    warmup: Warmup
    hourly_max_per_sender: int
    min_gap_seconds: int
    max_bounce_rate: float
    max_complaint_rate: float
    min_sample: int
    max_emails_per_contact_30d: int
    skip_free_mail: bool
    skip_role_accounts: bool
    allowed_tlds: tuple[str, ...]
    consent_label: str | None = None
    consent_attribute: str | None = None
    fallback_subject: str = ""
    fallback_body: str = ""
    variables: dict[str, str] = field(default_factory=dict)

    @property
    def consent_required(self) -> bool:
        return self.audience in ("consent", "newsletter")


def _profile(name: str, raw: dict[str, Any], email: dict[str, Any]) -> EmailProfile:
    cw = raw.get("chatwoot") or {}
    audience = str(email.get("audience", "contacts"))
    if audience not in AUDIENCES:
        raise ValueError(f"perfil {name}: email.audience deve ser um de {AUDIENCES}")
    default_name = str(email.get("from_name") or "")
    senders = []
    for s in email.get("senders") or []:
        if isinstance(s, str):
            s = {"address": s}
        senders.append(Sender(address=str(s["address"]).strip().lower(), name=str(s.get("name") or default_name),
                              transport=str(s.get("transport") or email.get("transport") or "brevo").lower()))
    consent = email.get("consent") or {}
    warm = email.get("warmup") or {}
    fallback = email.get("fallback") or {}
    return EmailProfile(
        name=name,
        enabled=bool(email.get("enabled", False)),
        audience=audience,
        account_id=int(cw.get("account_id", 0)),
        inbox_ids=tuple(int(i) for i in (cw.get("inbox_ids") or [])),
        language=str(email.get("language") or raw.get("language", "pt")),
        timezone=str(raw.get("timezone", "America/Sao_Paulo")),
        business_hours=str(email.get("hours") or raw.get("business_hours", "09:00-18:00")),
        business_days=str(email.get("days") or raw.get("business_days", "1-5")),
        senders=tuple(senders),
        reply_to=str(email.get("reply_to") or ""),
        bounce_address=str(email.get("bounce_address") or ""),
        unsubscribe_mailto=str(email.get("unsubscribe_mailto") or ""),
        company_name=str(email.get("company_name") or (raw.get("variables") or {}).get("empresa_nossa", "")),
        physical_address=str(email.get("physical_address") or ""),
        signature=str(email.get("signature") or default_name),
        brief_file=str(email.get("brief_file") or f"prompts/email_{name}.md"),
        ai_effort=str(email.get("ai_effort") or "medium"),
        warmup=Warmup(start=int(warm.get("start", 15)), step=int(warm.get("step", 5)),
                      daily_max=int(warm.get("daily_max", 50))),
        hourly_max_per_sender=int(email.get("hourly_max_per_sender", 60)),
        min_gap_seconds=int(email.get("min_gap_seconds", 0)),
        max_bounce_rate=float(email.get("max_bounce_rate", 0.03)),
        max_complaint_rate=float(email.get("max_complaint_rate", 0.001)),
        min_sample=int(email.get("min_sample", 50)),
        max_emails_per_contact_30d=int(email.get("max_emails_per_contact_30d", 3)),
        skip_free_mail=bool(email.get("skip_free_mail", audience == "cold")),
        skip_role_accounts=bool(email.get("skip_role_accounts", audience == "cold")),
        allowed_tlds=tuple(str(t).lower().lstrip(".") for t in (email.get("allowed_tlds") or [])),
        consent_label=consent.get("label"),
        consent_attribute=consent.get("contact_attribute"),
        fallback_subject=str(fallback.get("subject") or ""),
        fallback_body=str(fallback.get("body") or ""),
        variables={str(k): str(v) for k, v in (raw.get("variables") or {}).items()},
    )


@dataclass(frozen=True)
class EmailProfiles:
    labels: EmailLabels
    items: tuple[EmailProfile, ...]

    def get(self, name: str) -> EmailProfile | None:
        return next((p for p in self.items if p.name == name), None)


def load_email_profiles(path: str | Path) -> EmailProfiles:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    labels = EmailLabels(**(data.get("email_labels") or {}))
    items = [_profile(n, r, r["email"]) for n, r in (data.get("profiles") or {}).items() if r.get("email")]
    # perfis só de e-mail (sem ligação): mesma forma, com a seção email
    items += [_profile(n, r, r.get("email") or {}) for n, r in (data.get("email_profiles") or {}).items()]
    names = [p.name for p in items]
    if len(names) != len(set(names)):
        raise ValueError("nome de perfil de e-mail repetido entre profiles e email_profiles")
    items = tuple(items)
    return EmailProfiles(labels=labels, items=items)
