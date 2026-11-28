# Estado do projeto

Atualize este arquivo no fim de cada sessão (mais recente em cima).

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
