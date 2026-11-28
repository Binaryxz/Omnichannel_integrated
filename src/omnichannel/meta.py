"""WhatsApp Cloud API (Meta Graph): configuração de chamadas dos números e modelos de permissão.

  GET  /{phone_number_id}/settings      → calling.status, call_permission_mode...
  POST /{phone_number_id}/settings      → liga as chamadas no número
  GET  /{waba_id}/message_templates     → procura o componente CALL_PERMISSION_REQUEST
"""
from __future__ import annotations

from typing import Any

import httpx

GRAPH = "https://graph.facebook.com/v23.0"


class MetaError(RuntimeError):
    pass


class Meta:
    def __init__(self, token: str = "", base_url: str = GRAPH, transport: httpx.BaseTransport | None = None):
        # O token vai como parâmetro (num ambiente com proxy que injeta outro token no cabeçalho,
        # o parâmetro garante que cada BM usa o seu).
        self.params = {"access_token": token} if token else {}
        self.http = httpx.Client(base_url=base_url, timeout=30.0, transport=transport)

    def _req(self, method: str, url: str, **kw: Any) -> dict:
        resp = self.http.request(method, url, params={**self.params, **kw.pop("params", {})}, **kw)
        data = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in data:
            raise MetaError(f"{method} {url}: {(data.get('error') or {}).get('message') or resp.text[:300]}")
        return data

    def calling_settings(self, phone_number_id: str) -> dict:
        return self._req("GET", f"/{phone_number_id}/settings").get("calling") or {}

    def enable_calling(self, phone_number_id: str, icon_visible: bool = False) -> dict:
        return self._req("POST", f"/{phone_number_id}/settings", json={"calling": {
            "status": "ENABLED",
            "call_icon_visibility": "DEFAULT" if icon_visible else "DISABLE_ALL",
            "callback_permission_status": "ENABLED",
        }})

    def permission_templates(self, waba_id: str) -> list[dict]:
        out, url, params = [], f"/{waba_id}/message_templates", {
            "fields": "name,status,language,category,components", "limit": 200}
        while url:
            data = self._req("GET", url, params=params)
            for t in data.get("data") or []:
                if any(c.get("type") == "CALL_PERMISSION_REQUEST" for c in t.get("components") or []):
                    out.append({k: t.get(k) for k in ("name", "language", "category", "status")})
            after = ((data.get("paging") or {}).get("cursors") or {}).get("after")
            url = url if after and (data.get("paging") or {}).get("next") else None
            params = {**params, "after": after}
        return out


PERMISSION_TEXTS = {
    "pt_BR": "Olá, {{1}}! Aqui é da Binary XZ. Para agilizar seu atendimento, podemos te ligar pelo "
             "WhatsApp? Toque no botão abaixo para permitir.",
    "en": "Hi {{1}}, this is Binary XZ. To speed things up, may we call you on WhatsApp? "
          "Tap the button below to allow it.",
}


def create_permission_template(meta: Meta, waba_id: str, name: str, language: str) -> dict:
    """Cria o modelo de pedido de permissão de chamada (vai para aprovação da Meta)."""
    return meta._req("POST", f"/{waba_id}/message_templates", json={
        "name": name, "language": language, "category": "MARKETING",
        "components": [
            {"type": "BODY", "text": PERMISSION_TEXTS.get(language, PERMISSION_TEXTS["en"]),
             "example": {"body_text": [["Maria"]]}},
            {"type": "CALL_PERMISSION_REQUEST"},
        ],
    })
