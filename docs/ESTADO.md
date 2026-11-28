# Estado do projeto

Atualize este arquivo no fim de cada sessão (mais recente em cima).

## 2026-11-28 (8): tudo dentro do Claude (decisão final do Gabriel)

- O Gabriel não quer servidor: "precisa rodar tudo em Claude". O perfil `binary_br` voltou para
  `telephony: whatsapp` (a ElevenLabs liga e segura o áudio). O conector próprio fica no código
  como alternativa.
- Novo: `omnichannel rodada --conta 2`. Sem banco local: o estado vai para atributos da conversa
  (`ligacao_id`, `ligacao_perfil`, `ligacao_tentativas`, `ligacao_inicio`, `proxima_ligacao_em`) e a
  rodada reconstrói a fila a partir das etiquetas `ligacao-em-andamento` / `ligacao-sem-resposta` /
  `ligacao-falhou`. Teste cobre três sessões seguidas com banco vazio.
- Cliente do Chatwoot aceita token injetado pelo proxy. **Segredo salvo no ambiente** (host
  chat.binaryxz.com, cabeçalho api_access_token): rodada testada sem token no .env, ok.
- Rodada real em dry-run na conversa de teste 260914: sábado → agendou para segunda 10h e avisou uma
  vez. Etiqueta `ligar` removida depois do teste.
- Bloqueio: a ElevenLabs ainda falha ao ligar (138038). Quando o suporte resolver: agendar a rodada
  (tarefa agendada de hora em hora, dias úteis, 10h–18h de São Paulo).

## 2026-11-28 (7): conector próprio (decisão do Gabriel)

- Escolha: **conector próprio** rodando no **servidor do Chatwoot** (`voz.binaryxz.com`).
- Feito: `src/omnichannel/gateway/` + `telephony: meta` no perfil `binary_br`.
  - Liga pela Calling API da Meta com oferta WebRTC (aiortc), recebe a resposta do cliente pelo
    webhook `calls` do app do conector, abre o agente da ElevenLabs por WebSocket (URL assinada) e
    passa o áudio nos dois sentidos (Opus ⇄ PCM 16 kHz). Fim: cliente desliga, agente encerra
    (end_call), não atende em 60 s ou 20 min de ligação. Resultado (resumo, dados, transcrição) vem
    da conversa da ElevenLabs e vai para o Chatwoot como antes.
  - Permissão: antes de ligar, o plugin consulta a permissão na Meta; sem ela, manda o modelo de
    permissão **pela conversa do Chatwoot** e espera (confere a cada 10 min, ou na hora pelo webhook
    "aceitou"); desiste em 7 dias. Não gasta tentativa enquanto espera.
  - Agente Aline com áudio PCM 16 kHz (entrada e saída) para o conector.
  - 29 testes, incluindo ligação simulada com WebRTC de verdade (tom do "cliente" chega ao agente,
    fala do agente chega ao "cliente", desliga na Meta quando o agente encerra).
- Instalação: `deploy/INSTALAR.md` (DNS, .env, docker compose, nginx+certbot, app da Meta com
  webhook `calls`/`messages`, inscrição do app na WABA, webhook do Chatwoot, teste).
- Na Meta, a NewSales3 está com SIP desligado e SRTP DTLS (pronto para o conector).
- Pendente do Gabriel: acesso ao servidor do Chatwoot (ou rodar os comandos), DNS de
  `voz.binaryxz.com`, escolher o app da Meta do conector e pegar a chave secreta dele, tokens novos.

## 2026-11-28 (6): caminho SIP (Meta ↔ ElevenLabs) e causa real

- Com OK do Gabriel, a NewSales3 (1177079652165138) passou a ligar por **SIP**:
  - Meta: `calling.sip` ENABLED, servidor `sip.rtc.elevenlabs.io:5061`, SRTP `SDES`
    (app_id do SIP: 1463016661775972; senha SIP pega com `include_sip_credentials=true`).
    Com SIP ligado, a Meta não aceita mais ligação pela Graph API nesse número (nem pela
    integração WhatsApp da ElevenLabs).
  - ElevenLabs: número SIP `phnum_7401m8hm25j1fh49xf4knb32sqvp` (+5511979685601) →
    `wa.meta.vc`, TLS, mídia criptografada obrigatória, usuário 5511979685601, senha da Meta,
    `custom_from_domain: sip.rtc.elevenlabs.io` (sem isso a Meta recusa: "SIP server ... does not
    match"). Agente Aline atribuído.
  - Plugin: perfil com `telephony: sip` e `phone_number_id: phnum_7401m8hm25j1fh49xf4knb32sqvp`.
- Resultado: a Meta recebe a ligação e recusa com **SIP 403 "Business eligibility payment issue"**.
  É problema de pagamento/elegibilidade da conta para ligações (provável causa do 138038 também).
  Conferir no WhatsApp Manager / Business Manager: forma de pagamento da WABA 1358750909221624,
  status ativo, cartão aceitando cobrança internacional, saldo devedor, verificação da empresa.
- Para voltar ao estado anterior: na Meta, `calling.sip.status` = DISABLED.
- Depois do print do Gabriel (WABA 1495326749480007 "Take Tune Technologies LTDA - ElevenLabs":
  Mastercard *0994, verificada, aprovada), a recusa por pagamento sumiu. Novo erro no SIP:
  **400 "No allowed audio codec found in SDP"**: a Meta só aceita **Opus** no SIP e a ElevenLabs só
  oferece G722/PCMU/PCMA/G729/AMR. Pelo SIP direto não dá.
- SIP desligado de novo na Meta (SRTP de volta para DTLS). Integração WhatsApp da ElevenLabs
  testada outra vez: **138038 de novo** (conv_2601m8hmdkjeek9b4xf6jf6vrpc7).
- Caminho que resta para a IA falar: **ponte SIP com conversão de áudio** (FreeSWITCH, que tem Opus
  nativo, ou Asterisk) num servidor público: Meta (Opus, TLS, SRTP SDES) ↔ ponte ↔ ElevenLabs
  (PCMU/G722). Ou esperar o suporte da ElevenLabs para o 138038.
- Correção no plugin: `Chatwoot.messages` lê até 5 páginas (antes só a última; notas de teste
  escondiam a mensagem do contato e a proteção "nunca escreveu" bloqueava).

## 2026-11-28 (5): ElevenLabs conectada e primeira ligação real

- O Gabriel importou a NewSales3 na ElevenLabs (ElevenAgents → WhatsApp). O Chatwoot continua
  inscrito na conta do WhatsApp (dois apps lado a lado). Na ElevenLabs, "enable_messaging" e
  resposta em áudio foram **desligados** por API (ela só cuida de ligações).
- Agente de voz criado por API: `agent_6601m8hjskdhftfsf5cz5mvfvkrh` ("Aline · Binary XZ
  (WhatsApp)", voz Isabela pt, eleven_flash_v2_5, coleta interesse/prazo/periodo_reuniao/email/
  nao_ligar, encerra a ligação sozinho). Sem agente atribuído ao número: chamadas recebidas
  continuam recusadas.
- Ligação de teste pelo plugin (conversa 260914 → número de teste do Gabriel): a ElevenLabs aceitou, a
  **Meta recusou: erro 138038 "WhatsApp could not place the call"** (permissão estava aceita).
  Suspeita principal: **conta do WhatsApp sem forma de pagamento** (a ElevenLabs avisa que sem
  isso não há ligação iniciada pela empresa). Conferir no WhatsApp Manager → Configurações →
  Pagamentos. O token atual não consegue ler isso (a Meta pede permissão de BSP).
- O caminho de volta funcionou: etiqueta `ligacao-falhou` e nota privada na conversa.
- Diagnóstico: o Gabriel confirmou que a WABA tem forma de pagamento. **Ligação direta pela API da
  Meta (POST /{phone_number_id}/calls com SDP do aiortc) foi ACEITA** e tocou no celular dele
  (encerrada em seguida). Número, permissão e pagamento estão certos: a falha é na ElevenLabs.
- Agente atribuído ao número na ElevenLabs (com OK do Gabriel; chamadas recebidas passam a ser
  atendidas pela IA, mensagens continuam desligadas). Mesmo assim, erro 138038 de novo.
- Ligações que falharam (para o suporte da ElevenLabs): conv_8301m8hjt23fe0z8dbmqnn92hfb8,
  conv_1701m8hk0rxjf0b8p51sm4hxym6p, conv_5601m8hk319sewe9na5exkv7zn2s.
- Gabriel reimportou a conta na ElevenLabs: mesmo business_account_id (1495326749480007), mesma
  falha 138038 (conv_9001m8hkmrebfadst8h100qhg0pj). Próximo: chamado no suporte da ElevenLabs.
  Alternativa sem ElevenLabs: conector de voz próprio com a Calling API da Meta (precisa de app Meta
  com webhook "calls" próprio, servidor público com WebRTC e o pipeline de voz).
- Detalhe estranho: a ElevenLabs mostra business_account_id 1495326749480007 (inscrito o app
  "ElevenLabs Agents"); o Chatwoot usa 1358750909221624 (app "chatwoot") para o mesmo número.

## 2026-11-28 (4): modelos de retorno + primeira tentativa no número de teste

- Modelos criados (MARKETING, com CALL_PERMISSION_REQUEST), **em análise na Meta**:
  - WABAs 1358750909221624 (107) e 2697525993775574 (66): `retorno_contato_ligacao_v1`
    ("Você entrou em contato com a Binary XZ...") e `retorno_pedido_ligacao_v1`
    ("Recebemos o seu pedido de contato...").
  - WABA 1138303241060350 (101, Europa): `bxz_eu_followup_call_en`.
  - Só valem para quem realmente escreveu: o plugin bloqueia a ligação pelo WhatsApp se o contato
    nunca mandou mensagem na conversa.
- Teste no número do Gabriel (número de teste do Gabriel, contato 31, conversa 260914, caixa 107): pedido de
  permissão `permissao_ligacao_v1` enviado pelo Chatwoot e **recusado pela Meta (131049, limite de
  mensagens de marketing para esse usuário)**. Permissão continua `no_permission`.
  Caminho: o número de teste manda "oi" para a NewSales3 (+55 11 97968-5601), abrindo a janela de
  24 h; aí o pedido de permissão vai como mensagem interativa (sem modelo, sem esse limite).
- Atualização: o "oi" abriu a janela, o pedido foi como mensagem interativa
  (`type: interactive`, `interactive.type: call_permission_request`) e o Gabriel aceitou.
  Permissão **permanent**; `start_call` liberado (até 100 por dia).
- Mesmo com permissão, **ninguém fala na ligação ainda**: falta importar o número na ElevenLabs
  (IA) ou a licença Enterprise do Chatwoot (humano).

## 2026-11-28 (3): todas as caixas de API oficial no perfil

- Pedido do Gabriel: "conecta em todas caixas de API oficial". Perfil `binary_br` agora tem
  107 (NewSales3), 66 (NovoSales) e 106 (NewSales-desativada); `europa` tem 101.
- A caixa 106 é o **número de teste da Meta** (+1 555-651-6234, "Test Number"): serve para testes,
  mas a Meta não permite ligação de empresa a partir de número dos EUA.
- Novo: `omnichannel whatsapp --ativar --criar-modelo` liga as chamadas (ícone de chamada oculto,
  só ligações que nós iniciamos) e cria o modelo de permissão onde falta
  (`permissao_ligacao_v1` pt_BR nas WABAs da conta 2; `bxz_eu_call_permission_en` na Europa).
- **Ainda não executado**: o ambiente bloqueou a alteração na Meta até o Gabriel confirmar.
  Estado atual: 107 pronta; 66, 106 e 101 com chamadas NOT_SET e sem modelo.

## 2026-11-28 (2): foco corrigido para ligação pelo WhatsApp no Chatwoot self-hosted

**O que o Gabriel quer:** conectar na API e ligar **pelo WhatsApp** a partir do Chatwoot
self-hosted, com o número da caixa. Não é Twilio/SIP.

**Fatos medidos**
- Chatwoot `chat.binaryxz.com` v4.19.1. Todas as caixas WhatsApp têm `voice_enabled = false`
  e a conta não tem recurso de voz ativo.
- A ligação nativa do Chatwoot (atendente liga pelo painel) existe a partir da v4.15, mas no
  self-hosted exige **plano pago Enterprise**; só a imagem Enterprise não basta.
- Meta (configuração de chamadas por número):
  - NewSales3 (107): chamadas **ENABLED**, modo `ALLOW_APPROVED_PERMISSION_ONLY`, modelo
    `permissao_ligacao_v1` (pt_BR, MARKETING) **aprovado**. É o número pronto.
  - NovoSales (66): chamadas NOT_SET, sem modelo de permissão.
  - Europa Sales (101): chamadas NOT_SET, sem modelo de permissão (token BM2).
- ElevenLabs: tem ligação de agente de voz pelo WhatsApp (`POST /v1/convai/whatsapp/outbound-call`):
  manda o pedido de permissão se preciso e liga quando o contato aceita. Exige importar a conta
  WhatsApp na ElevenLabs (painel → WhatsApp → Import, autorização da Meta) e forma de pagamento na
  WABA. Conta ElevenLabs hoje: 0 agentes, 0 números, 0 contas WhatsApp.

**Feito nesta sessão**
- Modo `whatsapp` no plugin (padrão): o número da caixa do Chatwoot liga pelo WhatsApp via
  ElevenLabs, com o modelo de permissão do perfil. Comando `omnichannel whatsapp [--ativar]`.
- Perfis com as caixas e números reais (`config/profiles.example.yaml`). 21 testes passando.
- `chat.binaryxz.com` liberado na rede do ambiente Default.

**Decisão pendente (do Gabriel): quem fala na ligação**
- A) **Atendente humano pelo painel do Chatwoot**: exige licença Enterprise no self-hosted. Depois,
  ativar a voz na caixa (Configurações → Caixa → Chamadas). O plugin fica para pedir permissão
  em lote e registrar.
- B) **Agente de voz IA (ElevenLabs)** ligando pelo mesmo número; resultado volta para a conversa
  do Chatwoot. Já implementado; falta criar o agente e importar o número. **Risco a testar:**
  importar o número na ElevenLabs pode mexer nos webhooks que o Chatwoot usa para as mensagens;
  testar primeiro num número sem tráfego (ex.: NewSales-desativada, 106) antes da NewSales3.
- Dá para combinar: IA faz o primeiro contato e passa para humano.

**Outras pendências**
1. Segurança: os tokens do Chatwoot e da Meta (BM1, BM2) foram colados no chat em 28/11. Gerar
   novos depois da configuração e guardar só no `.env` do servidor / segredos do ambiente.
2. Criar o modelo de permissão em NovoSales (66) e Europa (101), e ativar as chamadas
   (`omnichannel whatsapp --ativar`, com OK do Gabriel).
3. Onde o serviço vai rodar (URL pública para os webhooks do Chatwoot e da ElevenLabs).
4. Core: ligar ou não (contraria a regra atual).

## 2026-11-28 (1): primeira versão

- Plugin de ligações: fila SQLite, regras, ElevenLabs, resultado no Chatwoot (nota, etiquetas
  `ligacao-*`, atributos), novas tentativas, disparo em lote por etiqueta. Partiu da telefonia
  comum (Twilio/SIP); corrigido na sessão (2) para WhatsApp.

**Próximos canais:** LinkedIn e e-mail, no mesmo formato (`src/omnichannel/linkedin/`,
`src/omnichannel/email/`).
