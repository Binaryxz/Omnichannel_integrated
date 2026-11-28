# Omnichannel Integrated · memória para qualquer Claude

Responda sempre em português do Brasil. Este repositório é o **plugin omnichannel** dos agentes da
Binary XZ: dá a cada agente novos canais de contato, sem mexer no núcleo de cada um.
Ordem combinada com o usuário (Gabriel): **1. ligações pelo Chatwoot** (feito, em teste) →
**2. LinkedIn** → **3. e-mail**.

## Quando o usuário disser "start"

1. Rode `bash start.sh`. Ele cria o `.venv`, instala o pacote, cria `.env` e
   `config/profiles.yaml` a partir dos exemplos (se não existirem), roda os testes e o
   `omnichannel check` (ElevenLabs, Chatwoot e perfis).
2. Leia, nesta ordem: `docs/ESTADO.md` (onde paramos, decisões e pendências), `README.md`
   (como funciona) e `config/profiles.yaml`.
3. Se os repositórios dos agentes não estiverem na sessão, peça para anexá-los (ou use a
   ferramenta de adicionar repositório): `Binaryxz/agent_monitor`, `Binaryxz/agent_monitor_core`,
   `Binaryxz/Agentic_Prospeccao_europa` e `Binaryxz/Agent` (vazio por enquanto).
4. Mande ao usuário um resumo curto: o que o `check` mostrou, o que está pendente em
   `docs/ESTADO.md` e qual é o próximo passo sugerido. Não comece nada grande sem o OK dele.
5. No fim da sessão, atualize `docs/ESTADO.md` (o que mudou, decisões novas, pendências) e faça
   commit. O container é descartável: o que não estiver no Git se perde.

## Mapa do código

- `src/omnichannel/config.py`: variáveis de ambiente + perfis (`config/profiles.yaml`). Um perfil
  = um agente: conta/caixas do Chatwoot, agente e número da ElevenLabs, idioma, horário,
  países permitidos, tentativas e consentimento.
- `src/omnichannel/service.py`: o fluxo. Pedido → fila → regras → ligação → resultado no Chatwoot.
- `src/omnichannel/policy.py`: bloqueios (nao-ligar, sem telefone, país, consentimento,
  tentativas) e janela de horário.
- `src/omnichannel/store.py`: fila em SQLite (`data/omnichannel.db`).
- `src/omnichannel/voice/`: provedor de voz. Hoje só ElevenLabs (Twilio ou SIP). Outro
  provedor = nova classe com `start_call` e `get_outcome`.
- `src/omnichannel/server.py`: webhooks do Chatwoot e da ElevenLabs, `POST /calls` para os
  agentes, agendador que roda a fila a cada minuto.
- `src/omnichannel/client.py`: `request_call(...)` para os agentes chamarem por HTTP.
- `prompts/`: prompt de cada agente de voz (colar no painel da ElevenLabs).
- `tests/`: `pytest` com Chatwoot e ElevenLabs falsos. Rode sempre antes de commit.

## Como um agente pede ligação (três jeitos, todos dão no mesmo fluxo)

1. Etiqueta `ligar` na conversa do Chatwoot (o agente ou uma pessoa coloca).
2. Nota privada começando com `/ligar motivo...`.
3. `from omnichannel import request_call` / `POST /calls` com token.

## Regras que nunca mudam

- `CALL_MODE=dry-run` até o usuário mandar ligar de verdade. Primeira ligação real só para um
  número de teste dele.
- Nunca ligar para conversa com `nao-ligar`, sem consentimento quando o perfil exige, fora do
  horário do perfil ou acima do limite de tentativas. O código já garante; não contorne.
- Europa (IE/UK/DE): só com consentimento explícito para **voz** (o opt-in de WhatsApp não vale).
- Core: hoje a regra do `agent_monitor_core` é "sem reunião, atendimento só por WhatsApp e
  e-mail". Perfil `core` fica desligado até o usuário mudar essa regra.
- Binary BR: seguir o roteiro da Aline (`agent_monitor/docs/atendimento/roteiro_aline.md`).
  O agente de voz **nunca confirma reunião** nem marca horário; só coleta período e e-mail.
  A caixa new (59) é do Gabriel: fora do perfil.
- Nunca colocar tokens, telefones ou transcrições de clientes no Git. `.env`, `data/` e
  `config/profiles.yaml` estão no `.gitignore`.
- Nada de chave de API no chat: use o formulário seguro de credencial do ambiente.
