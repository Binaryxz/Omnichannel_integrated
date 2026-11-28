"""Conversa em tempo real com o agente da ElevenLabs (WebSocket do Agents Platform).

Protocolo:
  → {"type": "conversation_initiation_client_data", "dynamic_variables": {...}}
  ← {"type": "conversation_initiation_metadata", "conversation_initiation_metadata_event":
        {"conversation_id", "agent_output_audio_format": "pcm_16000", "user_input_audio_format": ...}}
  ← {"type": "audio", "audio_event": {"audio_base_64", "event_id"}}   fala do agente
  ← {"type": "interruption", ...}                                     cliente interrompeu: limpar fila
  ← {"type": "ping", "ping_event": {"event_id"}}  → {"type": "pong", "event_id"}
  → {"user_audio_chunk": "<base64 PCM 16 bits mono>"}                 fala do cliente
O agente encerra a conversa (ferramenta end_call) fechando o WebSocket.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Awaitable, Callable

import httpx

log = logging.getLogger("omnichannel.gateway.agent")

Connector = Callable[[str], Awaitable]   # recebe a URL e devolve um WebSocket já conectado


def audio_rate(fmt: str | None, default: int = 16000) -> int:
    """'pcm_16000' → 16000. Só PCM é aceito (o agente deve estar configurado em pcm_*)."""
    if fmt and fmt.startswith("pcm_") and fmt[4:].isdigit():
        return int(fmt[4:])
    if fmt:
        raise ValueError(f"formato de áudio do agente não suportado: {fmt} (configure pcm_16000)")
    return default


def signed_url(api_url: str, api_key: str, agent_id: str, transport: httpx.BaseTransport | None = None) -> str:
    with httpx.Client(base_url=api_url, headers={"xi-api-key": api_key or "injected-by-proxy"},
                      timeout=15.0, transport=transport) as http:
        resp = http.get("/v1/convai/conversation/get-signed-url", params={"agent_id": agent_id})
        resp.raise_for_status()
        return resp.json()["signed_url"]


async def _default_connect(url: str):
    import websockets
    return await websockets.connect(url, max_size=None, ping_interval=None)


class AgentSession:
    def __init__(self, url: str, variables: dict[str, str],
                 on_audio: Callable[[bytes], None], on_interrupt: Callable[[], None],
                 connect: Connector | None = None):
        self.url = url
        self.variables = variables
        self.on_audio = on_audio
        self.on_interrupt = on_interrupt
        self._connect = connect or _default_connect
        self.ws = None
        self.conversation_id: str | None = None
        self.output_rate = 16000
        self.input_rate = 16000
        self.ready = asyncio.Event()
        self.closed = asyncio.Event()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self.ws = await self._connect(self.url)
        await self.ws.send(json.dumps({"type": "conversation_initiation_client_data",
                                       "dynamic_variables": self.variables}))
        self._task = asyncio.create_task(self._reader())

    async def _reader(self) -> None:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                kind = msg.get("type")
                if kind == "conversation_initiation_metadata":
                    meta = msg.get("conversation_initiation_metadata_event") or {}
                    self.conversation_id = meta.get("conversation_id")
                    self.output_rate = audio_rate(meta.get("agent_output_audio_format"))
                    self.input_rate = audio_rate(meta.get("user_input_audio_format"))
                    self.ready.set()
                elif kind == "audio":
                    event = msg.get("audio_event") or {}
                    if event.get("audio_base_64"):
                        self.on_audio(base64.b64decode(event["audio_base_64"]))
                elif kind == "interruption":
                    self.on_interrupt()
                elif kind == "ping":
                    event_id = (msg.get("ping_event") or {}).get("event_id")
                    await self.ws.send(json.dumps({"type": "pong", "event_id": event_id}))
        except Exception as exc:  # conexão caiu: a ligação termina
            log.info("conversa com o agente encerrada: %s", exc)
        finally:
            self.ready.set()
            self.closed.set()

    async def send_audio(self, pcm: bytes) -> None:
        if self.ws is not None and not self.closed.is_set():
            try:
                await self.ws.send(json.dumps({"user_audio_chunk": base64.b64encode(pcm).decode()}))
            except Exception:
                self.closed.set()

    async def close(self) -> None:
        if self.ws is not None:
            try:
                await self.ws.close()
            except Exception:
                pass
        if self._task:
            await asyncio.gather(self._task, return_exceptions=True)
        self.closed.set()
