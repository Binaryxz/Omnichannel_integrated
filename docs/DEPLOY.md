# Subir pelo Portainer (VPS da Hostinger, onde está o Chatwoot)

Medido em 29/11: a VPS 145.223.94.51 roda Docker Swarm com Portainer (`cpanel.binaryxz.com`) e Traefik.
O Docker Manager da Hostinger não funciona nela, e o Swarm não monta imagem a partir do código. Por isso
a imagem vem pronta do GitHub (`.github/workflows/imagem.yml`) e a stack é `deploy/portainer-stack.yml`.

1. **DNS** (painel da Hostinger da conta dona de `binaryxz.com`): registro `A`, nome `omni`,
   valor `145.223.94.51`.
2. **Imagem**: no GitHub, Actions → imagem → Run workflow (ou criar a tag `v0.1.0`).
   Sai em `ghcr.io/binaryxz/omnichannel_integrated:latest`, privada.
3. **Acesso do Portainer à imagem**: GitHub → Settings → Developer settings → Personal access tokens
   (classic) → só `read:packages`. Portainer → Registries → Add registry → Custom: URL `ghcr.io`,
   usuário do GitHub e esse token.
4. **Nomes da VPS**: Portainer → Stacks → chatwoot → Editor. Anote a rede externa e o `certresolver`
   dos rótulos `traefik`; se forem diferentes de `network_public` / `letsencryptresolver` / `websecure`,
   troque no `deploy/portainer-stack.yml` antes de colar.
5. **Arquivos protegidos** (Portainer → Swarm → Configs / Secrets → Add):
   - Config `omni_profiles`: conteúdo do `config/profiles.example.yaml` com `physical_address` preenchido.
   - Secret `omni_mailboxes`: conteúdo do `config/mailboxes.example.csv` com as senhas de app do Zoho.
6. **Stack**: Stacks → Add stack → nome `omnichannel` → Web editor → colar o arquivo. Em
   Environment variables, criar: `OMNICHANNEL_API_TOKEN`, `EMAIL_UNSUBSCRIBE_SECRET`, `EMAIL_WEBHOOK_TOKEN`
   (cada um uma senha longa aleatória do gerenciador de senhas, 40+ caracteres), `ANTHROPIC_API_KEY`,
   `EMAIL_VERIFY_API_KEY`, `CHATWOOT_API_TOKEN`, `CHATWOOT_WEBHOOK_TOKEN`. Deploy the stack.
7. **Teste**: `https://omni.binaryxz.com/health` responde `{"ok": true, ...}`. Depois, o
   `OMNICHANNEL_API_TOKEN` vai no formulário seguro da sessão do Claude (passo 5 abaixo).

Atualizar: rodar o passo 2 de novo e, no Portainer, Services → omnichannel_omnichannel → Update
(com "Re-pull image").

# Subir em servidor comum (docker compose)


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
