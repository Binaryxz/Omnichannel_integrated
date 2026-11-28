"""Conector próprio de voz: liga pela Calling API da Meta (WebRTC) e põe o agente de voz da
ElevenLabs para falar, pela conexão em tempo real do agente (WebSocket).

    Meta (WhatsApp, Opus/DTLS) ⇄ CallBridge (aiortc) ⇄ AgentSession (WebSocket ElevenLabs)

Não depende da integração WhatsApp da ElevenLabs: o número continua no Chatwoot, e o nosso app da
Meta recebe só os eventos de chamada (webhook "calls").
"""
from .agent_ws import AgentSession
from .audio import AgentAudioTrack
from .bridge import CallBridge
from .provider import GatewayProvider

__all__ = ["AgentSession", "AgentAudioTrack", "CallBridge", "GatewayProvider"]
