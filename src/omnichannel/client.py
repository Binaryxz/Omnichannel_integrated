"""Uso a partir dos agentes (agent_monitor, agent_monitor_core, agentic_prospeccao_europa...).

    from omnichannel import request_call
    request_call(account_id=2, conversation_id=12345, reason="pediu ligação no WhatsApp")

Lê OMNICHANNEL_URL e OMNICHANNEL_API_TOKEN do ambiente. Alternativa sem código: o agente
coloca a etiqueta "ligar" na conversa do Chatwoot (ou uma nota privada "/ligar motivo").
"""
from __future__ import annotations

import os

import httpx


def request_call(account_id: int, conversation_id: int, reason: str = "", *, base_url: str | None = None,
                 api_token: str | None = None, timeout: float = 30.0) -> dict:
    base_url = (base_url or os.environ.get("OMNICHANNEL_URL", "")).rstrip("/")
    api_token = api_token or os.environ.get("OMNICHANNEL_API_TOKEN", "")
    if not base_url or not api_token:
        raise RuntimeError("defina OMNICHANNEL_URL e OMNICHANNEL_API_TOKEN")
    resp = httpx.post(f"{base_url}/calls", timeout=timeout,
                      headers={"Authorization": f"Bearer {api_token}"},
                      json={"account_id": account_id, "conversation_id": conversation_id, "reason": reason})
    resp.raise_for_status()
    return resp.json()
