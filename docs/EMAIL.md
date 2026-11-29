# E-mail em massa com credibilidade

Canal de e-mail do plugin: campanha → fila → regras → texto escrito pela IA para cada contato →
envio pelo remetente da vez → bounces, reclamações e descadastros voltam e bloqueiam novos envios.
O resultado aparece na conversa do Chatwoot (nota privada e etiquetas), como nas ligações.

## Decisão atual: fase de teste com Zoho em organização separada (29/11)

O Gabriel decidiu: "começar a disparar com as caixas normais da Binary XZ em outra organização do Zoho
e ir testando o retorno". A meta continua 1.000/dia, mas o primeiro passo é medir resposta, bounce e
spam com pouco volume, sem gastar com provedor novo.

- **Organização do Zoho separada**, só para prospecção. Se o Zoho restringir a organização, o e-mail do
  dia a dia (`binaryxz.com`) não para junto.
- **Domínio secundário** (ex.: `binaryxz.com.br`): o Zoho não deixa o mesmo domínio em duas organizações,
  e a regra do projeto é nunca prospectar pelo `binaryxz.com`.
- **Começo**: 2 a 4 caixas de pessoas reais (Mail Lite, ~US$ 1/caixa/mês; confirmar preço), 5/dia por
  caixa subindo até 30/dia em ~9 dias, uma a cada 8-12 min, horário comercial. Com 4 caixas: ~120/dia.
- **Limites do Zoho** (página oficial, nov/2026): 50-500 envios externos por hora por caixa, dinâmico
  pela reputação; ao passar, a caixa fica até 1 h sem enviar; envio em massa "não permitido pela política
  de uso". O plugin trata a trava como "caixa descansa e outra assume".
- **Medir**: `omnichannel email relatorio` (por campanha, remetente ou dia). Referência para frio: bounce
  < 2%, spam < 0,1%, resposta de 1% a 5%.
- **Se der retorno e quiser chegar a 1.000/dia**: mais caixas no Zoho até ~250/dia; acima disso, o
  recomendado é o Inframail (Microsoft, preço fixo ~US$ 111-147/mês, caixas ilimitadas) ou o Zapmail
  (Google). O Postal (servidor próprio) fica como alternativa no código. Nada disso muda o código: as
  caixas novas entram no mesmo `config/mailboxes.csv`.

## O que o código garante

- `EMAIL_MODE=dry-run` (padrão): gera o texto com a IA e guarda na fila, sem enviar
  (`omnichannel email previa`). No máximo 10 por perfil por ciclo, para não gastar IA à toa.
- Antes de cada envio: lista de supressão global, etiqueta `nao-enviar-email` ou atributo
  `nao_enviar_email`/`email_opt_out`, consentimento nos públicos `consent`/`newsletter`, no máximo N
  e-mails por contato em 30 dias (entre campanhas), validação do endereço (sintaxe, descartável,
  webmail pessoal e caixa de função na prospecção, MX do domínio).
- Ritmo: horário e dias do perfil, aquecimento por remetente (ex.: 50/dia subindo 25 por dia até 300),
  teto por hora (`hourly_max_per_sender`) e intervalo mínimo opcional (`min_gap_seconds`, 0 no Brevo).
- **Pausa automática** do perfil se bounce > 3% ou reclamação > 0,1% (7 dias, a partir de 50 envios).
  Retomar: `omnichannel email retomar --perfil X`, depois de entender a causa.
- Mensagem: texto puro + HTML leve, sem imagens remotas, sem pixel de abertura, sem link no corpo,
  `List-Unsubscribe` + `List-Unsubscribe-Post: One-Click` (exigência do Gmail e do Yahoo),
  `Message-ID` no domínio do remetente, `Feedback-ID` por campanha, rodapé com motivo do contato,
  link de descadastro e endereço físico.
- Texto pela IA (Claude, `EMAIL_AI_MODEL`, padrão `claude-opus-5-5`, com fallback do servidor
  ligado): um e-mail por pessoa a partir da oferta (`prompts/email_<perfil>.md`), da instrução da
  campanha, dos dados do contato e do histórico da conversa no Chatwoot. Cada rascunho passa por uma
  revisão automática (tamanho, links, caixa alta, palavras de spam, "reunião confirmada"). Se reprovar
  ou a IA falhar, sai o modelo de reserva do perfil (`email.fallback`), escrito por uma pessoa.
  Se a IA perceber no histórico que a pessoa não quer contato, o envio é bloqueado.
- Aquecimento do **domínio** (servidor próprio): 50/dia no primeiro dia, +25 por dia, até 1.000/dia;
  e por remetente (20/dia, +10 por dia, até 400), no máximo 45 por hora por remetente.
- "Recusa por reputação" (ex.: Gmail `550 5.7.1 ... unsolicited mail`) não bloqueia o endereço: o e-mail
  volta para a fila em 2 dias, e o perfil **pausa** com 5+ recusas em 24 h acima de 2% dos envios.
- Avisos do Postal pelo webhook `/webhooks/email/mta?token=EMAIL_WEBHOOK_TOKEN` (MessageBounced,
  MessageDeliveryFailed, MessageDelayed, MessageSent).
- Caixas avulsas (opcional): cada linha de `config/mailboxes.csv` com `host` vira um remetente; sem `host` e
  com `imap_host`, é só leitura de respostas.
- Erro SMTP separado por causa: "destinatário não existe" suprime o endereço; "caixa no limite, restrita
  ou senha errada" faz a caixa descansar (6 h; 24 h se for senha) e outra caixa assume, sem perder o
  destinatário nem pagar a IA de novo.
- Verificação paga (MillionVerifier) com cache de 30 dias: `invalid`/`disposable` suprime, `catch_all`
  bloqueia (a não ser que `allow_catch_all: true`), `unknown` tenta de novo em 6 h.
- Leitura das caixas por IMAP a cada 5 min, sem marcar nada como lido: aviso de não entrega → bounce
  (conta para a pausa automática); resposta → etiqueta `email-respondeu`, nota com o texto na conversa
  do Chatwoot e nenhum e-mail automático a mais para o contato; "me remova"/"não tenho interesse" →
  descadastro; resposta automática de férias é ignorada.
- Público `contacts`: só sai para quem escreveu na conversa (mensagem do contato, não nota interna).
- Prospecção fria (`cold`) nunca sai pelo Brevo (o código recusa o remetente).
- Bounce permanente, reclamação ou descadastro: endereço suprimido para sempre, e-mails na fila para
  ele cancelados, etiqueta e nota na conversa.

## Como usar

Quem envia é o servidor (subir com `docs/DEPLOY.md`). O Claude administra pela API `/admin/email/*`
(lista de rotas no `docs/DEPLOY.md`), com o token cadastrado no formulário seguro da sessão. No próprio
servidor, os comandos abaixo fazem o mesmo:

```bash
omnichannel email check                      # configuração, remetentes, aquecimento, DNS
omnichannel email caixas                     # lê agora as caixas (bounces e respostas)
omnichannel email brevo                      # (newsletter/Europa) conta, domínio e webhook no Brevo
omnichannel email campanha --perfil binary_br --nome fintechs-dez --csv lista.csv --brief "..."
omnichannel email campanha --perfil binary_br --nome retorno-whatsapp --etiqueta prospect
omnichannel email fila
omnichannel email previa --limite 5          # ler os textos gerados
omnichannel email rodar                      # um ciclo (o `serve` roda sozinho a cada minuto)
omnichannel email descadastrar --endereco x@empresa.com
```

- Pelo Chatwoot: etiqueta `enviar-email` na conversa põe o contato na campanha `chatwoot` do perfil.
- Pelos agentes: `POST /emails` (`Authorization: Bearer OMNICHANNEL_API_TOKEN`) com
  `{"profile", "campaign", "conversation_id"+"account_id"}` ou `{"profile", "email", "name", "context"}`.
- CSV: colunas `email`, `nome`, `empresa` e qualquer outra (`cargo`, `site`, `segmento`...), que vão
  para a IA. Nos públicos com consentimento, a coluna `consentimento` precisa ser `sim`.
- Webhook de eventos do Brevo: `https://SERVIDOR/webhooks/email/brevo?token=EMAIL_WEBHOOK_TOKEN`
  (bounce, spam, bloqueio, inválido, descadastro). `omnichannel email brevo --criar-webhook` cria.

## Passo a passo para ligar (pendente)

1. **Domínio secundário**: comprar (ex.: `binaryxz.com.br`) e redirecionar o site para `binaryxz.com`.
2. **Organização nova no Zoho**: criar com esse domínio, verificar o domínio e publicar SPF, DKIM e MX
   que o Zoho mostra; DMARC `v=DMARC1; p=none; rua=mailto:...` nas 2 primeiras semanas.
3. **Caixas**: 2 a 4 em nome de pessoas (aline@, gabriel@...), com foto e assinatura. No painel de
   administração, liberar IMAP e SMTP; em cada caixa, gerar uma **senha de app**.
4. **`config/mailboxes.csv`** no servidor do plugin (modelo em `config/mailboxes.example.csv`: SMTP
   `smtppro.zoho.com:465` ssl, IMAP `imappro.zoho.com:993`; confirmar no painel do Zoho, varia por região).
5. **`.env` do servidor**: `EMAIL_VERIFY=millionverifier`, `EMAIL_VERIFY_API_KEY`, `ANTHROPIC_API_KEY`,
   `EMAIL_PUBLIC_URL`, `EMAIL_UNSUBSCRIBE_SECRET`, `EMAIL_WEBHOOK_TOKEN`.
6. **Perfil `binary_br`**: `physical_address`, revisar `prompts/email_binary_br.md`; `enabled: true`.
7. **Aquecer as caixas usando**: nos primeiros dias, trocar alguns e-mails normais (com a equipe, com
   contatos conhecidos) a partir delas.
8. **Teste**: `omnichannel email check`, `EMAIL_MODE=dry-run` com 5 leads reais e `omnichannel email
   previa`; primeiro envio real só para endereços do Gabriel (Gmail e Outlook, conferir se caiu na entrada);
   depois `EMAIL_MODE=on` e acompanhar `omnichannel email relatorio` e `email check` todo dia.

## Lei e boas práticas

- **Brasil (LGPD)**: prospecção B2B por legítimo interesse: contato profissional e pertinente ao cargo,
  origem lícita dos dados (registre de onde veio cada lista), identificação clara, opção de sair em todo
  e-mail e descadastro respeitado para sempre. Nada de lista "de mercado" sem origem.
- **Europa (GDPR/ePrivacy)**: só com consentimento explícito (regra do perfil `europa`).
- **Newsletter**: só inscritos, com registro de quando e onde a pessoa se inscreveu.
