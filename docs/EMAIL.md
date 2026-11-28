# E-mail em massa com credibilidade

Canal de e-mail do plugin: campanha → fila → regras → texto escrito pela IA para cada contato →
envio pelo remetente da vez → bounces, reclamações e descadastros voltam e bloqueiam novos envios.
O resultado aparece na conversa do Chatwoot (nota privada e etiquetas), como nas ligações.

## Decisão: por onde o e-mail sai

O Gabriel pediu "o melhor, descentralizado, sem permissão de terceiros e com credibilidade".

- **Não existe rede descentralizada de e-mail que chegue à caixa de entrada do Gmail ou do Outlook.**
  Projetos como Dmail e EtherMail só falam entre si. Quem decide se o e-mail chega é o provedor de
  quem recebe, e ele olha SPF, DKIM, DMARC e a reputação do domínio e do IP.
- **Sem permissão de terceiros = servidor de envio próprio (MTA).** Provedores como Brevo, MailerSend
  e SES proíbem lista fria nos termos de uso e suspendem a conta. Um MTA próprio (recomendado:
  **KumoMTA**, código aberto, feito para volume, com aquecimento e limites por provedor; alternativa
  mais simples: **Postal**) num servidor com IP fixo, porta 25 liberada e DNS reverso (PTR) não
  depende da aprovação de ninguém. A reputação passa a ser 100% do domínio e do IP de vocês.
  Nuvens descentralizadas (ex.: Flux) não servem para isso: IP muda, não há PTR e a porta 25 costuma
  ser bloqueada.
- **Descentralizado na prática = vários remetentes e transportes independentes.** Cada perfil tem
  vários remetentes; cada remetente aponta para um transporte (MTA próprio, outro MTA, uma caixa
  postal, o Brevo). O plugin reveza entre eles, respeita o limite de cada um, e se um falhar o
  próximo assume. Nenhum fornecedor sozinho para os envios.
- **Fluxos separados por tipo de público** (reputação de um não contamina o outro):

| Perfil | Público | Subdomínio | Transporte |
|---|---|---|---|
| `binary_br` | prospecção fria BR (B2B) | `contato.binaryxz.com` | MTA próprio (SMTP) |
| `europa` | só com consentimento explícito | `news.binaryxz.com` | Brevo (já verificado no domínio) |
| `newsletter` | inscritos (opt-in) | `news.binaryxz.com` | Brevo |

  O e-mail do dia a dia continua no domínio raiz (`binaryxz.com`, Zoho) e não é usado em disparos.

## O que o código garante

- `EMAIL_MODE=dry-run` (padrão): gera o texto com a IA e guarda na fila, sem enviar
  (`omnichannel email previa`). No máximo 10 por perfil por ciclo, para não gastar IA à toa.
- Antes de cada envio: lista de supressão global, etiqueta `nao-enviar-email` ou atributo
  `nao_enviar_email`/`email_opt_out`, consentimento nos públicos `consent`/`newsletter`, no máximo N
  e-mails por contato em 30 dias (entre campanhas), validação do endereço (sintaxe, descartável,
  webmail pessoal e caixa de função na prospecção, MX do domínio).
- Ritmo: horário e dias do perfil, aquecimento por remetente (ex.: 10/dia subindo 5 por dia até 40),
  teto por hora, intervalo mínimo com variação aleatória, um envio por remetente por ciclo.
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
- Prospecção fria nunca sai pelo Brevo (o código recusa o remetente).
- Bounce permanente, reclamação ou descadastro: endereço suprimido para sempre, e-mails na fila para
  ele cancelados, etiqueta e nota na conversa.

## Como usar

```bash
omnichannel email check                      # configuração, remetentes, aquecimento, DNS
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
- Webhooks de eventos: Brevo → `https://SERVIDOR/webhooks/email/brevo?token=EMAIL_WEBHOOK_TOKEN`
  (eventos: hard_bounce, soft_bounce, spam, unsubscribed, invalid_email, blocked);
  KumoMTA (log hook) → `https://SERVIDOR/webhooks/email/mta?token=...` (registre o cabeçalho Message-ID).

## Infraestrutura a montar (pendente)

1. **Servidor do MTA** (prospecção): VPS com IP fixo dedicado e porta 25 de saída liberada (ex.:
   Hetzner ou OVH, após pedido de liberação), PTR do IP → `mta.binaryxz.com`. Instalar KumoMTA com
   DKIM 2048 bits para `contato.binaryxz.com`, SMTP de submissão autenticado na 587 (é o
   `EMAIL_SMTP_MTA` do `.env`) e log hook de bounces para o webhook acima.
2. **DNS de `contato.binaryxz.com`** (o Gabriel cria no provedor de DNS):
   - `A mta.binaryxz.com → IP do servidor` (e o PTR no painel da VPS);
   - `TXT contato.binaryxz.com "v=spf1 ip4:IP_DO_SERVIDOR -all"`;
   - `TXT <seletor>._domainkey.contato.binaryxz.com "v=DKIM1; k=rsa; p=..."` (chave gerada no MTA);
   - `TXT _dmarc.contato.binaryxz.com "v=DMARC1; p=quarantine; adkim=s; aspf=s; rua=mailto:rua@dmarc.brevo.com"`;
   - `MX contato.binaryxz.com` para receber respostas e bounces, ou `reply_to` apontando para uma caixa
     do Zoho/Chatwoot (respostas precisam chegar a uma pessoa).
3. **`news.binaryxz.com` no Brevo**: autenticar o subdomínio no painel (o Brevo mostra os registros
   DKIM e o código de verificação), SPF `include:spf.brevo.com`, DMARC próprio. Desligar rastreamento de
   abertura e clique na conta (piora a entrega).
4. **Domínio raiz**: o DMARC de `binaryxz.com` está em `p=none`. Depois de 2 a 4 semanas de relatórios
   limpos, subir para `p=quarantine` e depois `p=reject`.
5. **Monitoramento**: cadastrar os subdomínios no Google Postmaster Tools e no Microsoft SNDS.
6. **Aquecimento**: só para endereços que já falaram com a Binary XZ, ou que respondem, nas 2
   primeiras semanas. Volume baixo e constante. Fria em escala só depois de a reputação aparecer
   como "alta" no Postmaster.
7. **No `.env` do servidor**: `EMAIL_PUBLIC_URL`, `EMAIL_UNSUBSCRIBE_SECRET`, `EMAIL_WEBHOOK_TOKEN`,
   `EMAIL_SMTP_MTA`, `EMAIL_BREVO_API_KEY`, `ANTHROPIC_API_KEY`; no perfil, `physical_address`.

## Lei e boas práticas

- **Brasil (LGPD)**: prospecção B2B pode se apoiar em legítimo interesse, desde que o contato seja
  profissional e pertinente ao cargo, a origem dos dados seja lícita, haja identificação clara e opção
  de sair em todo e-mail, e o descadastro seja respeitado para sempre. Não comprar lista "de mercado".
- **Europa (GDPR/ePrivacy)**: só com consentimento explícito (regra do perfil `europa`).
- **Newsletter**: só inscritos, com registro de quando e onde a pessoa se inscreveu.
