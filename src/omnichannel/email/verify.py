"""Verificação paga do endereço antes do envio (a caixa existe?). Mantém o bounce abaixo de 2%.

Resultados normalizados: ok | catch_all | unknown | invalid | disposable.
"""
from __future__ import annotations

from typing import Protocol

import httpx

CODES = {1: "ok", 2: "catch_all", 3: "unknown", 4: "unknown", 5: "disposable", 6: "invalid"}


class Verifier(Protocol):
    def verify(self, email: str) -> str: ...


class MillionVerifier:
    """API v3 do MillionVerifier: GET /api/v3/?api=CHAVE&email=...&timeout=... ("unknown" não gasta crédito)."""

    def __init__(self, api_key: str, base_url: str = "https://api.millionverifier.com",
                 transport: httpx.BaseTransport | None = None, timeout: int = 20):
        self.api_key = api_key
        self.timeout = timeout
        self.http = httpx.Client(base_url=base_url, timeout=timeout + 10, transport=transport)

    def verify(self, email: str) -> str:
        try:
            resp = self.http.get("/api/v3/", params={"api": self.api_key, "email": email, "timeout": self.timeout})
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            return "unknown"
        if resp.status_code >= 400 or data.get("error"):
            return "unknown"
        result = str(data.get("result") or "").strip().lower().replace("-", "_")
        if result in ("ok", "catch_all", "unknown", "invalid", "disposable"):
            return result
        return CODES.get(int(data.get("resultcode") or 3), "unknown")


def build_verifier(provider: str, api_key: str) -> Verifier | None:
    if provider == "millionverifier" and api_key:
        return MillionVerifier(api_key)
    return None
