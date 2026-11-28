# E-mail em massa com credibilidade

Canal de e-mail do plugin: campanha → fila → regras → texto escrito pela IA para cada contato →
envio pelo remetente da vez → bounces, reclamações e descadastros voltam e bloqueiam novos envios.
O resultado aparece na conversa do Chatwoot (nota privada e etiquetas), como nas ligações.

## Decisão: tudo pelo Brevo (28/11, Gabriel: "sistemas mais simples")

- Todos os perfis saem pela **API transacional do Brevo**, de um subdomínio só:
  **`contato.binaryxz.com`**, autenticado no Brevo (DKIM do Brevo + código de verificação + DMARC).
  Sem servidor próprio, sem IP para aquecer. O Brevo cuida da entrega e o plugin cuida das regras.
- O domínio raiz `binaryxz.com` (Zoho, e-mail do dia a dia) não é usado em disparos.
- **Lista fria não entra.** Os termos do Brevo proíbem lista comprada ou raspada e suspendem a conta.
  É a mesma conta que verifica o `binaryxz.com` e recebe os relatórios DMARC. Por isso, os públicos são:

| Perfil | Público | Quem recebe |
|---|---|---|
| `binary_br` | `contacts` | quem já escreveu para a Binary XZ numa conversa do Chatwoot (ou CSV com `consentimento=sim`) |
| `europa` | `consent` | só com consentimento explícito (etiqueta `email-ok` ou atributo `email_consent`) |
| `newsletter` | `newsletter` | só inscritos (atributo `newsletter_opt_in`) |

- O código ainda sabe enviar por SMTP próprio (público `cold`), caso um dia vocês queiram prospecção
  fria. Hoje não é usado, e o público `cold` nunca sai pelo Brevo.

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
- Público `contacts`: só sai para quem escreveu na conversa (mensagem do contato, não nota interna).
- Prospecção fria (`cold`) nunca sai pelo Brevo (o código recusa o remetente).
- Bounce permanente, reclamação ou descadastro: endereço suprimido para sempre, e-mails na fila para
  ele cancelados, etiqueta e nota na conversa.

## Como usar

```bash
omnichannel email check                      # configuração, remetentes, aquecimento, DNS
omnichannel email brevo                      # conta, domínio e DNS pedido pelo Brevo, webhook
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

1. **Chave do Brevo**: Brevo → SMTP & API → API Keys. Cadastrar como `EMAIL_BREVO_API_KEY` no `.env` do
   servidor (ou como segredo de rede do ambiente para `api.brevo.com`). Nunca colar no chat.
2. **Domínio**: `omnichannel email brevo --criar-dominio` cria `contato.binaryxz.com` no Brevo e lista os
   registros DNS que ele pede (código `brevo-code`, DKIM e DMARC). O Gabriel cria esses registros no
   provedor de DNS do `binaryxz.com`; depois `omnichannel email brevo --autenticar`. Sugestão de DMARC do
   subdomínio: `_dmarc.contato.binaryxz.com TXT "v=DMARC1; p=quarantine; adkim=s; aspf=s;
   rua=mailto:rua@dmarc.brevo.com"`.
3. **Conta do Brevo**: desligar o rastreamento de abertura e clique nos e-mails transacionais (o link
   reescrito e o pixel pioram a entrega). Conferir se o plano tem volume para as campanhas.
4. **Servidor do plugin** com URL pública (`EMAIL_PUBLIC_URL`), `EMAIL_UNSUBSCRIBE_SECRET`,
   `EMAIL_WEBHOOK_TOKEN`, `ANTHROPIC_API_KEY`; depois `omnichannel email brevo --criar-webhook`.
5. **Perfil**: `physical_address` (endereço da empresa no rodapé), revisar `prompts/email_*.md` e o
   modelo de reserva; `enabled: true`.
6. **Teste**: `EMAIL_MODE=dry-run` com 5 contatos reais e leitura em `omnichannel email previa`;
   primeiro envio real (`EMAIL_MODE=on`) só para endereços do Gabriel.
7. **Depois**: Google Postmaster Tools para `contato.binaryxz.com`; DMARC do raiz de `p=none` para
   `quarantine` quando os relatórios estiverem limpos.

## Lei e boas práticas

- **Brasil (LGPD)**: retorno para quem procurou a Binary XZ se apoia em legítimo interesse, com
  identificação clara, opção de sair em todo e-mail e descadastro respeitado para sempre.
- **Europa (GDPR/ePrivacy)**: só com consentimento explícito (regra do perfil `europa`).
- **Newsletter**: só inscritos, com registro de quando e onde a pessoa se inscreveu.
