"""Áudio entre o WebRTC da Meta e o agente: PCM 16 bits mono nos dois sentidos."""
from __future__ import annotations

import asyncio
import fractions
import time
from typing import Awaitable, Callable

import av
from aiortc.mediastreams import MediaStreamError, MediaStreamTrack

FRAME_MS = 20


class AgentAudioTrack(MediaStreamTrack):
    """Faixa de saída: toca a fala do agente para o cliente, em tempo real (silêncio se vazia)."""
    kind = "audio"

    def __init__(self, rate: int = 16000):
        super().__init__()
        self.rate = rate
        self._buf = bytearray()
        self._start: float | None = None
        self._ts = 0

    def set_rate(self, rate: int) -> None:
        self.rate = rate

    def feed(self, pcm: bytes) -> None:
        self._buf.extend(pcm)

    def clear(self) -> None:
        self._buf.clear()

    @property
    def pending_ms(self) -> float:
        return len(self._buf) / 2 / self.rate * 1000

    async def recv(self) -> av.AudioFrame:
        if self.readyState != "live":
            raise MediaStreamError
        samples = self.rate * FRAME_MS // 1000
        if self._start is None:
            self._start = time.time()
        else:
            wait = self._start + self._ts / self.rate - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
        size = samples * 2
        chunk = bytes(self._buf[:size])
        del self._buf[:size]
        if len(chunk) < size:
            chunk += b"\x00" * (size - len(chunk))
        frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
        frame.planes[0].update(chunk)
        frame.sample_rate = self.rate
        frame.pts = self._ts
        frame.time_base = fractions.Fraction(1, self.rate)
        self._ts += samples
        return frame


async def pump_inbound(track: MediaStreamTrack, rate: Callable[[], int],
                       send: Callable[[bytes], Awaitable[None]], chunk_ms: int = 100) -> None:
    """Lê a fala do cliente (Opus decodificado pelo aiortc), converte para PCM mono e envia em blocos."""
    resampler: av.AudioResampler | None = None
    current_rate = None
    buf = bytearray()
    while True:
        try:
            frame = await track.recv()
        except MediaStreamError:
            break
        if rate() != current_rate:
            current_rate = rate()
            resampler = av.AudioResampler(format="s16", layout="mono", rate=current_rate)
            buf.clear()
        for out in resampler.resample(frame):
            buf.extend(bytes(out.planes[0])[: out.samples * 2])
        block = current_rate * chunk_ms // 1000 * 2
        while len(buf) >= block:
            await send(bytes(buf[:block]))
            del buf[:block]
