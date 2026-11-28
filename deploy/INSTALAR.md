# Instalar o conector de ligações no servidor do Chatwoot

Endereço público do serviço: `https://voz.binaryxz.com` (subdomínio novo no mesmo servidor).

## 1. DNS
Crie o registro `A` de `voz.binaryxz.com` apontando para o mesmo IP de `chat.binaryxz.com`.

## 2. Código e configuração
```bash
cd /opt && git clone https://github.com/Binaryxz/Omnichannel_integrated omnichannel && cd omnichannel
cp .env.example .env && cp config/profiles.example.yaml config/profiles.yaml
```
Preencha o `.env` (nunca vai para o Git):
- `CALL_MODE=dry-run` no começo; `on` depois do teste.
- `CHATWOOT_URL=https://chat.binaryxz.com`, `CHATWOOT_API_TOKEN`, `CHATWOOT_WEBHOOK_TOKEN` (valor longo aleatório).
- `META_TOKEN_BM1`, `META_TOKEN_BM2` (tokens novos dos usuários do sistema).
- `META_APP_SECRET` (Chave secreta do app da Meta do conector) e `META_VERIFY_TOKEN` (valor longo aleatório).
- `ELEVENLABS_API_KEY`, `OMNICHANNEL_API_TOKEN` (valor longo aleatório).

## 3. Subir
```bash
cd deploy && docker compose up -d --build && docker compose logs -f
```
Firewall: libere **UDP de saída e de entrada nas portas altas** (WebRTC; ex.: `ufw allow 10000:65535/udp`)
e 80/443 TCP (nginx).

## 4. nginx + HTTPS
```bash
cp deploy/nginx-voz.conf /etc/nginx/sites-available/voz.binaryxz.com
ln -s /etc/nginx/sites-available/voz.binaryxz.com /etc/nginx/sites-enabled/
nginx -t && systemctl reload nginx && certbot --nginx -d voz.binaryxz.com
curl https://voz.binaryxz.com/health
```

## 5. App da Meta (eventos de chamada)
O app do Chatwoot continua com o webhook dele. O conector usa **outro app** da mesma empresa
(ex.: o app 1463016661775972, do token do usuário do sistema), configurado em
developers.facebook.com → app → WhatsApp → Configuração:
- URL de callback: `https://voz.binaryxz.com/webhooks/meta`, token de verificação = `META_VERIFY_TOKEN`;
- Campos assinados: **calls** (e **messages**, para saber na hora quando o contato aceita o pedido de ligação).

Depois, inscreva esse app na conta do WhatsApp de cada número (com o token do usuário do sistema do app):
```bash
curl -X POST "https://graph.facebook.com/v23.0/WABA_ID/subscribed_apps" -H "Authorization: Bearer TOKEN"
```
Na Meta, o número precisa estar com chamadas ligadas, **SIP desligado** e SRTP em DTLS
(`omnichannel whatsapp` mostra).

## 6. Agente de voz
O agente da ElevenLabs precisa falar em PCM: em Agents → Aline → Voz/Avançado, formato de saída
`PCM 16000 Hz` e de entrada `PCM 16000 Hz`.

## 7. Chatwoot
Configurações → Integrações → Webhooks da conta 2 (e 8): `https://voz.binaryxz.com/webhooks/chatwoot?token=CHATWOOT_WEBHOOK_TOKEN`,
eventos Conversa criada, Conversa atualizada e Mensagem criada.

## 8. Teste
Com `CALL_MODE=on`, na conversa de teste do Chatwoot coloque a etiqueta `ligar` (ou nota privada
`/ligar teste`). O resultado volta na conversa como nota privada.
