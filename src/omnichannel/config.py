"""Configuração: variáveis de ambiente (segredos e endereços) + perfis por agente (YAML).

Cada agente (agent_monitor, agent_monitor_core, agentic_prospeccao_europa...) é um *perfil*:
diz em que conta/caixas do Chatwoot ele atua, qual agente de voz da ElevenLabs liga, em que
idioma, em que horário e com que regras de consentimento.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

MODES = ("off", "dry-run", "on")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    chatwoot_url: str
    chatwoot_api_token: str
    chatwoot_webhook_token: str
    elevenlabs_api_url: str
    elevenlabs_api_key: str
    elevenlabs_webhook_secret: str
    api_token: str
    database_path: str
    profiles_file: str
    mode: str
    scheduler_interval_seconds: int
    stale_call_minutes: int
    meta_app_secret: str = ""
    meta_verify_token: str = ""
    stun_servers: tuple[str, ...] = ("stun:stun.l.google.com:19302",)

    @classmethod
    def from_env(cls) -> "Settings":
        mode = _env("CALL_MODE", "dry-run")
        if mode not in MODES:
            raise ValueError(f"CALL_MODE deve ser um de {MODES}, recebido {mode!r}")
        return cls(
            chatwoot_url=_env("CHATWOOT_URL", "https://app.chatwoot.com").rstrip("/"),
            chatwoot_api_token=_env("CHATWOOT_API_TOKEN"),
            chatwoot_webhook_token=_env("CHATWOOT_WEBHOOK_TOKEN"),
            elevenlabs_api_url=_env("ELEVENLABS_API_URL", "https://api.elevenlabs.io").rstrip("/"),
            elevenlabs_api_key=_env("ELEVENLABS_API_KEY"),
            elevenlabs_webhook_secret=_env("ELEVENLABS_WEBHOOK_SECRET"),
            api_token=_env("OMNICHANNEL_API_TOKEN"),
            database_path=_env("DATABASE_PATH", "data/omnichannel.db"),
            profiles_file=_env("PROFILES_FILE", "config/profiles.yaml"),
            mode=mode,
            scheduler_interval_seconds=int(_env("SCHEDULER_INTERVAL_SECONDS", "60")),
            stale_call_minutes=int(_env("STALE_CALL_MINUTES", "20")),
            meta_app_secret=_env("META_APP_SECRET"),
            meta_verify_token=_env("META_VERIFY_TOKEN"),
            stun_servers=tuple(x.strip() for x in _env("STUN_SERVERS", "stun:stun.l.google.com:19302").split(",")
                               if x.strip()),
        )


@dataclass(frozen=True)
class Labels:
    trigger: str = "ligar"
    in_progress: str = "ligacao-em-andamento"
    done: str = "ligacao-feita"
    no_answer: str = "ligacao-sem-resposta"
    failed: str = "ligacao-falhou"
    blocked: str = "ligacao-bloqueada"
    do_not_call: str = "nao-ligar"

    @property
    def managed(self) -> set[str]:
        """Etiquetas de estado que o plugin troca a cada etapa (a de bloqueio manual fica)."""
        return {self.trigger, self.in_progress, self.done, self.no_answer, self.failed, self.blocked}


@dataclass(frozen=True)
class Consent:
    """Exigência de consentimento antes de ligar. Basta uma das evidências."""
    label: str | None = None            # etiqueta na conversa (ex.: "aceita-ligacao")
    contact_attribute: str | None = None  # atributo personalizado do contato (ex.: "call_consent")

    @property
    def required(self) -> bool:
        return bool(self.label or self.contact_attribute)


@dataclass(frozen=True)
class Profile:
    name: str
    enabled: bool
    account_id: int
    inbox_ids: tuple[int, ...]
    agent_id: str
    phone_number_id: str
    telephony: str                 # "meta" (conector próprio), "whatsapp" (integração ElevenLabs), "twilio", "sip"
    language: str
    timezone: str
    business_hours: str            # "09:00-18:00"
    business_days: str             # "1-5" (ISO: 1 = segunda)
    allowed_prefixes: tuple[str, ...]
    max_attempts: int
    retry_after_minutes: int
    max_concurrent_calls: int
    history_messages: int
    consent: Consent
    chatwoot_api_token_env: str | None = None
    extra_variables: dict[str, str] = field(default_factory=dict)
    # WhatsApp: caixa do Chatwoot -> phone_number_id da Meta (o número que liga)
    whatsapp_numbers: dict[int, str] = field(default_factory=dict)
    permission_template: str = ""      # modelo aprovado com o componente CALL_PERMISSION_REQUEST
    template_language: str = "pt_BR"
    meta_token_env: str = "META_ACCESS_TOKEN"

    def caller_id(self, inbox_id: int | None) -> str | None:
        """Quem origina a ligação: número da Meta da caixa (WhatsApp) ou número da ElevenLabs."""
        if self.telephony in ("whatsapp", "meta"):
            return self.whatsapp_numbers.get(int(inbox_id)) if inbox_id is not None else None
        return self.phone_number_id or None

    def matches(self, account_id: int, inbox_id: int | None) -> bool:
        if int(account_id) != self.account_id:
            return False
        return not self.inbox_ids or (inbox_id is not None and int(inbox_id) in self.inbox_ids)

    @property
    def ready(self) -> bool:
        if not (self.enabled and self.agent_id):
            return False
        if self.telephony in ("whatsapp", "meta"):
            return bool(self.whatsapp_numbers and self.permission_template)
        return bool(self.phone_number_id)


@dataclass(frozen=True)
class Profiles:
    labels: Labels
    items: tuple[Profile, ...]

    def resolve(self, account_id: int, inbox_id: int | None) -> Profile | None:
        for p in self.items:
            if p.matches(account_id, inbox_id):
                return p
        return None

    def get(self, name: str) -> Profile | None:
        return next((p for p in self.items if p.name == name), None)


def _profile(name: str, raw: dict[str, Any]) -> Profile:
    cw = raw.get("chatwoot") or {}
    el = raw.get("elevenlabs") or {}
    consent = raw.get("consent") or {}
    wa = raw.get("whatsapp") or {}
    telephony = str(el.get("telephony", "whatsapp"))
    if telephony not in ("meta", "whatsapp", "twilio", "sip"):
        raise ValueError(f"perfil {name}: elevenlabs.telephony deve ser 'meta', 'whatsapp', 'twilio' ou 'sip'")
    return Profile(
        name=name,
        enabled=bool(raw.get("enabled", False)),
        account_id=int(cw["account_id"]),
        inbox_ids=tuple(int(i) for i in (cw.get("inbox_ids") or [])),
        agent_id=str(el.get("agent_id") or os.environ.get(f"ELEVENLABS_AGENT_ID_{name.upper()}", "")),
        phone_number_id=str(el.get("phone_number_id")
                            or os.environ.get(f"ELEVENLABS_PHONE_NUMBER_ID_{name.upper()}", "")),
        telephony=telephony,
        language=str(raw.get("language", "pt")),
        timezone=str(raw.get("timezone", "America/Sao_Paulo")),
        business_hours=str(raw.get("business_hours", "09:00-18:00")),
        business_days=str(raw.get("business_days", "1-5")),
        allowed_prefixes=tuple(str(p) for p in (raw.get("allowed_prefixes") or [])),
        max_attempts=int(raw.get("max_attempts", 3)),
        retry_after_minutes=int(raw.get("retry_after_minutes", 120)),
        max_concurrent_calls=int(raw.get("max_concurrent_calls", 2)),
        history_messages=int(raw.get("history_messages", 15)),
        consent=Consent(label=consent.get("label"), contact_attribute=consent.get("contact_attribute")),
        chatwoot_api_token_env=cw.get("api_token_env"),
        extra_variables={str(k): str(v) for k, v in (raw.get("variables") or {}).items()},
        whatsapp_numbers={int(k): str(v) for k, v in (wa.get("numbers") or {}).items()},
        permission_template=str(wa.get("permission_template") or ""),
        template_language=str(wa.get("template_language") or "pt_BR"),
        meta_token_env=str(wa.get("meta_token_env") or "META_ACCESS_TOKEN"),
    )


def load_profiles(path: str | Path) -> Profiles:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    labels = Labels(**(data.get("labels") or {}))
    items = tuple(_profile(n, r) for n, r in (data.get("profiles") or {}).items())
    return Profiles(labels=labels, items=items)
