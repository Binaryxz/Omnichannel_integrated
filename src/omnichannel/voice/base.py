"""Contrato de um provedor de voz. Hoje: ElevenLabs. Trocar de provedor = nova classe aqui."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class CallRequest:
    agent_id: str
    phone_number_id: str
    telephony: str          # "whatsapp", "twilio" ou "sip"
    to_number: str          # E.164, ex.: +5511999999999
    variables: dict[str, str] = field(default_factory=dict)
    permission_template: str = ""     # WhatsApp: modelo de pedido de permissão de chamada
    template_language: str = "pt_BR"


@dataclass(frozen=True)
class StartedCall:
    provider_call_id: str   # id da conversa no provedor (liga o resultado de volta à fila)
    raw: dict


@dataclass(frozen=True)
class CallOutcome:
    provider_call_id: str
    answered: bool          # alguém do outro lado falou
    finished: bool          # False = ainda em andamento (consulta de acompanhamento)
    status: str             # done | no_answer | failed
    success: str | None     # avaliação do agente: success | failure | unknown
    summary: str
    duration_secs: int | None
    transcript: list[tuple[str, str]]          # (quem, texto)
    data: dict[str, str]                       # dados coletados pelo agente na ligação
    failure_reason: str | None
    variables: dict[str, str]                  # variáveis enviadas no início (ids do Chatwoot)


class VoiceProvider(Protocol):
    def start_call(self, req: CallRequest) -> StartedCall: ...

    def get_outcome(self, provider_call_id: str) -> CallOutcome: ...
