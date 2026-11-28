"""Regras que decidem se, e quando, uma conversa pode receber ligação."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .config import Labels, Profile

TRUTHY = {"true", "1", "yes", "sim", "y", "s", "ok"}


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str = ""


def normalize_phone(raw: str | None) -> str | None:
    """Só aceita número internacional (E.164). O Chatwoot guarda assim: +5511999999999."""
    if not raw:
        return None
    digits = re.sub(r"[^\d+]", "", str(raw))
    if not digits.startswith("+"):
        return None
    digits = "+" + digits[1:].replace("+", "")
    return digits if 8 <= len(digits) - 1 <= 15 else None


def check(profile: Profile, labels: Labels, conversation_labels: list[str], contact: dict,
          attempts: int) -> Verdict:
    """Bloqueios definitivos (não adianta tentar mais tarde)."""
    if labels.do_not_call in conversation_labels:
        return Verdict(False, f"conversa tem a etiqueta '{labels.do_not_call}'")
    attrs = contact.get("custom_attributes") or {}
    if str(attrs.get("nao_ligar", "")).lower() in TRUTHY or str(attrs.get("do_not_call", "")).lower() in TRUTHY:
        return Verdict(False, "contato marcado para não receber ligação")
    phone = normalize_phone(contact.get("phone_number"))
    if not phone:
        return Verdict(False, "contato sem telefone no formato internacional (+país...)")
    if profile.allowed_prefixes and not phone.startswith(profile.allowed_prefixes):
        return Verdict(False, f"telefone fora dos países permitidos no perfil ({', '.join(profile.allowed_prefixes)})")
    if profile.consent.required:
        by_label = bool(profile.consent.label and profile.consent.label in conversation_labels)
        by_attr = bool(profile.consent.contact_attribute
                       and str(attrs.get(profile.consent.contact_attribute, "")).lower() in TRUTHY)
        if not (by_label or by_attr):
            needs = " ou ".join(x for x in (
                profile.consent.label and f"etiqueta '{profile.consent.label}'",
                profile.consent.contact_attribute and f"atributo '{profile.consent.contact_attribute}'") if x)
            return Verdict(False, f"sem consentimento para ligação ({needs})")
    if attempts >= profile.max_attempts:
        return Verdict(False, f"limite de {profile.max_attempts} tentativas atingido")
    return Verdict(True)


def _days(spec: str) -> set[int]:
    out: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        elif part:
            out.add(int(part))
    return out or set(range(1, 8))


def _hours(spec: str) -> tuple[time, time]:
    start, end = spec.split("-", 1)
    return time.fromisoformat(start.strip()), time.fromisoformat(end.strip())


def next_window(profile: Profile, now: datetime | None = None) -> datetime:
    """Agora, se estiver no horário de ligação do perfil; senão, a próxima abertura (em UTC)."""
    tz = ZoneInfo(profile.timezone)
    local = (now or datetime.now(timezone.utc)).astimezone(tz)
    start, end = _hours(profile.business_hours)
    days = _days(profile.business_days)
    for offset in range(0, 8):
        day = (local + timedelta(days=offset)).date()
        if day.isoweekday() not in days:
            continue
        open_at = datetime.combine(day, start, tz)
        close_at = datetime.combine(day, end, tz)
        if offset == 0 and open_at <= local < close_at:
            return local.astimezone(timezone.utc)
        if local < open_at:
            return open_at.astimezone(timezone.utc)
    raise ValueError(f"perfil {profile.name}: horário de ligação inválido")
