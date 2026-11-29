# E-mail em massa com credibilidade

Canal de e-mail do plugin: campanha → fila → regras → texto escrito pela IA para cada contato →
envio pelo remetente da vez → bounces, reclamações e descadastros voltam e bloqueiam novos envios.
O resultado aparece na conversa do Chatwoot (nota privada e etiquetas), como nas ligações.

## Decisão atual: servidor próprio (Postal), 1 domínio, até 1.000/dia de lista fria (29/11)

Histórico: o Brevo bloqueava a conta toda hora por causa da lista fria; Infraforge e similares foram
descartados pelo Gabriel. Pedido final: "disparar até 1 mil e-mails por dia com 1 domínio", lista fria.

- **Por que servidor próprio**: provedores de disparo (Brevo, SES, Mailgun, SendGrid) suspendem conta
  com lista fria; caixas (Zoho, Google, Mailforge) só chegam a 1.000/dia com dezenas de caixas e vários
  domínios. Num servidor próprio ninguém suspende a conta: quem decide é o Gmail/Outlook, pela reputação
  do domínio e do IP.
- **Postal** (gratuito, código aberto, painel web, DKIM, bounces e webhooks) numa VPS com IP fixo, porta
  25 de saída liberada e DNS reverso (PTR). Custo: ~US$ 10-20/mês de VPS.
- **1 domínio secundário** (nunca `binaryxz.com`), com 3 remetentes de pessoas reais. Risco assumido: se
  o domínio esfriar, todo o envio esfria junto. O código segura com aquecimento do domínio, verificação
  da lista, pausa automática e separação de "recusa por reputação" de "endereço inexistente".
- **MillionVerifier** obrigatório (~US$ 30/mês para 1.000/dia).
- **Respostas**: MX do domínio secundário no Zoho que a Binary XZ já usa (só recebe, não envia por lá);
  o plugin lê essas caixas por IMAP (linhas "só leitura" no `config/mailboxes.csv`).
- Custo total estimado: **~US$ 40-50/mês**. Prazo: **1.000/dia em ~5-6 semanas** de aquecimento.

| Perfil | Público | Transporte |
|---|---|---|
| `binary_br` | `cold` (B2B Brasil, lista verificada) | Postal (`EMAIL_SMTP_POSTAL`) |
| `europa` | `consent` | Brevo |
| `newsletter` | `newsletter` | Brevo |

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

1. **Domínio secundário**: comprar um parecido com a marca (ex.: `binaryxz.com.br`), com o site
   redirecionando para `binaryxz.com`.
2. **VPS**: IP fixo dedicado, porta 25 de saída liberada (muitos provedores liberam só mediante pedido;
   DigitalOcean, AWS e Google Cloud bloqueiam), PTR configurável. Tamanho: o que a documentação do Postal
   pedir para a versão atual (algo como 2 vCPU / 4 GB). Confirmar que o IP não está em lista negra
   (ex.: mxtoolbox.com/blacklists).
3. **Postal**: instalar pelo guia oficial (docs.postalserver.io), com o nome `mail.DOMINIO`. No painel:
   organização → servidor de envio "binary_br" → adicionar o domínio. O Postal mostra os registros DNS.
4. **DNS do domínio secundário** (o Gabriel cria):
   - `A mail.DOMINIO → IP da VPS` e o **PTR** do IP → `mail.DOMINIO` (no painel da VPS);
   - SPF, DKIM e return-path (`psrp`) exatamente como o Postal mostrar;
   - `MX DOMINIO → Zoho` (para receber respostas: adicionar o domínio no Zoho da Binary XZ como domínio
     extra/alias das caixas aline@, gabriel@, comercial@);
   - `TXT _dmarc.DOMINIO "v=DMARC1; p=none; rua=mailto:..."` nas 2 primeiras semanas; depois `p=quarantine`.
5. **No Postal**: criar a credencial SMTP (vira `EMAIL_SMTP_POSTAL` no `.env`) e o webhook para
   `https://SERVIDOR/webhooks/email/mta?token=EMAIL_WEBHOOK_TOKEN` com os eventos de mensagem.
   Desligar rastreamento de abertura e de clique.
6. **`.env` do servidor do plugin**: `EMAIL_SMTP_POSTAL`, `EMAIL_VERIFY=millionverifier`,
   `EMAIL_VERIFY_API_KEY`, `ANTHROPIC_API_KEY`, `EMAIL_PUBLIC_URL`, `EMAIL_UNSUBSCRIBE_SECRET`,
   `EMAIL_WEBHOOK_TOKEN`. `config/mailboxes.csv` com as caixas do Zoho só de leitura (senha de app).
7. **Perfil `binary_br`**: trocar `DOMINIO-SECUNDARIO` pelos endereços reais, `physical_address`, revisar
   `prompts/email_binary_br.md`; `enabled: true`.
8. **Monitoramento**: cadastrar o domínio no Google Postmaster Tools e o IP no Microsoft SNDS.
9. **Teste**: `omnichannel email check` (DNS), `EMAIL_MODE=dry-run` com 5 leads reais e leitura em
   `omnichannel email previa`; primeiro envio real só para endereços do Gabriel (Gmail e Outlook, para ver
   se cai na caixa de entrada); depois `EMAIL_MODE=on`. O código sobe de 50/dia até 1.000/dia sozinho.

## Lei e boas práticas

- **Brasil (LGPD)**: prospecção B2B por legítimo interesse: contato profissional e pertinente ao cargo,
  origem lícita dos dados (registre de onde veio cada lista), identificação clara, opção de sair em todo
  e-mail e descadastro respeitado para sempre. Nada de lista "de mercado" sem origem.
- **Europa (GDPR/ePrivacy)**: só com consentimento explícito (regra do perfil `europa`).
- **Newsletter**: só inscritos, com registro de quando e onde a pessoa se inscreveu.
