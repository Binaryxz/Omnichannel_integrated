# Omnichannel Integrated

Plugin que dá novos canais de contato aos agentes da Binary XZ (`agent_monitor`,
`agent_monitor_core`, `agentic_prospeccao_europa`...), a partir do **Chatwoot self-hosted**
(`chat.binaryxz.com`). O primeiro canal é a **ligação pelo WhatsApp**: o pedido sai da conversa do
Chatwoot, o número da própria caixa (WhatsApp Cloud API) liga para o contato, um agente de voz da
**ElevenLabs** conversa, e o resultado volta para a mesma conversa. Depois vêm LinkedIn e e-mail.

Pelo WhatsApp, a empresa só liga para quem deu permissão. Se ainda não deu, o contato recebe o
modelo de pedido de permissão (`permissao_ligacao_v1` na NewSales3) e a ligação sai quando ele
aceitar. Situação de cada número: `omnichannel whatsapp`.

## Como funciona

```
Chatwoot (etiqueta "ligar", nota "/ligar ..." ou POST /calls de um agente)
   │ webhook
   ▼
omnichannel serve ── fila + regras ──▶ ElevenLabs ── WhatsApp (número da caixa) ──▶ cliente atende
   ▲                                          │
   └────── webhook pós-ligação (assinado) ◀────┘
   │
   ▼
Chatwoot: nota privada (resumo, dados coletados, transcrição) + etiqueta + atributos
```

1. **Pedido.** Três formas, todas no mesmo fluxo:
   - etiqueta `ligar` na conversa;
   - nota privada começando com `/ligar` (o resto do texto vira o motivo da ligação);
   - `POST /calls` com `account_id`, `conversation_id` e `reason`, ou, em Python,
     `from omnichannel import request_call`.
2. **Perfil.** A conta e a caixa da conversa escolhem o perfil (`config/profiles.yaml`): qual agente de
   voz, qual número, idioma, horário, países e consentimento exigido. Conversa sem perfil é ignorada.
3. **Regras.** Não liga se a conversa tem `nao-ligar`, se o contato não tem telefone internacional
   (+país), se o país não é permitido, se falta consentimento (quando o perfil exige) ou se acabaram
   as tentativas. Fora do horário, agenda para a próxima abertura.
4. **Ligação.** O agente de voz recebe o nome, a empresa, o motivo e as últimas mensagens da
   conversa (`{{nome}}`, `{{primeiro_nome}}`, `{{empresa}}`, `{{motivo}}`, `{{historico}}`), e
   continua de onde a conversa parou.
5. **Resultado.** Nota privada com duração, avaliação, resumo, dados coletados e transcrição.
   Etiquetas: `ligacao-em-andamento` → `ligacao-feita` / `ligacao-sem-resposta` / `ligacao-falhou` /
   `ligacao-bloqueada`. Se a pessoa pedir para não ligar mais (dado `nao_ligar`), entra `nao-ligar`.
   Sem resposta: nova tentativa depois de `retry_after_minutes`, até `max_attempts`.
6. **Proteções.** Pedido repetido não liga duas vezes; limite de ligações simultâneas por perfil;
   se o webhook da ElevenLabs não chegar, o resultado é consultado direto na API.

`CALL_MODE`: `off` (ignora tudo), `dry-run` (só grava a simulação no Chatwoot) e `on` (liga).

## Conector próprio (`telephony: meta`)

A ligação sai direto pela Calling API da Meta, e o agente da ElevenLabs fala por uma conexão em
tempo real:

```
Plugin ── POST /{número}/calls (oferta WebRTC) ──▶ Meta ──▶ toca no WhatsApp do cliente
   ▲                                                  │ cliente atende
   └──── webhook "calls" (resposta WebRTC) ◀───────────┘
   │
   ├── áudio do cliente (Opus → PCM 16 kHz) ──▶ agente ElevenLabs (WebSocket)
   └── fala do agente (PCM 16 kHz → Opus)   ◀──┘
```

Sem permissão do contato, o plugin manda o modelo de pedido de permissão pela conversa do
Chatwoot e liga quando ele aceitar. Instalação no servidor: `deploy/INSTALAR.md`.

## Instalação

```bash
bash start.sh
```

Isso cria o `.venv`, instala o pacote, cria `.env` e `config/profiles.yaml` a partir dos exemplos,
roda os testes e o `omnichannel check`.

## Configuração, passo a passo

1. **Número WhatsApp.** No perfil, `whatsapp.numbers` liga cada caixa ao `phone_number_id` da Meta.
   Confira com `omnichannel whatsapp`: chamadas `ENABLED` e modelo de permissão aprovado
   (`--ativar` liga as chamadas). Importe a conta WhatsApp no painel da ElevenLabs
   (Agents → WhatsApp → Import) e cadastre uma forma de pagamento na WABA. (Twilio/SIP continuam
   possíveis com `telephony: twilio|sip` e `phone_number_id`.)
2. **Agente de voz.** Crie o agente no painel da ElevenLabs com o texto de `prompts/<perfil>.md`,
   cadastre as variáveis dinâmicas e a coleta de dados (`interesse`, `email`, `periodo_reuniao`,
   `nao_ligar`...). Copie o `agent_id` para o perfil.
3. **Webhook da ElevenLabs.** Em Settings → Webhooks, aponte o "post-call" para
   `https://SEU-SERVIDOR/webhooks/elevenlabs` e coloque o segredo em `ELEVENLABS_WEBHOOK_SECRET`.
   Ative os eventos de transcrição e de falha ao iniciar a ligação.
4. **Webhook do Chatwoot.** Em Configurações → Integrações → Webhooks de cada conta, cadastre
   `https://SEU-SERVIDOR/webhooks/chatwoot?token=CHATWOOT_WEBHOOK_TOKEN` com os eventos
   *Conversa atualizada*, *Conversa criada* e *Mensagem criada*.
5. **Etiquetas no Chatwoot.** Crie `ligar`, `ligacao-em-andamento`, `ligacao-feita`,
   `ligacao-sem-resposta`, `ligacao-falhou`, `ligacao-bloqueada` e `nao-ligar` (e `call-ok` na
   conta da Europa). Opcional: atributos de conversa `ultima_ligacao_status`, `ultima_ligacao_em`,
   `ligacao_tentativas`.
6. Teste com `CALL_MODE=dry-run`, depois `on` com o seu próprio número.

## Comandos

```bash
omnichannel serve --port 8090          # webhooks + fila (agendador a cada minuto)
omnichannel check                      # confere tokens, ElevenLabs, perfis e acesso ao Chatwoot
omnichannel ligar --conta 2 --conversa 12345 --motivo "pediu ligação"
omnichannel disparar --conta 2 --etiqueta campanha-dezembro --motivo "oferta de dezembro" --limite 50
omnichannel fila                       # últimas ligações
omnichannel rodar-fila                 # processa a fila uma vez (cron, se não usar o serve)
omnichannel whatsapp [--ativar]        # chamadas na Meta e modelo de permissão de cada número
```

Docker:

```bash
docker build -t omnichannel . && docker run --env-file .env -v $PWD/data:/data -v $PWD/config:/app/config -p 8090:8090 omnichannel
```

## Usar a partir de um agente

Sem mudar código: o agente coloca a etiqueta `ligar` (os três já falam com o Chatwoot).
Com código:

```python
from omnichannel import request_call  # pip install git+https://github.com/Binaryxz/Omnichannel_integrated
request_call(account_id=2, conversation_id=12345, reason="lead pediu ligação")
```

(`OMNICHANNEL_URL` e `OMNICHANNEL_API_TOKEN` no ambiente do agente.)

## Perfis atuais

| Perfil | Agente | Chatwoot | Situação |
|---|---|---|---|
| `binary_br` | agent_monitor | conta 2, caixas 107 (pronta na Meta) e 66 | ligado; falta o agente de voz e importar o número na ElevenLabs |
| `europa` | agentic_prospeccao_europa | conta 8, caixa 101 | desligado; falta modelo de permissão e ativar chamadas |
| `core` | agent_monitor_core | conta 1 | desligado: a regra atual é só WhatsApp e e-mail |

## Testes

```bash
.venv/bin/pytest -q
```
