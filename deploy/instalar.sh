#!/usr/bin/env bash
# Instala o conector de ligações no servidor do Chatwoot, em https://voz.binaryxz.com.
# Uso (como root):  bash instalar.sh
# Pergunta os tokens na hora (não aparecem na tela e não vão para o Git).
set -euo pipefail

DOMINIO="${DOMINIO:-voz.binaryxz.com}"
DIR="${DIR:-/opt/omnichannel}"
REPO="https://github.com/Binaryxz/Omnichannel_integrated"
BRANCH="${BRANCH:-claude/nice-mendel-1z330x}"

ok()   { printf '\033[32m✔ %s\033[0m\n' "$*"; }
info() { printf '\033[36m→ %s\033[0m\n' "$*"; }
erro() { printf '\033[31m✘ %s\033[0m\n' "$*"; exit 1; }

[ "$(id -u)" = 0 ] || erro "rode como root (sudo bash instalar.sh)"

info "1/7 Conferindo o DNS de $DOMINIO"
IP_SERVIDOR=$(curl -s4 https://api.ipify.org || true)
IP_DOMINIO=$(getent ahostsv4 "$DOMINIO" | awk 'NR==1{print $1}' || true)
if [ -z "$IP_DOMINIO" ]; then
  erro "$DOMINIO ainda não existe no DNS. Crie um registro A para $IP_SERVIDOR e rode de novo."
elif [ "$IP_DOMINIO" != "$IP_SERVIDOR" ]; then
  echo "  $DOMINIO aponta para $IP_DOMINIO, mas este servidor é $IP_SERVIDOR."
  read -rp "  Continuar mesmo assim? (s/N) " r; [ "$r" = "s" ] || exit 1
fi
ok "DNS"

info "2/7 Programas necessários"
command -v docker >/dev/null || curl -fsSL https://get.docker.com | sh
docker compose version >/dev/null 2>&1 || apt-get install -y docker-compose-plugin
command -v nginx >/dev/null || apt-get install -y nginx
command -v certbot >/dev/null || apt-get install -y certbot python3-certbot-nginx
command -v git >/dev/null || apt-get install -y git
ok "docker, nginx, certbot, git"

info "3/7 Código em $DIR"
if [ -d "$DIR/.git" ]; then
  git -C "$DIR" fetch -q origin "$BRANCH" && git -C "$DIR" checkout -q -B "$BRANCH" FETCH_HEAD
else
  git clone -q -b "$BRANCH" "$REPO" "$DIR"
fi
cd "$DIR"
[ -f config/profiles.yaml ] || cp config/profiles.example.yaml config/profiles.yaml
ok "código"

info "4/7 Configuração (.env)"
aleatorio() { openssl rand -hex 24; }
pergunta() {  # nome, descrição, secreto(0/1)
  local atual; atual=$(grep -E "^$1=" .env 2>/dev/null | cut -d= -f2- || true)
  if [ -n "$atual" ]; then return; fi
  local v
  if [ "$3" = 1 ]; then read -rsp "  $2: " v; echo; else read -rp "  $2: " v; fi
  sed -i "s|^$1=.*|$1=$v|" .env
}
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s|^CALL_MODE=.*|CALL_MODE=dry-run|; s|^CHATWOOT_URL=.*|CHATWOOT_URL=https://chat.binaryxz.com|" .env
  sed -i "s|^CHATWOOT_WEBHOOK_TOKEN=.*|CHATWOOT_WEBHOOK_TOKEN=$(aleatorio)|" .env
  sed -i "s|^META_VERIFY_TOKEN=.*|META_VERIFY_TOKEN=$(aleatorio)|" .env
  sed -i "s|^OMNICHANNEL_API_TOKEN=.*|OMNICHANNEL_API_TOKEN=$(aleatorio)|" .env
fi
pergunta CHATWOOT_API_TOKEN "Token de acesso do Chatwoot (Perfil > Token de acesso)" 1
pergunta META_TOKEN_BM1 "Token do usuário do sistema da Meta (BM1, números do Brasil)" 1
pergunta META_TOKEN_BM2 "Token do usuário do sistema da Meta (BM2, Europa; Enter para pular)" 1
pergunta META_APP_SECRET "Chave secreta do app da Meta do conector (Configurações > Básico)" 1
pergunta ELEVENLABS_API_KEY "Chave da API da ElevenLabs" 1
chmod 600 .env
ok ".env"

info "5/7 Subindo o serviço"
mkdir -p deploy/data
(cd deploy && docker compose up -d --build)
for i in $(seq 1 30); do curl -sf http://127.0.0.1:8090/health >/dev/null && break; sleep 2; done
curl -sf http://127.0.0.1:8090/health >/dev/null || { (cd deploy && docker compose logs --tail 50); erro "o serviço não respondeu"; }
ok "serviço rodando em 127.0.0.1:8090"

info "6/7 nginx + HTTPS"
sed "s/voz.binaryxz.com/$DOMINIO/g" deploy/nginx-voz.conf > /etc/nginx/sites-available/"$DOMINIO"
ln -sf /etc/nginx/sites-available/"$DOMINIO" /etc/nginx/sites-enabled/"$DOMINIO"
nginx -t && systemctl reload nginx
certbot --nginx -d "$DOMINIO" --non-interactive --agree-tos --register-unsafely-without-email --redirect || \
  echo "  (certbot falhou: confira o DNS e rode: certbot --nginx -d $DOMINIO)"
if command -v ufw >/dev/null && ufw status | grep -q active; then
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw allow 10000:65535/udp >/dev/null
  ok "firewall: 80, 443 e UDP 10000-65535 liberados"
fi
ok "https://$DOMINIO"

info "7/7 Conferindo"
docker exec omnichannel omnichannel check || true
docker exec omnichannel omnichannel whatsapp || true
curl -s "https://$DOMINIO/health"; echo

VERIFY=$(grep ^META_VERIFY_TOKEN= .env | cut -d= -f2-)
CWTOK=$(grep ^CHATWOOT_WEBHOOK_TOKEN= .env | cut -d= -f2-)
cat <<FIM

Pronto. Falta configurar dois avisos (webhooks) e ligar o modo real:

1) App da Meta do conector (developers.facebook.com > app > WhatsApp > Configuração):
   URL de callback:      https://$DOMINIO/webhooks/meta
   Token de verificação: $VERIFY
   Campos:               calls, messages
   E inscreva o app na conta do WhatsApp:
   curl -X POST "https://graph.facebook.com/v23.0/1358750909221624/subscribed_apps" -H "Authorization: Bearer TOKEN_DO_APP"

2) Chatwoot (Configurações > Integrações > Webhooks, contas 2 e 8):
   https://$DOMINIO/webhooks/chatwoot?token=$CWTOK
   Eventos: Conversa criada, Conversa atualizada, Mensagem criada

3) Ligar de verdade: em $DIR/.env troque CALL_MODE=dry-run por CALL_MODE=on e rode
   cd $DIR/deploy && docker compose up -d

Teste: etiqueta "ligar" na conversa de teste do Chatwoot.
FIM
