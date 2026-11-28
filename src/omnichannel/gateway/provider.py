"""Provedor de voz "meta": o plugin pede a ligação, o conector liga pela Meta e o agente fala.

O serviço do plugin roda em threads; as ligações rodam no loop asyncio do servidor. start_call()
(síncrono) agenda a ligação no loop; os webhooks da Meta chegam em handle_events() (assíncrono);
no fim, on_outcome() (síncrono) recebe o resultado para gravar no Chatwoot.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from typing import Callable

import httpx

from .. import meta as meta_api
from ..voice.base import CallOutcome, CallRequest, StartedCall
from ..voice.elevenlabs import parse_conversation
from .agent_ws import Connector, signed_url
from .bridge import CallBridge

log = logging.getLogger("omnichannel.gateway")


class GatewayProvider:
    def __init__(self, *, el_api_url: str, el_api_key: str, meta_for: Callable[[str], meta_api.Meta],
                 on_outcome: Callable[[CallOutcome], object] | None = None,
                 connect: Connector | None = None, ice_servers: list[str] | None = None,
                 el_transport: httpx.BaseTransport | None = None, analysis_wait: float = 90.0):
        self.el_api_url = el_api_url
        self.el_api_key = el_api_key
        self.meta_for = meta_for          # phone_number_id -> cliente Meta com o token certo
        self.on_outcome = on_outcome
        self.connect = connect
        self.ice_servers = ice_servers
        self.el_transport = el_transport
        self.analysis_wait = analysis_wait
        self.loop: asyncio.AbstractEventLoop | None = None
        self.calls: dict[str, CallBridge] = {}
        self.finished: dict[str, CallOutcome] = {}

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    # ---- VoiceProvider ---------------------------------------------------------------
    def start_call(self, req: CallRequest) -> StartedCall:
        if self.loop is None:
            raise RuntimeError("o conector de voz só liga com o servidor rodando (omnichannel serve)")
        fut = asyncio.run_coroutine_threadsafe(self.start_call_async(req), self.loop)
        call_id = fut.result(timeout=60)
        return StartedCall(provider_call_id=call_id, raw={"via": "meta"})

    def get_outcome(self, provider_call_id: str) -> CallOutcome:
        if provider_call_id in self.finished:
            return self.finished[provider_call_id]
        finished = provider_call_id not in self.calls
        return CallOutcome(provider_call_id=provider_call_id, answered=False, finished=finished,
                           status="failed", success=None, summary="", duration_secs=0, transcript=[],
                           data={}, failure_reason="conector reiniciado durante a ligação" if finished else None,
                           variables={})

    # ---- assíncrono ------------------------------------------------------------------
    async def start_call_async(self, req: CallRequest) -> str:
        meta = self.meta_for(req.phone_number_id)
        wa_id = req.to_number.lstrip("+")
        bridge = CallBridge(
            variables=req.variables,
            meta_start=lambda sdp: meta_api.start_call(meta, req.phone_number_id, wa_id, sdp),
            meta_terminate=lambda cid: meta_api.terminate_call(meta, req.phone_number_id, cid),
            agent_url=lambda: signed_url(self.el_api_url, self.el_api_key, req.agent_id, self.el_transport),
            on_finish=self._finished, connect=self.connect, ice_servers=self.ice_servers)
        call_id = await bridge.start()
        self.calls[call_id] = bridge
        log.warning("ligação %s chamando %s", call_id, req.to_number)
        return call_id

    async def handle_events(self, events: list[dict]) -> list[str]:
        handled = []
        for ev in events:
            bridge = self.calls.get(ev.get("call_id") or "")
            if bridge is None:
                continue
            kind, status = ev.get("event"), str(ev.get("status") or "").upper()
            if kind == "connect" and ev.get("sdp"):
                await bridge.on_answer(ev["sdp"])
            elif kind == "terminate":
                await bridge.on_terminate(status or None)
            elif kind == "status" and status in ("REJECTED", "FAILED"):
                await bridge.on_terminate(status)
            else:
                continue
            handled.append(f"{ev['call_id']}:{kind}")
        return handled

    async def _finished(self, bridge: CallBridge) -> None:
        outcome = await asyncio.to_thread(self._build_outcome, bridge)
        self.finished[bridge.call_id] = outcome
        self.calls.pop(bridge.call_id, None)
        if self.on_outcome:
            await asyncio.to_thread(self.on_outcome, outcome)

    def _build_outcome(self, bridge: CallBridge) -> CallOutcome:
        conv = None
        if bridge.conversation_id:
            deadline = time.time() + self.analysis_wait
            with httpx.Client(base_url=self.el_api_url, timeout=15.0, transport=self.el_transport,
                              headers={"xi-api-key": self.el_api_key or "injected-by-proxy"}) as http:
                while time.time() < deadline:
                    try:
                        conv = http.get(f"/v1/convai/conversations/{bridge.conversation_id}").json()
                    except Exception as exc:
                        log.warning("não li a conversa %s: %s", bridge.conversation_id, exc)
                    if conv and conv.get("status") in ("done", "failed"):
                        break
                    time.sleep(3)
        if conv:
            out = parse_conversation(conv)
            return dataclasses.replace(out, provider_call_id=bridge.call_id, finished=True,
                                       duration_secs=out.duration_secs or bridge.duration,
                                       failure_reason=out.failure_reason or bridge.end_reason)
        status = "no_answer" if not bridge.answered else "failed"
        if bridge.meta_status in ("FAILED",):
            status = "failed"
        return CallOutcome(provider_call_id=bridge.call_id, answered=bridge.answered, finished=True,
                           status=status, success=None, summary="", duration_secs=bridge.duration,
                           transcript=[], data={}, failure_reason=bridge.end_reason,
                           variables=dict(bridge.variables))


class RoutingProvider:
    """Escolhe o provedor pelo tipo de ligação do perfil: "meta" vai pelo conector próprio."""

    def __init__(self, elevenlabs, gateway: GatewayProvider | None):
        self.elevenlabs = elevenlabs
        self.gateway = gateway

    def start_call(self, req: CallRequest) -> StartedCall:
        if req.telephony == "meta":
            if self.gateway is None:
                raise RuntimeError("conector de voz desligado")
            return self.gateway.start_call(req)
        return self.elevenlabs.start_call(req)

    def get_outcome(self, provider_call_id: str) -> CallOutcome:
        if provider_call_id.startswith("wacid.") and self.gateway is not None:
            return self.gateway.get_outcome(provider_call_id)
        return self.elevenlabs.get_outcome(provider_call_id)

    def __getattr__(self, name):              # agents(), phone_numbers() do comando check
        return getattr(self.elevenlabs, name)
