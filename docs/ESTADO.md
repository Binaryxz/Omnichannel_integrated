# Estado do projeto

Atualize este arquivo no fim de cada sessão (mais recente em cima).

## 2026-11-28: canal 1, ligações pelo Chatwoot

**Feito**
- Plugin de ligações (`src/omnichannel/`): fila em SQLite, regras de bloqueio e horário,
  ElevenLabs (Twilio ou SIP), resultado gravado no Chatwoot (nota privada com resumo, dados
  coletados e transcrição; etiquetas `ligacao-*`; atributos `ultima_ligacao_*`), novas tentativas,
  consulta direta à ElevenLabs quando o webhook não chega, disparo em lote por etiqueta.
- Perfis: `binary_br` (agent_monitor, conta 2, caixas 66/107/58), `europa` (conta 8, caixa 101,
  desligado, exige consentimento para voz), `core` (desligado pela regra do repositório).
- Prompts dos agentes de voz em `prompts/binary_br.md` e `prompts/europa.md`.
- 19 testes passando. `omnichannel check` conecta na ElevenLabs.

**Situação encontrada**
- Conta ElevenLabs conectada à sessão: 0 agentes e 0 números de telefone.
- O Chatwoot (`chat.binaryxz.com`) está bloqueado pela rede da sessão na nuvem; falta liberar
  o host no ambiente e o token da API.

**Pendências (decisões do usuário)**
1. Telefonia: conta Twilio com número +55, ou SIP de uma operadora brasileira? Depois, importar o
   número no painel da ElevenLabs e pôr o `phone_number_id` no perfil.
2. Criar o agente de voz na ElevenLabs com `prompts/binary_br.md` (voz em pt-BR) e pôr o `agent_id`.
3. Conferir a conta e as caixas do Chatwoot no perfil `binary_br` (o `.env.example` do
   agent_monitor diz conta 1; o roteiro da Aline diz conta 2, caixas 66, 107 e 58).
4. Onde o serviço vai rodar (precisa de URL pública para os webhooks). Depois: webhook no
   Chatwoot (`/webhooks/chatwoot?token=...`, eventos conversation_updated e message_created) e
   webhook post-call na ElevenLabs (`/webhooks/elevenlabs`).
5. Core: ligar ou não (contraria a regra atual "só WhatsApp e e-mail").
6. Integração dentro de cada agente (ex.: no agent_monitor, quando o lead pede ligação, colocar
   a etiqueta `ligar` em vez de só avisar a equipe).

**Próximos canais**
- LinkedIn e e-mail: mesmo formato (perfil por agente, fila, regras, resultado no Chatwoot).
  Criar `src/omnichannel/linkedin/` e `src/omnichannel/email/` seguindo `voice/`.
