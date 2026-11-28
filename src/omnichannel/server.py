"""Servidor HTTP do plugin.

  GET  /health
  POST /webhooks/chatwoot?token=...   eventos do Chatwoot (etiqueta "ligar" ou nota privada "/ligar ...")
  POST /webhooks/elevenlabs           resultado das ligações (assinatura HMAC)
  GET  /webhooks/meta                 verificação do webhook do app da Meta
  POST /webhooks/meta                 eventos de chamada (conector próprio) e respostas de permissão
  POST /calls                         pedido de ligação vindo de um agente (Authorization: Bearer ...)
  GET  /calls                         últimas ligações da fila (Authorization: Bearer ...)
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import threading
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from . import meta as meta_api
from .service import VoiceService
from .voice.elevenlabs import parse_webhook, verify_signature

log = logging.getLogger("omnichannel.server")

COMMAND = "/ligar"


class CallIn(BaseModel):
    account_id: int
    conversation_id: int
    reason: str = ""


def trigger_from_chatwoot(payload: dict[str, Any], trigger_label: str) -> tuple[int, int, int | None, str] | None:
    """(conta, conversa, caixa, motivo) quando o evento pede ligação; senão None."""
    event = payload.get("event")
    account_id = (payload.get("account") or {}).get("id")
    if event in ("conversation_updated", "conversation_created"):
        if trigger_label not in (payload.get("labels") or []):
            return None
        attrs = payload.get("custom_attributes") or {}
        reason = str(attrs.get("motivo_ligacao") or "pedido pela etiqueta no Chatwoot")
        return int(account_id), int(payload["id"]), payload.get("inbox_id"), reason
    if event == "message_created" and payload.get("private"):
        content = (payload.get("content") or "").strip()
        if not content.lower().startswith(COMMAND):
            return None
        conv = payload.get("conversation") or {}
        reason = content[len(COMMAND):].strip() or "pedido por nota no Chatwoot"
        return int(account_id), int(conv["id"]), conv.get("inbox_id"), reason
    return None


def create_app(service: VoiceService, run_scheduler: bool = True) -> FastAPI:
    settings = service.settings
    lock = threading.RLock()
    stop = threading.Event()

    def guarded(fn, *args, **kw):
        with lock:
            try:
                return fn(*args, **kw)
            except Exception:
                log.exception("erro em %s", getattr(fn, "__name__", fn))
                raise

    def loop() -> None:
        while not stop.wait(settings.scheduler_interval_seconds):
            try:
                guarded(service.tick)
            except Exception:
                pass

    gateway = getattr(service, "gateway", None)
    if gateway is not None:
        gateway.on_outcome = lambda outcome: guarded(service.handle_outcome, outcome)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if gateway is not None:
            gateway.attach_loop(asyncio.get_running_loop())
        thread = None
        if run_scheduler:
            thread = threading.Thread(target=loop, name="omnichannel-scheduler", daemon=True)
            thread.start()
        log.warning("Plugin de ligações ativo (CALL_MODE=%s)", settings.mode)
        yield
        stop.set()

    app = FastAPI(title="Omnichannel · Ligações", lifespan=lifespan)

    def require_api_token(request: Request) -> None:
        expected = settings.api_token
        got = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not expected or not hmac.compare_digest(got, expected):
            raise HTTPException(401, "token inválido")

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "mode": settings.mode,
                "profiles": {p.name: ("pronto" if p.ready else "ligado, falta configurar" if p.enabled else "desligado")
                             for p in service.profiles.items}}

    @app.post("/webhooks/chatwoot")
    async def chatwoot_webhook(request: Request, background: BackgroundTasks) -> dict:
        token = settings.chatwoot_webhook_token
        if not token or not hmac.compare_digest(request.query_params.get("token", ""), token):
            raise HTTPException(401, "token inválido")
        payload = await request.json()
        found = trigger_from_chatwoot(payload, service.labels.trigger)
        if found is None:
            return {"ignored": payload.get("event")}
        account_id, conversation_id, inbox_id, reason = found
        background.add_task(guarded, service.request_call, account_id, conversation_id, reason,
                            "chatwoot", inbox_id)
        return {"accepted": conversation_id}

    @app.post("/webhooks/elevenlabs")
    async def elevenlabs_webhook(request: Request) -> dict:
        raw = await request.body()
        secret = settings.elevenlabs_webhook_secret
        if not secret or not verify_signature(raw, request.headers.get("elevenlabs-signature"), secret):
            raise HTTPException(401, "assinatura inválida")
        outcome = parse_webhook(json.loads(raw))
        if outcome is None:
            return {"ignored": "evento sem resultado"}
        return guarded(service.handle_outcome, outcome)

    @app.get("/webhooks/meta")
    def meta_verify(request: Request):
        q = request.query_params
        if (q.get("hub.mode") == "subscribe" and settings.meta_verify_token
                and hmac.compare_digest(q.get("hub.verify_token", ""), settings.meta_verify_token)):
            return PlainTextResponse(q.get("hub.challenge", ""))
        raise HTTPException(403, "token de verificação inválido")

    @app.post("/webhooks/meta")
    async def meta_webhook(request: Request, background: BackgroundTasks) -> dict:
        raw = await request.body()
        if not settings.meta_app_secret or not meta_api.verify_webhook_signature(
                raw, request.headers.get("x-hub-signature-256"), settings.meta_app_secret):
            raise HTTPException(401, "assinatura inválida")
        payload = json.loads(raw)
        handled = []
        if gateway is not None:
            handled = await gateway.handle_events(meta_api.call_events(payload))
        for wa_id in meta_api.permission_replies(payload):
            background.add_task(guarded, service.permission_granted, wa_id)
            handled.append(f"permissao:{wa_id[-4:]}")
        return {"handled": handled}

    @app.post("/calls")
    def create_call(body: CallIn, request: Request) -> dict:
        require_api_token(request)
        return guarded(service.request_call, body.account_id, body.conversation_id, body.reason, "api")

    @app.get("/calls")
    def list_calls(request: Request, limit: int = 50) -> list[dict]:
        require_api_token(request)
        return [dict(r) for r in service.store.recent(min(limit, 500))]

    return app
