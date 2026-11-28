"""Consulta DNS: resolvedor do sistema e, se ele falhar (rede sem DNS direto), DNS por HTTPS.

Devolve a lista de respostas (vazia = o registro não existe) ou None quando não deu para consultar.
"""
from __future__ import annotations

import os

import httpx

DOH_URL = os.environ.get("EMAIL_DOH_URL", "https://dns.google/resolve")
TYPES = {"TXT": 16, "MX": 15}


def _system(name: str, rtype: str) -> list[str] | None:
    import dns.exception
    import dns.resolver
    try:
        answers = dns.resolver.resolve(name, rtype, lifetime=5)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return []
    except (dns.resolver.NoNameservers, dns.exception.Timeout, OSError):
        return None
    if rtype == "TXT":
        return [b"".join(r.strings).decode(errors="replace") for r in answers]
    return [f"{r.preference} {str(r.exchange).rstrip('.')}" for r in answers]


def _doh(name: str, rtype: str) -> list[str] | None:
    try:
        resp = httpx.get(DOH_URL, params={"name": name, "type": rtype}, timeout=8,
                         headers={"accept": "application/dns-json"})
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return None
    if data.get("Status") == 3:  # NXDOMAIN
        return []
    if data.get("Status") != 0:
        return None
    out = []
    for a in data.get("Answer") or []:
        if a.get("type") != TYPES[rtype]:
            continue  # CNAME no caminho
        value = str(a.get("data", ""))
        if rtype == "TXT":
            value = "".join(part for part in value.split('"') if part.strip() or part == "") if '"' in value else value
        else:
            value = value.rstrip(".")
        out.append(value)
    return out


def query(name: str, rtype: str) -> list[str] | None:
    """Resposta positiva do sistema vale; resposta negativa é confirmada por HTTPS, porque há redes
    (contêineres, proxies) cujo DNS só responde registro A e diz "sem resposta" para MX/TXT."""
    found = _system(name, rtype)
    if found:
        return found
    confirmed = _doh(name, rtype)
    return confirmed if confirmed is not None else found
