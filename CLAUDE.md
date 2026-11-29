# Omnichannel Integrated · memória para qualquer Claude

Responda sempre em português do Brasil. Este repositório é o **plugin omnichannel** dos agentes da
Binary XZ (Gabriel Santos, vendas). Ele dá novos canais de contato aos agentes sem mexer no núcleo
de cada um, sempre a partir do **Chatwoot self-hosted** (`https://chat.binaryxz.com`).

Ordem combinada com o Gabriel:
1. **Ligação pelo WhatsApp, a partir do Chatwoot** (em andamento: ver `docs/ESTADO.md`);
2. **E-mail em massa**: prospecção fria, meta 1.000/dia. Fase de teste com caixas do Zoho numa
   organização separada e domínio secundário (código pronto em dry-run; falta criar: ver `docs/EMAIL.md`);
3. LinkedIn.

O objetivo é **ligar pelo WhatsApp** usando o número da caixa do Chatwoot (WhatsApp Cloud API da
Meta). Não é telefonia comum: Twilio e SIP ficam só como alternativa no código.

## Quando o usuário disser "start"

1. Rode `bash start.sh`: cria o `.venv`, instala, cria `.env` e `config/profiles.yaml` a partir
   dos exemplos (se faltarem), roda os testes, o `omnichannel check` e o `omnichannel whatsapp`
   (chamadas na Meta e modelo de permissão de cada número).
2. Leia `docs/ESTADO.md` (onde paramos, fatos medidos, decisões, pendências) e depois o `README.md`.
3. Tokens: nunca peça para colar no chat. Se faltar, peça para o Gabriel cadastrar como segredo de
   rede do ambiente (Chatwoot: host `chat.binaryxz.com`, cabeçalho `api_access_token`; Meta:
   `graph.facebook.com`) ou preencher o `.env` do servidor. O `.env` nunca vai para o Git.
   Se `chat.binaryxz.com` estiver bloqueado na rede da sessão, peça para liberar o host.
4. Se os repositórios dos agentes não estiverem na sessão, anexe-os: `Binaryxz/agent_monitor`,
   `Binaryxz/agent_monitor_core`, `Binaryxz/Agentic_Prospeccao_europa` e `Binaryxz/Agent` (vazio).
5. Mande ao Gabriel um resumo curto: o que o `check` e o `whatsapp` mostraram, as pendências e o
   próximo passo sugerido. Não comece nada grande sem o OK dele.
6. No fim da sessão: atualize `docs/ESTADO.md` e faça commit. O container é descartável.

## Administrar o e-mail a partir da sessão na nuvem

Esta sessão não envia e-mail (portas SMTP/IMAP bloqueadas e container descartável): quem envia é o
servidor (`docs/DEPLOY.md`). Para administrar, use a API `https://<servidor>/admin/email/*`. O token
(`OMNICHANNEL_API_TOKEN`) é cadastrado pelo Gabriel no formulário seguro (`request_credential`, host do
servidor, Bearer), nunca no chat; com ele salvo, o proxy injeta o cabeçalho e `curl` funciona sem chave.
A API não muda `EMAIL_MODE` nem mostra senhas.

## Infraestrutura (medida em 28/11/2026)

- Chatwoot self-hosted v4.19.1. Conta 2 = Binary XZ Brasil; conta 8 = Binary XZ - Ireland.
- Caixas WhatsApp Cloud (as únicas que podem ligar):

| Conta | Caixa | Nome | Número | phone_number_id | WABA | BM |
|---|---|---|---|---|---|---|
| 2 | 107 | NewSales3 | +55 11 97968-5601 | 1177079652165138 | 1358750909221624 | BM1 |
| 2 | 66 | NovoSales | +55 11 94043-8453 | 664124540113729 | 2697525993775574 | BM1 |
| 2 | 106 | NewSales-desativada | +55 12 98250-1968 | 603512272854669 | 1853159628561211 | ? |
| 8 | 101 | Sales | +353 89 977 5363 | 795044843696437 | 1138303241060350 | BM2 |

- As demais caixas da conta 2 (58 newsales, 59 new, 105 Aline etc.) são `Channel::Api`: não ligam.
- BM1 = token de usuário do sistema "whatsapp" (é o mesmo que a sessão já injeta em
  `graph.facebook.com`). BM2 = outro usuário do sistema, dono da WABA da Europa.

## Mapa do código

- `src/omnichannel/config.py`: `.env` + perfis (`config/profiles.yaml`). Um perfil = um agente:
  conta/caixas, número da Meta por caixa, modelo de permissão, agente de voz, idioma, horário,
  países, tentativas, consentimento.
- `src/omnichannel/service.py`: pedido → fila → regras → ligação → resultado no Chatwoot.
- `src/omnichannel/policy.py`: bloqueios e janela de horário.
- `src/omnichannel/store.py`: fila em SQLite (`data/omnichannel.db`).
- `src/omnichannel/voice/elevenlabs.py`: ligação pelo WhatsApp (`/v1/convai/whatsapp/outbound-call`)
  ou por Twilio/SIP; webhook pós-ligação com HMAC.
- `src/omnichannel/meta.py`: chamadas ligadas no número e modelos com `CALL_PERMISSION_REQUEST`.
- `src/omnichannel/server.py`: webhooks do Chatwoot e da ElevenLabs, `POST /calls`, agendador e a
  administração remota do e-mail (`/admin/email/*`, Bearer `OMNICHANNEL_API_TOKEN`).
- Implantação: `docker-compose.yml` + `docs/DEPLOY.md` (o servidor envia; segredos só no servidor).
- `src/omnichannel/client.py`: `request_call(...)` para os agentes.
- `src/omnichannel/email/`: disparo de e-mail em massa (ver `docs/EMAIL.md`): `service.py` (fila, regras,
  rodízio de remetentes, aquecimento, pausa automática), `compose.py` (texto pela IA + revisão + modelo de
  reserva), `message.py` (cabeçalhos, descadastro), `transports.py` (SMTP das caixas, Brevo), `inbox.py` (IMAP:
  bounces e respostas), `verify.py` (MillionVerifier), `validate.py`.
- `prompts/`: prompts dos agentes de voz e ofertas dos e-mails (`email_<perfil>.md`). `tests/`: `pytest` (rodar antes de todo commit).

## Como um agente pede ligação

Etiqueta `ligar` na conversa, nota privada `/ligar motivo...` ou `POST /calls`.

## Regras que nunca mudam

- `CALL_MODE=dry-run` até o Gabriel mandar ligar de verdade. Primeira ligação real: só para um
  número de teste dele.
- Ligação de empresa pelo WhatsApp exige permissão do contato (modelo de pedido de permissão).
  4 chamadas seguidas sem resposta fazem a Meta revogar a permissão: respeite `max_attempts`.
- Nunca ligar para `nao-ligar`, sem consentimento quando o perfil exige, fora do horário ou acima
  do limite. O código garante; não contorne.
- Não ativar recursos pagos do Chatwoot Enterprise por fora (console, flags): só com licença.
- Europa: só com consentimento explícito para voz. Core: desligado (regra atual do
  `agent_monitor_core`: "só WhatsApp e e-mail").
- Binary BR: roteiro da Aline. O agente de voz nunca confirma reunião nem marca horário. A caixa
  new (59) é do Gabriel.
- Nunca colocar tokens, telefones de clientes ou transcrições no Git.
- E-mail: `EMAIL_MODE=dry-run` até o Gabriel mandar enviar; primeiro envio real só para endereços dele.
  Prospecção fria só por caixas em domínio secundário (hoje: Zoho em organização separada); nunca pelo
  Brevo (termos de uso) nem pelo domínio `binaryxz.com` ou pela organização do Zoho do dia a dia. Não pular o aquecimento do domínio nem a verificação da lista. Sem descadastro (link +
  one-click), endereço físico e supressão, o e-mail não sai. Quem respondeu não recebe mais e-mail
  automático.
  Listas e endereços de clientes nunca no Git.
