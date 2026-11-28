"""Plugin omnichannel dos agentes Binary XZ.

Canal implementado: ligações (voz) disparadas pelo Chatwoot e feitas por um agente de voz da
ElevenLabs. Próximos canais: LinkedIn e e-mail, no mesmo formato (perfil por agente, fila,
regras de bloqueio e resultado gravado de volta na conversa do Chatwoot).
"""
from .client import request_call

__all__ = ["request_call"]
__version__ = "0.1.0"
