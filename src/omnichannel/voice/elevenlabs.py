"""Agente de voz da ElevenLabs (Agents Platform / Conversational AI).

- Ligação pelo WhatsApp: POST /v1/convai/whatsapp/outbound-call (obrigatórios: agent_id,
  whatsapp_phone_number_id, whatsapp_user_id, whatsapp_call_permission_request_template_name e
  _language_code). Sem permissão do contato, a ElevenLabs manda o modelo de pedido de permissão e
  liga quando ele aceitar. O número precisa estar importado na ElevenLabs (WhatsApp → Import).
- Ligação por telefone: POST /v1/convai/twilio/outbound-call ou /v1/convai/sip-trunk/outbound-call
  (obrigatórios: agent_id, agent_phone_number_id, to_number).
- Resultado: webhook "post_call_transcription" / "call_initiation_failure" configurado no painel
  da ElevenLabs, com assinatura HMAC no cabeçalho ElevenLabs-Signature (t=...,v0=...).
  Se o webhook não chegar, GET /v1/convai/conversations/{id} traz o mesmo conteúdo.
"""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any

import httpx

from .base import CallOutcome, CallRequest, StartedCall

FINISHED = {"done", "failed"}


class ElevenLabsError(RuntimeError):
    pass


class ElevenLabs:
    def __init__(self, api_url: str, api_key: str, transport: httpx.BaseTransport | None = None,
                 timeout: float = 30.0):
        # Sem chave no .env, o proxy do ambiente pode injetar a credencial; mandamos um valor neutro.
        self.http = httpx.Client(base_url=f"{api_url.rstrip('/')}/v1/convai",
                                 headers={"xi-api-key": api_key or "injected-by-proxy"},
                                 timeout=timeout, transport=transport)

    def _req(self, method: str, url: str, **kw: Any) -> dict:
        resp = self.http.request(method, url, **kw)
        if resp.status_code >= 400:
            raise ElevenLabsError(f"{method} {url} -> {resp.status_code}: {resp.text[:400]}")
        return resp.json() if resp.content else {}

    # ---- ligação --------------------------------------------------------------
    def start_call(self, req: CallRequest) -> StartedCall:
        init = {"dynamic_variables": req.variables}
        if req.telephony == "whatsapp":
            data = self._req("POST", "/whatsapp/outbound-call", json={
                "agent_id": req.agent_id,
                "whatsapp_phone_number_id": req.phone_number_id,
                "whatsapp_user_id": req.to_number.lstrip("+"),
                "whatsapp_call_permission_request_template_name": req.permission_template,
                "whatsapp_call_permission_request_template_language_code": req.template_language,
                "conversation_initiation_client_data": init,
            })
        else:
            path = "/twilio/outbound-call" if req.telephony == "twilio" else "/sip-trunk/outbound-call"
            data = self._req("POST", path, json={
                "agent_id": req.agent_id,
                "agent_phone_number_id": req.phone_number_id,
                "to_number": req.to_number,
                "conversation_initiation_client_data": init,
            })
        if data.get("success") is False or not data.get("conversation_id"):
            raise ElevenLabsError(f"ligação recusada: {data.get('message') or data}")
        return StartedCall(provider_call_id=str(data["conversation_id"]), raw=data)

    def get_outcome(self, provider_call_id: str) -> CallOutcome:
        return parse_conversation(self._req("GET", f"/conversations/{provider_call_id}"))

    # ---- consulta (comando "elevenlabs check") --------------------------------
    def agents(self) -> list[dict]:
        return self._req("GET", "/agents").get("agents") or []

    def phone_numbers(self) -> list[dict]:
        resp = self.http.get("/phone-numbers")
        if resp.status_code >= 400:
            raise ElevenLabsError(f"GET /phone-numbers -> {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        return data if isinstance(data, list) else data.get("phone_numbers") or []


# ---- webhook ------------------------------------------------------------------
def verify_signature(raw_body: bytes, header: str | None, secret: str,
                     tolerance_secs: int = 30 * 60, now: float | None = None) -> bool:
    if not header:
        return False
    parts = dict(p.split("=", 1) for p in header.split(",") if "=" in p)
    ts, sig = parts.get("t"), parts.get("v0")
    if not ts or not sig or not ts.isdigit():
        return False
    if abs((now or time.time()) - int(ts)) > tolerance_secs:
        return False
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)


def _variables(conv: dict) -> dict[str, str]:
    init = conv.get("conversation_initiation_client_data") or {}
    return {str(k): str(v) for k, v in (init.get("dynamic_variables") or {}).items()}


def _failure_reason(metadata: dict) -> str | None:
    err = metadata.get("error") or {}
    if isinstance(err, dict) and (err.get("reason") or err.get("code")):
        return f"{err.get('reason') or 'erro'} (código {err.get('code')})"
    return metadata.get("termination_reason") or None


def parse_conversation(conv: dict) -> CallOutcome:
    """Converte o corpo de uma conversa da ElevenLabs (webhook `data` ou GET) num resultado."""
    transcript = [(str(t.get("role") or "?"), str(t.get("message") or "").strip())
                  for t in conv.get("transcript") or []]
    transcript = [(r, m) for r, m in transcript if m]
    answered = any(role == "user" for role, _ in transcript)
    analysis = conv.get("analysis") or {}
    metadata = conv.get("metadata") or {}
    raw_status = str(conv.get("status") or "")
    data = {}
    for key, item in (analysis.get("data_collection_results") or {}).items():
        value = item.get("value") if isinstance(item, dict) else item
        if value not in (None, ""):
            data[str(key)] = str(value)
    if answered:
        status = "done"
    elif raw_status == "failed" and metadata.get("error"):
        status = "failed"
    else:
        status = "no_answer"
    return CallOutcome(
        provider_call_id=str(conv.get("conversation_id") or ""),
        answered=answered,
        finished=raw_status in FINISHED,
        status=status,
        success=analysis.get("call_successful"),
        summary=str(analysis.get("transcript_summary") or "").strip(),
        duration_secs=metadata.get("call_duration_secs"),
        transcript=transcript,
        data=data,
        failure_reason=_failure_reason(metadata),
        variables=_variables(conv),
    )


def parse_webhook(payload: dict) -> CallOutcome | None:
    """None para eventos que não interessam (ex.: post_call_audio)."""
    kind = payload.get("type")
    data = payload.get("data") or {}
    if kind == "post_call_transcription":
        return parse_conversation(data)
    if kind == "call_initiation_failure":
        reason = str(data.get("failure_reason") or "unknown")
        return CallOutcome(
            provider_call_id=str(data.get("conversation_id") or ""), answered=False, finished=True,
            status="no_answer" if reason in ("busy", "no-answer", "no_answer") else "failed",
            success=None, summary="", duration_secs=0, transcript=[], data={},
            failure_reason=reason, variables=_variables(data),
        )
    return None
