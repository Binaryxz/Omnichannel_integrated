# E-mail em massa com credibilidade

Canal de e-mail do plugin: campanha → fila → regras → texto escrito pela IA para cada contato →
envio pelo remetente da vez → bounces, reclamações e descadastros voltam e bloqueiam novos envios.
O resultado aparece na conversa do Chatwoot (nota privada e etiquetas), como nas ligações.

## Decisão atual: prospecção fria pelo Infraforge (28/11)

Histórico: o Brevo bloqueava a conta toda hora porque o envio era para lista fria, e os termos dele
(e de Mailgun, SendGrid, SES, Mailjet) proíbem isso. Zoho e Google Workspace funcionariam, mas a
política de uso deles também veta envio em massa não solicitado. O Gabriel pediu "fazer de forma
correta, com o melhor custo-benefício", com meta de 500 e-mails por dia.

- **Infraforge**: infraestrutura privada vendida para prospecção fria. Cada caixa é uma conta SMTP/IMAP
  comum. Custo estimado: ~US$ 4 por caixa por mês (mínimo de 10) + ~US$ 14 por domínio por ano;
  IP dedicado opcional (~US$ 99 por mês), dispensável no início. Preços tirados de comparações do
  setor: confirmar no site antes de contratar, junto com os termos de uso e o acesso SMTP/IMAP.
- **Conta**: 500/dia = **20 caixas × 25/dia**, em **5 domínios secundários** (até 4 caixas por domínio).
  ~US$ 80 por mês + domínios. Acima de ~900/dia, o Inframail (preço fixo) passa a compensar.
- **MillionVerifier** antes de cada envio (~US$ 15 por mês nesse volume): mantém o bounce abaixo de 2%.
- **Brevo** fica só para a newsletter e para a Europa (públicos com consentimento), se forem usados.
- O domínio raiz `binaryxz.com` (Zoho, e-mail do dia a dia) nunca é usado em disparos.

| Perfil | Público | Transporte | Quem recebe |
|---|---|---|---|
| `binary_br` | `cold` | caixas do Infraforge (`config/mailboxes.csv`) | empresas no Brasil (B2B), lista verificada |
| `europa` | `consent` | Brevo | só com consentimento explícito |
| `newsletter` | `newsletter` | Brevo | só inscritos |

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
- Caixas de prospecção: cada linha de `config/mailboxes.csv` (fora do Git) vira um remetente. Aquecimento
  de 5/dia subindo 2 por dia até 25, no máximo 5 por hora, 10 a 15 minutos entre envios da mesma caixa,
  no máximo 100 por domínio por dia.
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

1. **Infraforge**: conferir preço, termos (prospecção fria permitida) e acesso SMTP/IMAP; contratar
   5 domínios secundários parecidos com a marca (ex.: `binaryxz.com.br`, `usebinaryxz.com`), com o site
   redirecionando para `binaryxz.com`, e 20 caixas em nome de pessoas (4 por domínio). O Infraforge
   configura SPF, DKIM e DMARC; `omnichannel email check` confere.
2. **`config/mailboxes.csv`** no servidor (modelo em `config/mailboxes.example.csv`): uma linha por caixa
   com SMTP, IMAP e senha. Nunca no Git, nunca no chat.
3. **MillionVerifier**: `EMAIL_VERIFY=millionverifier` e `EMAIL_VERIFY_API_KEY` no `.env` do servidor.
4. **Servidor do plugin**: `EMAIL_PUBLIC_URL` (link de descadastro), `EMAIL_UNSUBSCRIBE_SECRET`,
   `EMAIL_WEBHOOK_TOKEN`, `ANTHROPIC_API_KEY`.
5. **Perfil `binary_br`**: `physical_address`, revisar `prompts/email_binary_br.md` e o modelo de reserva;
   `enabled: true`.
6. **Aquecimento**: ~10 dias até 25/dia por caixa (o código controla). 500/dia a partir da 3ª ou 4ª semana.
7. **Teste**: `EMAIL_MODE=dry-run` com 5 leads reais e leitura em `omnichannel email previa`; primeiro
   envio real só para endereços do Gabriel; depois `EMAIL_MODE=on`.
8. **Respostas no Chatwoot** (opcional): conectar as caixas como caixas de e-mail do Chatwoot para
   responder por lá. Sem isso, o plugin já põe a resposta como nota na conversa (quando o lead veio
   do Chatwoot) e mostra em `omnichannel email fila`.

## Lei e boas práticas

- **Brasil (LGPD)**: prospecção B2B por legítimo interesse: contato profissional e pertinente ao cargo,
  origem lícita dos dados (registre de onde veio cada lista), identificação clara, opção de sair em todo
  e-mail e descadastro respeitado para sempre. Nada de lista "de mercado" sem origem.
- **Europa (GDPR/ePrivacy)**: só com consentimento explícito (regra do perfil `europa`).
- **Newsletter**: só inscritos, com registro de quando e onde a pessoa se inscreveu.
