"""Validação de destinatários antes do envio: cada bounce derruba a reputação do remetente."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                      r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")

FREE_MAIL = {
    "gmail.com", "googlemail.com", "hotmail.com", "hotmail.com.br", "outlook.com", "outlook.com.br", "live.com",
    "msn.com", "yahoo.com", "yahoo.com.br", "ymail.com", "icloud.com", "me.com", "mac.com", "aol.com",
    "bol.com.br", "uol.com.br", "terra.com.br", "ig.com.br", "globo.com", "globomail.com", "r7.com",
    "protonmail.com", "proton.me", "gmx.com", "gmx.de", "web.de", "mail.com", "zoho.com", "yandex.com",
}
DISPOSABLE = {
    "mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com", "temp-mail.org", "yopmail.com",
    "trashmail.com", "sharklasers.com", "getnada.com", "dispostable.com", "maildrop.cc", "throwawaymail.com",
    "fakeinbox.com", "mintemail.com", "emailondeck.com", "mohmal.com", "tempail.com", "burnermail.io",
}
ROLE_PREFIXES = {
    "abuse", "admin", "administrator", "billing", "compliance", "contabilidade", "devnull", "dns", "financeiro",
    "ftp", "hostmaster", "juridico", "legal", "mailer-daemon", "marketing", "no-reply", "noc", "noreply",
    "nao-responda", "naoresponda", "postmaster", "privacy", "rh", "root", "security", "spam", "support",
    "suporte", "sysadmin", "webmaster",
}


@dataclass(frozen=True)
class AddressCheck:
    ok: bool
    reason: str = ""
    temporary: bool = False   # falha de DNS: tentar de novo mais tarde


def normalize_email(raw: str | None) -> str | None:
    if not raw:
        return None
    value = str(raw).strip().strip("<>").strip()
    if not EMAIL_RE.match(value) or len(value) > 254 or ".." in value:
        return None
    local, domain = value.rsplit("@", 1)
    if len(local) > 64:
        return None
    return f"{local}@{domain.lower()}"


class MxResolver:
    """Consulta MX com cache por domínio. `lookup` devolve True/False, ou None se o DNS falhou."""

    def __init__(self, lookup: Callable[[str], bool | None] | None = None):
        self._lookup = lookup or _dns_has_mx
        self._cache: dict[str, bool | None] = {}

    def has_mx(self, domain: str) -> bool | None:
        if domain not in self._cache or self._cache[domain] is None:
            self._cache[domain] = self._lookup(domain)
        return self._cache[domain]


def _dns_has_mx(domain: str) -> bool | None:
    from .dnsq import query
    found = query(domain, "MX")
    if found is None:
        return None
    # "MX 0 ." (RFC 7505) = o domínio declara que não recebe e-mail
    return any(r.split(" ", 1)[-1].strip(". ") for r in found)


def check_address(email: str, *, mx: MxResolver, skip_free_mail: bool, skip_role_accounts: bool,
                  allowed_tlds: tuple[str, ...] = ()) -> AddressCheck:
    norm = normalize_email(email)
    if not norm:
        return AddressCheck(False, "endereço de e-mail inválido")
    local, domain = norm.rsplit("@", 1)
    if domain in DISPOSABLE:
        return AddressCheck(False, "e-mail descartável")
    if skip_free_mail and domain in FREE_MAIL:
        return AddressCheck(False, "e-mail pessoal (webmail gratuito) fora do público de prospecção B2B")
    if skip_role_accounts and local.split("+", 1)[0].lower() in ROLE_PREFIXES:
        return AddressCheck(False, "caixa de função (ex.: suporte@, financeiro@), não é uma pessoa")
    if allowed_tlds and not any(domain == t or domain.endswith("." + t) for t in allowed_tlds):
        return AddressCheck(False, f"domínio fora dos países do perfil ({', '.join(allowed_tlds)})")
    found = mx.has_mx(domain)
    if found is None:
        return AddressCheck(False, f"não consegui consultar o DNS de {domain}", temporary=True)
    if not found:
        return AddressCheck(False, f"o domínio {domain} não recebe e-mail (sem MX)")
    return AddressCheck(True)
