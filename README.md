# Omnichannel Integrated

Plugin que dá novos canais de contato aos agentes da Binary XZ (`agent_monitor`,
`agent_monitor_core`, `agentic_prospeccao_europa`...). O primeiro canal são as **ligações**: o
pedido sai do **Chatwoot**, a ligação é feita por um agente de voz da **ElevenLabs** e o resultado
volta para a mesma conversa do Chatwoot. Depois vêm LinkedIn e e-mail, no mesmo formato.

## Como funciona

```
Chatwoot (etiqueta "ligar", nota "/ligar ..." ou POST /calls de um agente)
   │ webhook
   ▼
omnichannel serve ── fila + regras ──▶ ElevenLabs (Twilio ou SIP) ──▶ cliente atende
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

## Instalação

```bash
bash start.sh
```

Isso cria o `.venv`, instala o pacote, cria `.env` e `config/profiles.yaml` a partir dos exemplos,
roda os testes e o `omnichannel check`.

## Configuração, passo a passo

1. **Telefonia.** Um número Twilio ou um tronco SIP. Importe o número no painel da ElevenLabs
   (Agents → Phone numbers) e copie o `phone_number_id` para o perfil.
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
| `binary_br` | agent_monitor | conta 2, caixas 66, 107, 58 | ligado; falta agente e número na ElevenLabs |
| `europa` | agentic_prospeccao_europa | conta 8, caixa 101 | desligado; exige consentimento para voz |
| `core` | agent_monitor_core | conta 1 | desligado: a regra atual é só WhatsApp e e-mail |

## Testes

```bash
.venv/bin/pytest -q
```
