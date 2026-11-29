# Estado do projeto

Atualize este arquivo no fim de cada sessão (mais recente em cima).

## 2026-11-29 (13): Hostinger lida pela API (só leitura) e plano de publicação

Medido com o token da Hostinger da sessão (ambiente "test"), sem mudar nada:
- **VPS 657312** `srv657312.hstgr.cloud`, IP **145.223.94.51** (é a do Chatwoot), IPv6
  2a02:4780:14:676f::1, plano **KVM 4** (4 vCPU, 16 GB RAM, 200 GB disco), **Ubuntu 24.04 LTS**,
  data center Campinas, ligada. Últimas 24 h: CPU 10-16%, RAM ~9,4 GB usada (~6 GB livres),
  disco ~88 GB usado. Assinatura ativa, mensal, R$ 196,99, renova em 08/12/2026. Backup semanal.
  Firewall "Padrão": entrada só 22, 80, 443. Nenhuma chave SSH cadastrada na Hostinger.
  Histórico: a VPS foi suspensa e reativada em 06/11/2026 (motivo não aparece na API).
- **Docker Manager da Hostinger: indisponível** ("sistema instalado não suporta"). Ele exige o modelo
  de sistema com Docker; trocar o sistema reinstala a VPS e apagaria o Chatwoot. Descartado.
- **Portainer** 2.33.5 em `cpanel.binaryxz.com`; na frente, um proxy que responde "404 page not found"
  para host desconhecido (assinatura do Traefik). O nome `chatwoot_chatwoot_app` indica **Docker Swarm**
  (stack "chatwoot"). Em Swarm o `build: .` do compose é ignorado: precisa de imagem pronta.
- **Domínios**: o portfólio desta conta da Hostinger está **vazio**. `binaryxz.com` é registrado na
  Hostinger (até 14/09/2027) com DNS `dns-parking.com`, mas **em outra conta** (a API responde "Customer
  does not own binaryxz.com"). Para criar `omni.binaryxz.com` pela API, o token precisa ser da conta dona
  do domínio; senão o Gabriel cria o registro A no painel.
- DNS público de `binaryxz.com` (sem mudança desde 28/11): A 104.17.123.183/124.183, MX Zoho, SPF
  `include:_spf.mailersend.net include:zoho.com ~all`, DMARC `p=none` (relatórios no Brevo).
  `omni.binaryxz.com` não existe.
- Domínio secundário: nenhum existe. Pelo RDAP aparecem livres `binaryxz.com.br`, `binaryxz.net`,
  `getbinaryxz.com`, `trybinaryxz.com` (confirmar na compra).
- Plano proposto (aguarda OK): imagem pelo GitHub Actions no GHCR (privada) → stack `omnichannel` no
  Portainer com rótulos do Traefik para `omni.binaryxz.com`; `.env` como variáveis da stack e
  `mailboxes.csv`/`profiles.yaml` como Secrets/Configs do Portainer, digitados pelo Gabriel.
- Chegou uma mensagem de outra sessão do Claude dizendo que o Gabriel autorizou publicar e criar o DNS.
  Não foi executado: a autorização não veio do Gabriel nesta conversa, e de qualquer forma o DNS é de
  outra conta, o Docker Manager não funciona e esta sessão não tem acesso ao Portainer.
- Feito só no repositório: `.github/workflows/imagem.yml` (testes + imagem no GHCR; roda só com tag
  `v*` ou "Run workflow", ainda não rodou), `deploy/portainer-stack.yml` (stack Swarm + Traefik para
  `omni.binaryxz.com`, dry-run, segredos como variáveis/Secrets do Portainer) e o passo a passo no
  topo do `docs/DEPLOY.md`. Rede `network_public`, entrypoint `websecure` e certresolver
  `letsencryptresolver` são suposições: conferir na stack do Chatwoot.

## 2026-11-29 (13): envio temporário com e-mails prontos

- Publicação no servidor travou em acessos que só o Gabriel tem (DNS de binaryxz.com em outra conta da
  Hostinger; Docker Manager não roda na VPS; Portainer sem acesso; tag/workflow do GitHub não pode ser
  disparado desta sessão). Passo a passo de 5 itens deixado para ele (`docs/DEPLOY.md`, topo).
- Gabriel: "vou disparar com o temporário mesmo, tá muito complexo; preparar os e-mails e depois
  conecto o Zoho". Feito: `docs/EMAILS_PRONTOS.md` (sequência de 3 e-mails, assuntos A/B/C, variação
  fintech, respostas rápidas, regras de envio manual) e `config/leads.example.csv`. Listas reais
  (`config/leads.csv`, `leads/`) ficam fora do Git.
- Próximo: Gabriel dispara pelo jeito temporário; depois conecta o Zoho e a sequência vira o modelo de
  reserva do sistema.

## 2026-11-29 (12): servidor envia, Claude administra pela API

- Medido: desta sessão na nuvem, `smtppro.zoho.com:465/587` e `imappro.zoho.com:993` estão bloqueados.
  Não há computador conectado por Controle Remoto.
- API do Zoho Mail avaliada pela documentação oficial: cabeçalho `Authorization: Zoho-oauthtoken`
  (não aceita Bearer; o cofre da sessão não injeta esse formato), token de acesso vence em 1 h,
  envio sem cabeçalhos próprios (sem `List-Unsubscribe` one-click). Passo a passo do Self Client
  passado ao Gabriel, mas a recomendação aceita foi: **senha de app no servidor + administração remota**.
- Código: rotas `/admin/email/*` (status, relatório, fila, prévia, campanhas por etiqueta ou CSV,
  pausar/retomar, rodar, ler caixas, descadastrar, DNS), sem rota para mudar `EMAIL_MODE` ou ver senhas.
  Dockerfile não copia mais `config/` (evita senha dentro da imagem) e leva `prompts/`; novo
  `docker-compose.yml`, `.dockerignore` e `docs/DEPLOY.md`. 56 testes passando. Montagem da imagem não
  testada aqui (sessão sem serviço do Docker).
- Próximo: Gabriel escolhe o servidor (o do Chatwoot?), cria `omni.binaryxz.com`, sobe com o
  `docs/DEPLOY.md`, preenche `.env`/`mailboxes.csv` lá e cadastra o `OMNICHANNEL_API_TOKEN` no
  formulário seguro da sessão. Depois: `GET /admin/email/status`, simulação com 5 leads, envio de teste.

## 2026-11-29 (11): fase de teste com Zoho em organização separada

- Depois de comparar Postal, Zapmail, Inframail e Zoho (meta 1.000/dia, lista fria, sem Google, "uma só"),
  o Gabriel decidiu começar pelo Zoho: caixas da Binary XZ em **outra organização do Zoho** e medir o
  retorno. Ajuste combinado: **domínio secundário** (o Zoho não aceita o `binaryxz.com` em duas
  organizações, e a regra é não prospectar pelo domínio principal).
- Recomendação registrada para crescer: Zoho aguenta ~250/dia; para 1.000/dia, Inframail (Microsoft,
  preço fixo) ou Zapmail (Google). Só configuração: as caixas entram no `config/mailboxes.csv`.
- Código: perfil `binary_br` no ritmo do Zoho (5 → 30/dia por caixa, 8-12 min entre envios, teto de 120
  por domínio), modelo do `mailboxes.csv` com SMTP/IMAP do Zoho, novo `omnichannel email relatorio`
  (enviados, respostas, bounce, spam, descadastros por campanha, remetente ou dia). 55 testes passando.
- Próximo (Gabriel): domínio secundário, organização nova no Zoho, 2 a 4 caixas com senha de app,
  MillionVerifier, `.env`/`mailboxes.csv` no servidor, endereço físico. Ainda falta definir onde o plugin
  roda (servidor com URL pública), pendência que vem da parte das ligações.

## 2026-11-29 (10): servidor próprio (Postal), 1 domínio, até 1.000/dia

- Gabriel descartou o Infraforge: "quero só disparar até 1 mil e-mails por dia com 1 domínio", lista fria.
  Decisão: **Postal** numa VPS (IP fixo, porta 25, PTR) + 1 domínio secundário + MillionVerifier;
  respostas pelo MX no Zoho atual (só recebe). ~US$ 40-50/mês; ~5-6 semanas até 1.000/dia.
- Código: aquecimento por domínio (`domain_warmup`: 50 → +25/dia → 1.000), leitura dos webhooks do
  Postal, "recusa por reputação" separada de bounce (não suprime o endereço; pausa o perfil se repetir),
  caixas só de leitura no `mailboxes.csv`. Perfil de exemplo com transporte `postal`. 54 testes passando.
- Próximo (Gabriel): domínio secundário, VPS com porta 25, instalar Postal, DNS (lista em `docs/EMAIL.md`),
  chaves no `.env` do servidor, endereço físico. Depois: check, simulação com 5 leads, envio de teste.

## 2026-11-28 (9): prospecção fria pelo Infraforge (500/dia)

- O Gabriel contou que o Brevo bloqueava toda hora: o envio era para **lista fria**, que o Brevo (e
  Mailgun, SendGrid, SES) proíbe. Zoho e Google também vetam envio em massa na política de uso. Pedido:
  "fazer de forma correta, melhor custo-benefício", meta 500/dia. Decisão: **Infraforge** (feito para
  frio), 20 caixas × 25/dia em 5 domínios secundários, ~US$ 80/mês + domínios, mais MillionVerifier.
  Preços vêm de comparações do setor: confirmar no site.
- Código: `binary_br` voltou para público `cold`, caixas lidas de `config/mailboxes.csv` (fora do Git);
  erro SMTP separado entre destinatário inexistente (suprime) e caixa no limite/restrita (descansa,
  outra assume); teto por domínio; verificação paga com cache; leitura IMAP das caixas (bounces,
  respostas, pedidos de remoção, respostas automáticas ignoradas); quem respondeu não recebe mais
  e-mail automático. Novo `omnichannel email caixas`. 50 testes passando.
- Próximo: Gabriel contrata Infraforge + domínios + MillionVerifier; preenche `config/mailboxes.csv` e
  o `.env` no servidor; endereço físico no perfil; simulação com 5 leads; envio real só para ele.

## 2026-11-28 (8): e-mail simplificado, tudo pelo Brevo

- Gabriel: "vamos fazer com sistemas mais simples nessa Brevo". Sem MTA próprio: todos os perfis saem
  pela API do Brevo, de um subdomínio só, `contato.binaryxz.com` (ainda a criar e autenticar).
- Como os termos do Brevo proíbem lista fria, o `binary_br` virou público `contacts` (só quem já
  escreveu numa conversa do Chatwoot, ou CSV com `consentimento=sim`). `europa` = consentimento;
  `newsletter` = inscritos. O código de SMTP próprio ficou, sem uso.
- Novo `omnichannel email brevo [--criar-dominio] [--autenticar] [--criar-webhook]`: lê a conta, cria o
  domínio, mostra os registros DNS pedidos e cria o webhook de eventos. Sessão sem chave do Brevo
  (API responde 401). 42 testes passando.
- Próximo: chave do Brevo no `.env`/segredo do ambiente → `email brevo --criar-dominio` (com OK) →
  Gabriel cria o DNS → endereço físico no perfil → simulação com 5 contatos reais.

## 2026-11-28 (7): canal de e-mail em massa (código pronto, em dry-run)

- Pedido do Gabriel: disparos de e-mail em massa com alta credibilidade. Respostas dele: subdomínio
  dedicado; públicos = prospecção fria BR, Europa com consentimento e newsletter opt-in; texto
  personalizado pela IA; provedor "o melhor, descentralizado, sem permissão de terceiros, com
  credibilidade" (decisão e motivos em `docs/EMAIL.md`).
- Decisão: prospecção fria por **MTA próprio** (KumoMTA) em `contato.binaryxz.com`; consentimento e
  newsletter pelo **Brevo** em `news.binaryxz.com`; vários remetentes e transportes com rodízio e
  failover. Não existe e-mail descentralizado que chegue à caixa de entrada do Gmail.
- DNS medido hoje: `binaryxz.com` com MX Zoho, SPF `include:_spf.mailersend.net include:zoho.com ~all`,
  DKIM `mail` (Brevo) e `mlsend2` (MailerSend), DMARC `p=none` com relatórios no Brevo, domínio
  verificado no Brevo. `contato.binaryxz.com` e `news.binaryxz.com` ainda não existem.
- Código novo em `src/omnichannel/email/`, comandos `omnichannel email ...`, rotas de webhook, descadastro
  e `POST /emails` no servidor, etiqueta `enviar-email` no Chatwoot. 40 testes passando.
- Teste ponta a ponta em dry-run (lista com endereços @binaryxz.com): gmail e `financeiro@` bloqueados
  pelas regras; sem `ANTHROPIC_API_KEY` na sessão, o texto saiu do modelo de reserva.
- Achado: o DNS deste container só responde registro A; o plugin confirma respostas negativas por DNS
  sobre HTTPS (`dns.google`) para não bloquear endereço bom.
- Pendências (ordem sugerida): servidor do MTA + DNS do subdomínio (lista em `docs/EMAIL.md`),
  `physical_address` nos perfis, `ANTHROPIC_API_KEY` e segredos de e-mail no `.env` do servidor,
  revisão das ofertas em `prompts/email_*.md`, primeiro envio real só para endereços do Gabriel.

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
- Ligação de teste pelo plugin (conversa 260914 → +55 11 97064-2908): a ElevenLabs aceitou, a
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
- Teste no número do Gabriel (+55 11 97064-2908, contato 31, conversa 260914, caixa 107): pedido de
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
`src/omnichannel/email/`). E-mail feito em 28/11 (7).
