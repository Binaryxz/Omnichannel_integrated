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


# ---- Calling API (ligação feita pelo nosso conector) --------------------------------
def call_permission(meta: Meta, phone_number_id: str, wa_id: str) -> dict:
    """{'status': 'permanent'|'temporary'|'no_permission'|..., 'can_request': bool, 'can_call': bool}"""
    data = meta._req("GET", f"/{phone_number_id}/call_permissions", params={"user_wa_id": wa_id})
    actions = {a.get("action_name"): bool(a.get("can_perform_action")) for a in data.get("actions") or []}
    return {"status": (data.get("permission") or {}).get("status", "no_permission"),
            "can_request": actions.get("send_call_permission_request", False),
            "can_call": actions.get("start_call", False)}


def start_call(meta: Meta, phone_number_id: str, wa_id: str, sdp_offer: str) -> str:
    data = meta._req("POST", f"/{phone_number_id}/calls", json={
        "messaging_product": "whatsapp", "to": wa_id, "action": "connect",
        "session": {"sdp_type": "offer", "sdp": sdp_offer}})
    calls = data.get("calls") or []
    if not calls or not calls[0].get("id"):
        raise MetaError(f"a Meta não devolveu o id da ligação: {data}")
    return calls[0]["id"]


def terminate_call(meta: Meta, phone_number_id: str, call_id: str) -> None:
    meta._req("POST", f"/{phone_number_id}/calls", json={
        "messaging_product": "whatsapp", "call_id": call_id, "action": "terminate"})


def verify_webhook_signature(raw_body: bytes, header: str | None, app_secret: str) -> bool:
    import hashlib
    import hmac
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def call_events(payload: dict) -> list[dict]:
    """Eventos de chamada de um webhook da Meta (campo "calls"), num formato simples:
    {call_id, phone_number_id, event: connect|terminate|status, sdp, status, duration, wa_id}."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            phone_id = str((value.get("metadata") or {}).get("phone_number_id") or "")
            for call in value.get("calls") or []:
                session = call.get("session") or {}
                out.append({"call_id": call.get("id"), "phone_number_id": phone_id,
                            "event": call.get("event"), "sdp": session.get("sdp"),
                            "sdp_type": session.get("sdp_type"), "status": call.get("status"),
                            "duration": call.get("duration"), "wa_id": call.get("to")})
            for st in value.get("statuses") or []:
                if st.get("type") == "call" or str(st.get("id", "")).startswith("wacid."):
                    out.append({"call_id": st.get("id"), "phone_number_id": phone_id, "event": "status",
                                "status": st.get("status"), "sdp": None, "sdp_type": None,
                                "duration": None, "wa_id": st.get("recipient_id")})
    return out


def permission_replies(payload: dict) -> list[str]:
    """wa_ids que aceitaram o pedido de permissão de ligação (mensagem interativa de resposta)."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            for msg in (change.get("value") or {}).get("messages") or []:
                inter = msg.get("interactive") or {}
                reply = inter.get("call_permission_reply") or {}
                if inter.get("type") == "call_permission_reply" and reply.get("response") == "accept":
                    out.append(str(msg.get("from") or ""))
    return [w for w in out if w]
