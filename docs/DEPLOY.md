# Subir o plugin no servidor (uma vez)

O servidor envia os e-mails o dia todo; o Claude administra de longe pela API `/admin/email/*`.
As senhas das caixas ficam só neste servidor.

## 1. Requisitos

- Linux com Docker e Docker Compose (o servidor do Chatwoot serve, se tiver ~1 GB de RAM livre).
- Um endereço HTTPS público para o plugin, ex.: `omni.binaryxz.com` (link de descadastro, webhooks e
  administração). DNS: `A omni.binaryxz.com → IP do servidor`.
- Saída liberada para as portas 465 e 993 (SMTP/IMAP do Zoho).

## 2. Baixar e configurar

```bash
git clone -b claude/stoic-clarke-tqcwml https://github.com/binaryxz/omnichannel_integrated.git
cd omnichannel_integrated
cp .env.example .env
cp config/profiles.example.yaml config/profiles.yaml
cp config/mailboxes.example.csv config/mailboxes.csv
chmod 600 .env config/mailboxes.csv
```

No `.env` (editar com `nano .env`):
- `EMAIL_MODE=dry-run` (só o Gabriel muda para `on`, depois do teste)
- `EMAIL_PUBLIC_URL=https://omni.binaryxz.com`
- `EMAIL_UNSUBSCRIBE_SECRET`, `EMAIL_WEBHOOK_TOKEN` e `OMNICHANNEL_API_TOKEN`: um código aleatório cada
  (`openssl rand -hex 32`). O `OMNICHANNEL_API_TOKEN` é o token da administração remota.
- `EMAIL_VERIFY=millionverifier`, `EMAIL_VERIFY_API_KEY`, `ANTHROPIC_API_KEY`
- Chatwoot (já existentes): `CHATWOOT_URL`, `CHATWOOT_API_TOKEN`, `CHATWOOT_WEBHOOK_TOKEN`

No `config/mailboxes.csv`: uma linha por caixa do Zoho, com a **senha de app** (modelo no arquivo).
No `config/profiles.yaml`: `physical_address` e `enabled: true` no `email:` do `binary_br`.

## 3. Subir

```bash
docker compose up -d --build
docker compose exec omnichannel omnichannel email check
```

## 4. HTTPS (nginx, se o servidor já usa nginx para o Chatwoot)

```nginx
server {
    server_name omni.binaryxz.com;
    location / { proxy_pass http://127.0.0.1:8090; proxy_set_header Host $host; }
    listen 443 ssl;   # certificado: certbot --nginx -d omni.binaryxz.com
}
```

Teste: `curl https://omni.binaryxz.com/health` deve responder `{"ok": true, ...}`.

## 5. Liberar a administração para o Claude

Na sessão do Claude Code, o Claude pede o token pelo formulário seguro (host `omni.binaryxz.com`,
cabeçalho `Authorization: Bearer`). Cole lá o `OMNICHANNEL_API_TOKEN`, **nunca no chat**. A partir daí
ele cria campanhas, lê os textos, acompanha o relatório e pausa o envio pela API. Ele não consegue mudar
o `EMAIL_MODE` nem ver senhas: isso só existe no `.env` deste servidor.

## Rotas de administração (Authorization: Bearer OMNICHANNEL_API_TOKEN)

| Rota | Faz |
|---|---|
| `GET /admin/email/status` | modo, perfis, remetentes, aquecimento, caixas em descanso, fila |
| `GET /admin/email/report?por=campaign\|sender\|day` | enviados, respostas, bounce, spam, descadastros |
| `GET /admin/email/queue` / `GET /admin/email/preview` | fila e textos gerados |
| `POST /admin/email/campaigns` | `{profile, name, label}` (Chatwoot) ou `{profile, name, csv_text}` |
| `POST /admin/email/pause` / `resume` | `{profile, reason}` |
| `POST /admin/email/run` / `poll` | processa a fila / lê as caixas agora |
| `POST /admin/email/unsubscribe` | `{email}` |
| `GET /admin/email/dns?domain=...` | SPF, DKIM, DMARC, MX |

## Atualizar

```bash
git pull && docker compose up -d --build
```
