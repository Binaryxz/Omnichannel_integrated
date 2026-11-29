"""Servidor HTTP do plugin.

  GET  /health
  POST /webhooks/chatwoot?token=...   eventos do Chatwoot (etiqueta "ligar" ou nota privada "/ligar ...")
  POST /webhooks/elevenlabs           resultado das ligações (assinatura HMAC)
  POST /calls                         pedido de ligação vindo de um agente (Authorization: Bearer ...)
  GET  /calls                         últimas ligações da fila (Authorization: Bearer ...)

E-mail (quando o canal está configurado):
  POST /webhooks/email/brevo?token=...   eventos do Brevo (bounce, spam, descadastro...)
  POST /webhooks/email/mta?token=...     eventos do MTA próprio (formato do KumoMTA ou {event,email,message_id})
  GET  /email/unsubscribe?t=...          página de descadastro
  POST /email/unsubscribe?t=...          descadastro em um clique (RFC 8058)
  POST /emails                           e-mail para uma conversa ou endereço (Authorization: Bearer ...)
  GET  /emails                           últimos e-mails da fila (Authorization: Bearer ...)
"""
from __future__ import annotations

import hmac
import re
import json
import logging
import threading
from contextlib import asynccontextmanager
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .email.service import EmailService
from .service import VoiceService
from .voice.elevenlabs import parse_webhook, verify_signature

log = logging.getLogger("omnichannel.server")

COMMAND = "/ligar"


class CallIn(BaseModel):
    account_id: int
    conversation_id: int
    reason: str = ""


class CampaignIn(BaseModel):
    profile: str
    name: str
    label: str | None = None        # conversas do Chatwoot com esta etiqueta
    csv_text: str | None = None     # ou a lista em CSV (email,nome,empresa,...)
    brief: str = ""
    limit: int | None = None


class ProfileIn(BaseModel):
    profile: str
    reason: str = "pausa manual"


class AddressIn(BaseModel):
    email: str


class EmailIn(BaseModel):
    profile: str
    campaign: str = "api"
    brief: str = ""
    account_id: int | None = None
    conversation_id: int | None = None
    email: str | None = None
    name: str = ""
    context: dict[str, str] = {}


UNSUB_PAGE = """<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Descadastro</title></head>
<body style="font-family:Arial,sans-serif;max-width:520px;margin:48px auto;padding:0 16px;color:#222">{body}</body></html>"""


def brevo_events(payload: Any) -> list[tuple[str, str, str, str]]:
    items = payload if isinstance(payload, list) else [payload]
    return [(str(i.get("event") or ""), str(i.get("email") or ""), str(i.get("message-id") or i.get("message_id") or ""),
             str(i.get("reason") or "")) for i in items if isinstance(i, dict)]


POSTAL_STATUS = {"HardFail": "hard_bounce", "SoftFail": "soft_bounce", "Sent": "delivered", "Held": "held",
                 "Bounced": "hard_bounce"}


def postal_event(body: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """Webhook do Postal: com envelope {event, payload} ou só o payload (como na documentação)."""
    event = str(body.get("event") or "")
    data = body.get("payload") if isinstance(body.get("payload"), dict) else body
    if event == "MessageBounced" or ("original_message" in data and "bounce" in data):
        orig = data.get("original_message") or {}
        bounce = data.get("bounce") or {}
        return ("hard_bounce", str(orig.get("to") or ""), str(orig.get("message_id") or ""),
                str(bounce.get("subject") or "bounce")[:200])
    msg = data.get("message")
    if isinstance(msg, dict) and "status" in data:
        status = str(data.get("status") or "")
        kind = POSTAL_STATUS.get(status) or {"MessageDeliveryFailed": "hard_bounce", "MessageDelayed": "soft_bounce",
                                            "MessageSent": "delivered", "MessageHeld": "held"}.get(event, status.lower())
        if kind == "hard_bounce":
            from .email.transports import classify_smtp
            text = f"{data.get('details') or ''} {data.get('output') or ''}"
            code = int((re.search(r"\b([45]\d\d)\b", text) or [0, 550])[1])
            if classify_smtp(code, text) == "sender":
                kind = "policy_block"   # o provedor de quem recebe recusou por reputação/política: não é o endereço
        return (kind, str(msg.get("to") or ""), str(msg.get("message_id") or ""),
                f"{status} {data.get('details') or ''} {data.get('output') or ''}".strip()[:300])
    return None


def mta_events(payload: Any) -> list[tuple[str, str, str, str]]:
    """Postal, registro de log do KumoMTA ou formato simples {event, email, message_id, detail}."""
    out = []
    for i in payload if isinstance(payload, list) else [payload]:
        if not isinstance(i, dict):
            continue
        postal = postal_event(i)
        if postal:
            out.append(postal)
            continue
        if "type" in i and "recipient" in i:  # KumoMTA log hook
            kind = str(i["type"])
            code = int((i.get("response") or {}).get("code") or 0)
            event = {"Bounce": "hard_bounce" if code >= 500 else "soft_bounce", "Feedback": "complaint",
                     "TransientFailure": "soft_bounce", "Delivery": "delivered"}.get(kind, kind.lower())
            headers = i.get("headers") or {}
            ref = str(headers.get("Message-ID") or headers.get("Message-Id") or i.get("id") or "")
            out.append((event, str(i["recipient"]), ref, str((i.get("response") or {}).get("content") or "")))
        else:
            out.append((str(i.get("event") or ""), str(i.get("email") or ""), str(i.get("message_id") or ""),
                        str(i.get("detail") or "")))
    return out


def trigger_from_chatwoot(payload: dict[str, Any], trigger_label: str) -> tuple[int, int, int | None, str] | None:
    """(conta, conversa, caixa, motivo) quando o evento pede ligação; senão None."""
    event = payload.get("event")
    account_id = (payload.get("account") or {}).get("id")
    if event in ("conversation_updated", "conversation_created"):
        if trigger_label not in (payload.get("labels") or []):
            return None
        attrs = payload.get("custom_attributes") or {}
        reason = str(attrs.get("motivo_ligacao") or "pedido pela etiqueta no Chatwoot")
        return int(account_id), int(payload["id"]), payload.get("inbox_id"), reason
    if event == "message_created" and payload.get("private"):
        content = (payload.get("content") or "").strip()
        if not content.lower().startswith(COMMAND):
            return None
        conv = payload.get("conversation") or {}
        reason = content[len(COMMAND):].strip() or "pedido por nota no Chatwoot"
        return int(account_id), int(conv["id"]), conv.get("inbox_id"), reason
    return None


def create_app(service: VoiceService, run_scheduler: bool = True, email: EmailService | None = None) -> FastAPI:
    settings = service.settings
    lock = threading.RLock()
    stop = threading.Event()

    def guarded(fn, *args, **kw):
        with lock:
            try:
                return fn(*args, **kw)
            except Exception:
                log.exception("erro em %s", getattr(fn, "__name__", fn))
                raise

    def loop() -> None:
        while not stop.wait(settings.scheduler_interval_seconds):
            try:
                guarded(service.tick)
            except Exception:
                pass
            if email is not None:
                try:
                    guarded(email.tick)
                except Exception:
                    pass

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        thread = None
        if run_scheduler:
            thread = threading.Thread(target=loop, name="omnichannel-scheduler", daemon=True)
            thread.start()
        log.warning("Plugin de ligações ativo (CALL_MODE=%s)", settings.mode)
        yield
        stop.set()

    app = FastAPI(title="Omnichannel · Ligações", lifespan=lifespan)

    def require_api_token(request: Request) -> None:
        expected = settings.api_token
        got = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not expected or not hmac.compare_digest(got, expected):
            raise HTTPException(401, "token inválido")

    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "mode": settings.mode,
                "profiles": {p.name: ("pronto" if p.ready else "ligado, falta configurar" if p.enabled else "desligado")
                             for p in service.profiles.items}}

    @app.post("/webhooks/chatwoot")
    async def chatwoot_webhook(request: Request, background: BackgroundTasks) -> dict:
        token = settings.chatwoot_webhook_token
        if not token or not hmac.compare_digest(request.query_params.get("token", ""), token):
            raise HTTPException(401, "token inválido")
        payload = await request.json()
        if email is not None:
            email_trigger(payload, background)
        found = trigger_from_chatwoot(payload, service.labels.trigger)
        if found is None:
            return {"ignored": payload.get("event")}
        account_id, conversation_id, inbox_id, reason = found
        background.add_task(guarded, service.request_call, account_id, conversation_id, reason,
                            "chatwoot", inbox_id)
        return {"accepted": conversation_id}

    def email_trigger(payload: dict[str, Any], background: BackgroundTasks) -> None:
        """Etiqueta "enviar-email" na conversa: o contato entra na campanha "chatwoot" do perfil da conta."""
        if payload.get("event") not in ("conversation_updated", "conversation_created"):
            return
        if email.labels.trigger not in (payload.get("labels") or []):
            return
        account_id = int((payload.get("account") or {}).get("id") or 0)
        profile = next((p for p in email.profiles.items if p.account_id == account_id and p.enabled), None)
        sender = ((payload.get("meta") or {}).get("sender")) or {}
        if profile is None or not sender.get("email"):
            return
        background.add_task(guarded, email.enqueue_one, profile.name, "chatwoot", sender["email"],
                            str(sender.get("name") or ""), account_id, int(payload["id"]))

    @app.post("/webhooks/elevenlabs")
    async def elevenlabs_webhook(request: Request) -> dict:
        raw = await request.body()
        secret = settings.elevenlabs_webhook_secret
        if not secret or not verify_signature(raw, request.headers.get("elevenlabs-signature"), secret):
            raise HTTPException(401, "assinatura inválida")
        outcome = parse_webhook(json.loads(raw))
        if outcome is None:
            return {"ignored": "evento sem resultado"}
        return guarded(service.handle_outcome, outcome)

    @app.post("/calls")
    def create_call(body: CallIn, request: Request) -> dict:
        require_api_token(request)
        return guarded(service.request_call, body.account_id, body.conversation_id, body.reason, "api")

    @app.get("/calls")
    def list_calls(request: Request, limit: int = 50) -> list[dict]:
        require_api_token(request)
        return [dict(r) for r in service.store.recent(min(limit, 500))]

    if email is None:
        return app

    def require_email_token(request: Request) -> None:
        token = email.settings.webhook_token
        if not token or not hmac.compare_digest(request.query_params.get("token", ""), token):
            raise HTTPException(401, "token inválido")

    @app.post("/webhooks/email/brevo")
    async def brevo_webhook(request: Request) -> dict:
        require_email_token(request)
        events = brevo_events(await request.json())
        return {"processed": [guarded(email.handle_event, *e) for e in events]}

    @app.post("/webhooks/email/mta")
    async def mta_webhook(request: Request) -> dict:
        require_email_token(request)
        events = mta_events(await request.json())
        return {"processed": [guarded(email.handle_event, *e) for e in events]}

    @app.get("/email/unsubscribe", response_class=HTMLResponse)
    def unsubscribe_page(t: str = "") -> str:
        # GET só mostra a confirmação: antivírus e pré-visualizações abrem links sozinhos.
        from html import escape
        return UNSUB_PAGE.format(body=(
            "<h2>Não quer mais receber nossos e-mails?</h2>"
            f"<form method=\"post\" action=\"/email/unsubscribe?t={escape(t)}\">"
            "<button style=\"font-size:16px;padding:10px 18px\">Descadastrar</button></form>"))

    @app.post("/email/unsubscribe", response_class=HTMLResponse)
    def unsubscribe(t: str = "") -> str:
        found = guarded(email.unsubscribe_token, t)
        if not found:
            raise HTTPException(400, "link de descadastro inválido")
        return UNSUB_PAGE.format(body="<h2>Pronto.</h2><p>Você não vai receber mais e-mails nossos.</p>")

    @app.post("/emails")
    def create_email(body: EmailIn, request: Request) -> dict:
        require_api_token(request)
        if body.conversation_id and body.account_id and not body.email:
            from .chatwoot import contact_of
            sender = contact_of(email.cw(body.account_id).conversation(body.conversation_id))
            body.email, body.name = sender.get("email"), body.name or str(sender.get("name") or "")
        if not body.email:
            raise HTTPException(400, "informe email ou uma conversa cujo contato tenha e-mail")
        return guarded(email.enqueue_one, body.profile, body.campaign, body.email, body.name, body.account_id,
                       body.conversation_id, body.context, body.brief)

    @app.get("/emails")
    def list_emails(request: Request, limit: int = 50) -> list[dict]:
        require_api_token(request)
        return [{k: r[k] for k in r.keys() if k != "body"} for r in email.store.recent(min(limit, 500))]

    # ---- administração remota do e-mail (Authorization: Bearer OMNICHANNEL_API_TOKEN) -------------------
    # Não existe rota para mudar EMAIL_MODE nem ver senhas: isso fica só no .env do servidor.
    @app.get("/admin/email/status")
    def admin_status(request: Request) -> dict:
        require_api_token(request)
        return guarded(email.status)

    @app.get("/admin/email/report")
    def admin_report(request: Request, por: str = "campaign", campanha: int | None = None) -> list[dict]:
        require_api_token(request)
        if por not in ("campaign", "sender", "day"):
            raise HTTPException(400, "por deve ser campaign, sender ou day")
        return email.store.report(por, campanha)

    @app.get("/admin/email/queue")
    def admin_queue(request: Request, campanha: int | None = None, limit: int = 50) -> dict:
        require_api_token(request)
        rows = email.store.recent(min(limit, 500), campanha)
        return {"summary": email.store.summary(campanha),
                "items": [{k: r[k] for k in r.keys() if k not in ("body", "context")} for r in rows]}

    @app.get("/admin/email/preview")
    def admin_preview(request: Request, campanha: int | None = None, limit: int = 5) -> list[dict]:
        require_api_token(request)
        rows = [r for r in email.store.recent(500, campanha) if r["subject"]][: min(limit, 50)]
        return [{k: r[k] for k in ("id", "status", "email", "sender", "subject", "body", "content_source",
                                   "last_error")} for r in rows]

    @app.post("/admin/email/campaigns")
    def admin_campaign(body: CampaignIn, request: Request) -> dict:
        require_api_token(request)
        if bool(body.label) == bool(body.csv_text):
            raise HTTPException(400, "envie label (etiqueta do Chatwoot) ou csv_text, um dos dois")
        if body.label:
            return guarded(email.campaign_from_label, body.profile, body.name, body.label, body.brief, body.limit)
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=True, encoding="utf-8") as fh:
            fh.write(body.csv_text)
            fh.flush()
            return guarded(email.campaign_from_csv, body.profile, body.name, fh.name, body.brief, body.limit)

    @app.post("/admin/email/pause")
    def admin_pause(body: ProfileIn, request: Request) -> dict:
        require_api_token(request)
        guarded(email.pause, body.profile, body.reason)
        return {"paused": body.profile}

    @app.post("/admin/email/resume")
    def admin_resume(body: ProfileIn, request: Request) -> dict:
        require_api_token(request)
        guarded(email.resume, body.profile)
        return {"resumed": body.profile}

    @app.post("/admin/email/run")
    def admin_run(request: Request) -> dict:
        require_api_token(request)
        return {"processed": guarded(email.tick)}

    @app.post("/admin/email/poll")
    def admin_poll(request: Request) -> dict:
        require_api_token(request)
        return guarded(email.poll_inboxes, True)

    @app.post("/admin/email/unsubscribe")
    def admin_unsubscribe(body: AddressIn, request: Request) -> dict:
        require_api_token(request)
        guarded(email.unsubscribe, body.email, "", "admin")
        return {"suppressed": body.email.lower()}

    @app.get("/admin/email/dns")
    def admin_dns(request: Request, domain: str) -> list[dict]:
        require_api_token(request)
        from .email.dns_check import check_domain
        return [{"ok": ok, "detail": line} for ok, line in check_domain(domain)]

    return app
