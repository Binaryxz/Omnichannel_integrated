"""Conector próprio: ligação simulada de ponta a ponta, com áudio WebRTC de verdade (aiortc).

"Meta" = um RTCPeerConnection local que responde à nossa oferta e toca um tom (o cliente falando).
"ElevenLabs" = WebSocket falso que devolve a fala do agente e depois encerra (como o end_call).
"""
from __future__ import annotations

import asyncio
import base64
import fractions
import hashlib
import hmac
import json
import math
import time

import av
import httpx
import numpy as np
import pytest
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import MediaStreamError, MediaStreamTrack

from omnichannel import meta as meta_api
from omnichannel.gateway.agent_ws import audio_rate
from omnichannel.gateway.provider import GatewayProvider, RoutingProvider
from omnichannel.voice.base import CallRequest


class ToneTrack(MediaStreamTrack):
    """O "cliente" falando: tom de 440 Hz, 48 kHz, em tempo real."""
    kind = "audio"

    def __init__(self):
        super().__init__()
        self._ts = 0
        self._start = None

    async def recv(self):
        rate, n = 48000, 960
        if self._start is None:
            self._start = time.time()
        else:
            wait = self._start + self._ts / rate - time.time()
            if wait > 0:
                await asyncio.sleep(wait)
        t = (np.arange(n) + self._ts) / rate
        data = (np.sin(2 * math.pi * 440 * t) * 8000).astype(np.int16).reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(data, format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = rate, self._ts, fractions.Fraction(1, rate)
        self._ts += n
        return frame


class FakeAgentWS:
    """WebSocket da ElevenLabs: metadados, 1,5 s de fala do agente, encerra depois de `talk` s."""

    def __init__(self, talk: float = 3.0):
        self.sent: list[dict] = []
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.talk = talk
        self.closed = False

    async def send(self, raw):
        msg = json.loads(raw)
        self.sent.append(msg)
        if msg.get("type") == "conversation_initiation_client_data":
            await self.inbox.put(json.dumps({"type": "conversation_initiation_metadata",
                                             "conversation_initiation_metadata_event": {
                                                 "conversation_id": "conv_teste",
                                                 "agent_output_audio_format": "pcm_16000",
                                                 "user_input_audio_format": "pcm_16000"}}))
            t = np.arange(24000) / 16000
            pcm = (np.sin(2 * math.pi * 300 * t) * 9000).astype(np.int16).tobytes()
            for i in range(0, len(pcm), 3200):
                await self.inbox.put(json.dumps({"type": "audio", "audio_event": {
                    "audio_base_64": base64.b64encode(pcm[i:i + 3200]).decode(), "event_id": i}}))
            await self.inbox.put(json.dumps({"type": "ping", "ping_event": {"event_id": 7}}))
            asyncio.get_running_loop().call_later(self.talk, self.inbox.put_nowait, None)

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.inbox.get()
        if item is None:
            self.closed = True
            raise StopAsyncIteration
        return item

    async def close(self):
        self.closed = True
        self.inbox.put_nowait(None)

    @property
    def user_audio_bytes(self) -> int:
        return sum(len(base64.b64decode(m["user_audio_chunk"])) for m in self.sent if "user_audio_chunk" in m)


def el_transport():
    def handler(request: httpx.Request):
        if request.url.path.endswith("/get-signed-url"):
            return httpx.Response(200, json={"signed_url": "wss://fake/agent"})
        return httpx.Response(200, json={
            "conversation_id": "conv_teste", "status": "done",
            "transcript": [{"role": "agent", "message": "Oi!"}, {"role": "user", "message": "Oi, pode falar"}],
            "metadata": {"call_duration_secs": 3},
            "analysis": {"call_successful": "success", "transcript_summary": "Conversou.",
                         "data_collection_results": {"interesse": {"value": "sim"}}}})
    return httpx.MockTransport(handler)


@pytest.mark.timeout(60)
def test_call_end_to_end_with_real_webrtc_audio(monkeypatch):
    async def scenario():
        ws = FakeAgentWS(talk=3.0)
        offers, terminated, outcomes = [], [], []
        monkeypatch.setattr(meta_api, "start_call", lambda meta, phone, wa, sdp: offers.append(sdp) or "wacid.TESTE")
        monkeypatch.setattr(meta_api, "terminate_call", lambda meta, phone, cid: terminated.append(cid))

        async def connect(url):
            assert url == "wss://fake/agent"
            return ws

        gw = GatewayProvider(el_api_url="https://el.test", el_api_key="k", meta_for=lambda _p: None,
                             on_outcome=outcomes.append, connect=connect, ice_servers=[],
                             el_transport=el_transport(), analysis_wait=5)
        gw.attach_loop(asyncio.get_running_loop())
        call_id = await gw.start_call_async(CallRequest(
            agent_id="agent_x", phone_number_id="1177", telephony="meta", to_number="+5511970642908",
            variables={"nome": "Maria"}))
        assert call_id == "wacid.TESTE" and "opus" in offers[0].lower()

        # lado da "Meta": o cliente atende
        customer = RTCPeerConnection()
        customer.addTrack(ToneTrack())
        heard = {"frames": 0, "loud": 0}

        @customer.on("track")
        def on_track(track):
            async def listen():
                while True:
                    try:
                        frame = await track.recv()
                    except MediaStreamError:
                        return
                    heard["frames"] += 1
                    if np.abs(frame.to_ndarray()).max() > 1000:
                        heard["loud"] += 1
            asyncio.ensure_future(listen())

        await customer.setRemoteDescription(RTCSessionDescription(sdp=offers[0], type="offer"))
        await customer.setLocalDescription(await customer.createAnswer())
        handled = await gw.handle_events(meta_api.call_events({"entry": [{"changes": [{"field": "calls", "value": {
            "metadata": {"phone_number_id": "1177"},
            "calls": [{"id": "wacid.TESTE", "event": "connect",
                       "session": {"sdp_type": "answer", "sdp": customer.localDescription.sdp}}]}}]}]}))
        assert handled == ["wacid.TESTE:connect"]

        for _ in range(150):                      # agente encerra em ~3 s; resultado chega depois
            if outcomes:
                break
            await asyncio.sleep(0.1)
        await customer.close()
        return ws, terminated, outcomes, heard, gw

    ws, terminated, outcomes, heard, gw = asyncio.run(scenario())
    init = ws.sent[0]
    assert init["type"] == "conversation_initiation_client_data" and init["dynamic_variables"]["nome"] == "Maria"
    assert {"type": "pong", "event_id": 7} in ws.sent
    assert ws.user_audio_bytes > 16000            # mais de 0,5 s da voz do cliente chegou ao agente
    assert heard["loud"] > 10                     # a fala do agente chegou ao cliente
    assert terminated == ["wacid.TESTE"]          # o conector desligou na Meta quando o agente encerrou
    out = outcomes[0]
    assert out.provider_call_id == "wacid.TESTE" and out.status == "done" and out.data == {"interesse": "sim"}
    assert gw.get_outcome("wacid.TESTE").finished and "wacid.TESTE" not in gw.calls


def test_unanswered_call_reports_no_answer(monkeypatch):
    async def scenario():
        outcomes = []
        monkeypatch.setattr(meta_api, "start_call", lambda *a: "wacid.X")
        monkeypatch.setattr(meta_api, "terminate_call", lambda *a: None)
        gw = GatewayProvider(el_api_url="https://el.test", el_api_key="k", meta_for=lambda _p: None,
                             on_outcome=outcomes.append, ice_servers=[], el_transport=el_transport())
        gw.attach_loop(asyncio.get_running_loop())
        await gw.start_call_async(CallRequest(agent_id="a", phone_number_id="1", telephony="meta",
                                              to_number="+5511999990000"))
        assert gw.get_outcome("wacid.X").finished is False
        await gw.handle_events([{"call_id": "wacid.X", "event": "status", "status": "REJECTED"}])
        return outcomes

    out = asyncio.run(scenario())[0]
    assert out.status == "no_answer" and not out.answered and "REJECTED" in out.failure_reason


def test_routing_provider():
    class EL:
        def start_call(self, req):
            return "el"

        def get_outcome(self, pid):
            return "el-outcome"

        def agents(self):
            return []

    class GW:
        def start_call(self, req):
            return "gw"

        def get_outcome(self, pid):
            return "gw-outcome"

    r = RoutingProvider(EL(), GW())
    mk = lambda t: CallRequest(agent_id="a", phone_number_id="p", telephony=t, to_number="+55")
    assert r.start_call(mk("meta")) == "gw" and r.start_call(mk("whatsapp")) == "el"
    assert r.get_outcome("wacid.1") == "gw-outcome" and r.get_outcome("conv_1") == "el-outcome"
    assert r.agents() == []


def test_meta_webhook_parsing_and_signature():
    payload = {"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": "1177"},
        "calls": [{"id": "wacid.A", "event": "terminate", "status": "COMPLETED", "duration": 42}],
        "statuses": [{"id": "wacid.A", "type": "call", "status": "RINGING", "recipient_id": "5511"}],
        "messages": [{"from": "5511970642908", "type": "interactive", "interactive": {
            "type": "call_permission_reply", "call_permission_reply": {"response": "accept"}}}]}}]}]}
    events = meta_api.call_events(payload)
    assert events[0]["event"] == "terminate" and events[0]["duration"] == 42
    assert events[1]["event"] == "status" and events[1]["status"] == "RINGING"
    assert meta_api.permission_replies(payload) == ["5511970642908"]
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(b"segredo", body, hashlib.sha256).hexdigest()
    assert meta_api.verify_webhook_signature(body, sig, "segredo")
    assert not meta_api.verify_webhook_signature(body, sig, "outro")
    assert audio_rate("pcm_24000") == 24000
    with pytest.raises(ValueError):
        audio_rate("ulaw_8000")
