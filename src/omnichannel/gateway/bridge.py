"""Uma ligação: WebRTC com a Meta de um lado, agente da ElevenLabs do outro.

Fluxo: start() cria a oferta WebRTC e pede a ligação à Meta → o cliente atende e a Meta manda a
resposta (webhook "connect") → on_answer() abre o agente e liga o áudio nos dois sentidos →
termina quando o cliente desliga (webhook "terminate"), o agente encerra (end_call), não atendem a
tempo ou passa da duração máxima.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

from aiortc import RTCConfiguration, RTCIceServer, RTCPeerConnection, RTCSessionDescription

from .agent_ws import AgentSession, Connector
from .audio import AgentAudioTrack, pump_inbound

log = logging.getLogger("omnichannel.gateway.bridge")


class CallBridge:
    def __init__(self, *, variables: dict[str, str],
                 meta_start: Callable[[str], str], meta_terminate: Callable[[str], None],
                 agent_url: Callable[[], str], on_finish: Callable[["CallBridge"], Awaitable[None]],
                 connect: Connector | None = None, ice_servers: list[str] | None = None,
                 answer_timeout: float = 60.0, max_duration: float = 20 * 60):
        self.variables = variables
        self._meta_start = meta_start
        self._meta_terminate = meta_terminate
        self._agent_url = agent_url
        self._on_finish = on_finish
        self._connect = connect
        self._ice = [RTCIceServer(urls=u) for u in (ice_servers if ice_servers is not None
                                                    else ["stun:stun.l.google.com:19302"])]
        self.answer_timeout = answer_timeout
        self.max_duration = max_duration
        self.call_id: str | None = None
        self.state = "created"            # created → ringing → connected → ended
        self.answered = False
        self.end_reason: str | None = None
        self.meta_status: str | None = None
        self.started_at: float | None = None
        self.connected_at: float | None = None
        self.agent: AgentSession | None = None
        self.out_track = AgentAudioTrack()
        self.pc: RTCPeerConnection | None = None
        self._in_track = None
        self._tasks: list[asyncio.Task] = []
        self._ended = asyncio.Event()

    @property
    def conversation_id(self) -> str | None:
        return self.agent.conversation_id if self.agent else None

    @property
    def duration(self) -> int:
        return int(time.time() - self.connected_at) if self.connected_at else 0

    async def start(self) -> str:
        self.pc = RTCPeerConnection(RTCConfiguration(iceServers=self._ice))
        self.pc.addTrack(self.out_track)

        @self.pc.on("track")
        def _on_track(track):
            if track.kind == "audio":
                self._in_track = track

        await self.pc.setLocalDescription(await self.pc.createOffer())
        self.call_id = await asyncio.to_thread(self._meta_start, self.pc.localDescription.sdp)
        self.state = "ringing"
        self.started_at = time.time()
        self._tasks.append(asyncio.create_task(self._ring_timeout()))
        return self.call_id

    async def _ring_timeout(self) -> None:
        await asyncio.sleep(self.answer_timeout)
        if self.state == "ringing":
            await self.end("não atendeu a tempo")

    async def on_answer(self, sdp: str) -> None:
        if self.state != "ringing":
            return
        await self.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="answer"))
        self.state = "connected"
        self.answered = True
        self.connected_at = time.time()
        try:
            url = await asyncio.to_thread(self._agent_url)
            self.agent = AgentSession(url, self.variables, on_audio=self.out_track.feed,
                                      on_interrupt=self.out_track.clear, connect=self._connect)
            await self.agent.start()
            await asyncio.wait_for(self.agent.ready.wait(), 15)
        except Exception as exc:
            log.exception("não consegui abrir o agente")
            await self.end(f"agente indisponível: {exc}")
            return
        self.out_track.set_rate(self.agent.output_rate)
        self._tasks.append(asyncio.create_task(self._pump()))
        self._tasks.append(asyncio.create_task(self._watch()))

    async def _pump(self) -> None:
        for _ in range(100):                      # a faixa do cliente chega junto com a resposta
            if self._in_track is not None:
                break
            await asyncio.sleep(0.05)
        if self._in_track is None:
            log.warning("ligação %s sem áudio do cliente", self.call_id)
            return
        await pump_inbound(self._in_track, lambda: self.agent.input_rate, self.agent.send_audio)

    async def _watch(self) -> None:
        deadline = time.time() + self.max_duration
        while not self._ended.is_set():
            if self.agent.closed.is_set():
                for _ in range(100):              # deixa terminar a despedida do agente
                    if self.out_track.pending_ms <= 0:
                        break
                    await asyncio.sleep(0.1)
                await self.end("agente encerrou")
                return
            if time.time() > deadline:
                await self.end("duração máxima")
                return
            await asyncio.sleep(0.2)

    async def on_terminate(self, status: str | None = None) -> None:
        self.meta_status = status
        await self.end(f"ligação encerrada na Meta ({status or 'sem status'})", remote=True)

    async def end(self, reason: str, remote: bool = False) -> None:
        if self._ended.is_set():
            return
        self._ended.set()
        self.end_reason = reason
        previous, self.state = self.state, "ended"
        if not remote and self.call_id and previous in ("ringing", "connected"):
            try:
                await asyncio.to_thread(self._meta_terminate, self.call_id)
            except Exception as exc:
                log.warning("não consegui encerrar a ligação %s na Meta: %s", self.call_id, exc)
        if self.agent:
            await self.agent.close()
        self.out_track.stop()
        if self.pc:
            await self.pc.close()
        current = asyncio.current_task()
        for task in self._tasks:
            if task is not current:
                task.cancel()
        try:
            await self._on_finish(self)
        except Exception:
            log.exception("erro ao registrar o fim da ligação %s", self.call_id)
