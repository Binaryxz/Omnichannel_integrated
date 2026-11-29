"""Disparo de e-mails: campanha → fila → regras → texto (IA) → envio pelo remetente da vez → eventos.

Credibilidade é tratada como regra, não como sugestão:
- supressão global (bounce, reclamação, descadastro) e etiqueta/atributo de não contato;
- consentimento obrigatório nos públicos `consent` e `newsletter`;
- validação do endereço (sintaxe, descartável, caixa de função, MX) antes de gastar reputação;
- limite por contato (máx. N e-mails em 30 dias, inclusive entre campanhas);
- aquecimento por remetente, teto por hora, intervalo mínimo com variação, só no horário do perfil;
- pausa automática do perfil se bounce ou reclamação passar do limite;
- rodízio entre remetentes e transportes independentes (se um falha, o próximo assume).
"""
from __future__ import annotations

import csv
import json
import logging
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .. import policy
from ..chatwoot import Chatwoot, contact_of
from ..store import now_iso
from .compose import ComposeBlocked, Composed, Writer, compose
from .config import EmailLabels, EmailProfile, EmailProfiles, EmailSettings, Sender
from .message import build_email, read_unsubscribe_token
from .store import EmailStore, day_start, hours_ago
from .transports import Transport, TransportError
from .validate import MxResolver, check_address, normalize_email
from .verify import Verifier

log = logging.getLogger("omnichannel.email")

TRUTHY = policy.TRUTHY
MAX_ATTEMPTS = 3
HISTORY_CHARS = 3000
RATE_WINDOW_DAYS = 7

HARD_EVENTS = {"hard_bounce", "bounce", "bounced", "invalid_email", "invalid", "rejected", "permanent_failure",
               "blocked"}  # blocked: o Brevo já bloqueia o endereço (lista de bloqueio da conta)
COMPLAINT_EVENTS = {"spam", "complaint", "complained", "abuse"}
UNSUB_EVENTS = {"unsubscribed", "unsubscribe"}
SOFT_EVENTS = {"soft_bounce", "deferred", "transient_failure", "delayed"}
POLICY_EVENTS = {"policy_block"}      # Gmail/Outlook recusaram por reputação do domínio/IP
POLICY_PAUSE_MIN = 5                  # pausa o perfil com 5+ recusas por reputação em 24 h...
POLICY_PAUSE_RATE = 0.02              # ...e acima de 2% dos envios do dia
SOFT_LIMIT = 3
INBOX_POLL_MINUTES = 5
DRY_RUN_PER_TICK = 10   # simulação também chama a IA: poucos por ciclo, para revisar sem gastar à toa


def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in TRUTHY


class EmailService:
    def __init__(self, settings: EmailSettings, profiles: EmailProfiles, store: EmailStore,
                 transports: dict[str, Transport], writer: Writer | None,
                 chatwoot_factory: Callable[[int], Chatwoot], mx: MxResolver | None = None,
                 clock: Callable[[], datetime] | None = None, rand: Callable[[], float] | None = None,
                 verifier: Verifier | None = None, inboxes: list | None = None,
                 fetch_inbox: Callable | None = None):
        self.settings = settings
        self.profiles = profiles
        self.labels: EmailLabels = profiles.labels
        self.store = store
        self.transports = transports
        self.writer = writer
        self.cw = chatwoot_factory
        self.mx = mx or MxResolver()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._rand = rand or random.random
        self.verifier = verifier
        self.inboxes = inboxes or []          # InboxServer de cada caixa de prospecção com IMAP
        self._fetch = fetch_inbox             # injetável nos testes (padrão: inbox.fetch_new)

    # ---- campanhas -----------------------------------------------------------------------------
    def _profile(self, name: str) -> EmailProfile:
        p = self.profiles.get(name)
        if p is None:
            raise ValueError(f"perfil {name!r} não tem seção email no profiles.yaml")
        return p

    def campaign_from_label(self, profile_name: str, campaign: str, label: str, brief: str = "",
                            limit: int | None = None) -> dict:
        """Todas as conversas da conta do perfil com a etiqueta: o contato de cada uma entra na fila."""
        p = self._profile(profile_name)
        camp = self.store.campaign(p.name, campaign, f"chatwoot:{label}", brief)
        added = skipped = 0
        for conv in self.cw(p.account_id).conversations_with_label(label):
            contact = contact_of(conv)
            email = normalize_email(contact.get("email"))
            if not email:
                skipped += 1
                continue
            if self.store.enqueue(campaign_id=camp["id"], profile=p.name, email=email,
                                  name=str(contact.get("name") or ""), account_id=p.account_id,
                                  conversation_id=int(conv["id"]), when=self._clock()):
                added += 1
            if limit and added >= limit:
                break
        return {"campaign_id": camp["id"], "added": added, "skipped_without_email": skipped}

    def enqueue_one(self, profile_name: str, campaign: str, email: str, name: str = "",
                    account_id: int | None = None, conversation_id: int | None = None,
                    context: dict[str, str] | None = None, brief: str = "") -> dict:
        p = self._profile(profile_name)
        addr = normalize_email(email)
        if not addr:
            return {"error": "e-mail inválido"}
        camp = self.store.campaign(p.name, campaign, "api", brief)
        added = self.store.enqueue(campaign_id=camp["id"], profile=p.name, email=addr, name=name,
                                   account_id=account_id, conversation_id=conversation_id, context=context,
                                   when=self._clock())
        return {"campaign_id": camp["id"], "email": addr, "queued": added}

    def campaign_from_csv(self, profile_name: str, campaign: str, path: str, brief: str = "",
                          limit: int | None = None) -> dict:
        """Lista em CSV (colunas: email, nome, empresa, e o que mais houver: cargo, site, segmento...).

        Nos públicos `consent`/`newsletter`, a coluna `consentimento` precisa ser verdadeira.
        """
        p = self._profile(profile_name)
        camp = self.store.campaign(p.name, campaign, f"csv:{Path(path).name}", brief)
        added = invalid = 0
        with open(path, newline="", encoding="utf-8-sig") as fh:
            for raw in csv.DictReader(fh):
                row = {str(k).strip().lower(): (v or "").strip() for k, v in raw.items() if k}
                email = normalize_email(row.pop("email", "") or row.pop("e-mail", ""))
                if not email:
                    invalid += 1
                    continue
                name = row.pop("nome", "") or row.pop("name", "")
                if self.store.enqueue(campaign_id=camp["id"], profile=p.name, email=email, name=name,
                                      context=row, when=self._clock()):
                    added += 1
                if limit and added >= limit:
                    break
        return {"campaign_id": camp["id"], "added": added, "invalid": invalid}

    # ---- agendador ---------------------------------------------------------------------------------
    def paused(self, profile: str) -> str | None:
        return self.store.get_state(f"paused:{profile}")

    def pause(self, profile: str, reason: str = "pausa manual") -> None:
        self._profile(profile)
        self.store.set_state(f"paused:{profile}", f"{now_iso(self._clock())} {reason}")

    def status(self) -> dict[str, Any]:
        """Situação para a administração remota (sem senhas): modo, perfis, remetentes, aquecimento, fila."""
        s = self.settings
        out: dict[str, Any] = {
            "mode": s.mode, "ai": bool(self.writer), "verifier": bool(self.verifier),
            "unsubscribe_ready": bool(s.public_url and s.unsubscribe_secret), "inboxes_read": len(self.inboxes),
            "queue": self.store.summary(), "profiles": []}
        for p in self.profiles.items:
            senders = []
            for snd in p.senders:
                st = self.sender_status(p, snd)
                st.update(problem=self.usable_transport(p, snd), resting=self.resting(snd.address))
                senders.append(st)
            domains = sorted({snd.domain for snd in p.senders})
            today = day_start(self._clock(), ZoneInfo(p.timezone))
            out["profiles"].append({
                "name": p.name, "enabled": p.enabled, "audience": p.audience, "paused": self.paused(p.name),
                "physical_address": bool(p.physical_address), "senders": senders,
                "domains": [{"domain": d, "sent_today": self.store.sent_since_domain(d, today),
                             "cap_today": self.domain_cap(p, d) if (p.domain_daily_max or p.domain_warmup) else None}
                            for d in domains]})
        return out

    def resume(self, profile: str) -> None:
        self.store.set_state(f"paused:{profile}", None)

    def check_health(self, p: EmailProfile) -> str | None:
        """Pausa o perfil se a reputação estiver em risco. Devolve o motivo, se pausou."""
        if self.paused(p.name):
            return self.paused(p.name)
        sent, bounced, complained = self.store.rates(p.name, self._clock() - timedelta(days=RATE_WINDOW_DAYS))
        if sent < p.min_sample:
            return None
        reason = None
        if bounced / sent > p.max_bounce_rate:
            reason = f"bounce {bounced}/{sent} ({bounced / sent:.1%}) acima de {p.max_bounce_rate:.1%}"
        elif complained / sent > p.max_complaint_rate:
            reason = f"reclamação {complained}/{sent} ({complained / sent:.2%}) acima de {p.max_complaint_rate:.2%}"
        if reason:
            self.store.set_state(f"paused:{p.name}", f"{now_iso(self._clock())} {reason}")
            log.error("perfil %s PAUSADO: %s", p.name, reason)
        return reason

    def poll_inboxes(self, force: bool = False) -> dict[str, int]:
        """Lê as caixas (a cada 5 min): bounces suprimem, respostas param os envios para o contato."""
        from .inbox import fetch_new, parse_bounce, parse_reply
        now = self._clock()
        last = self.store.get_state("inbox:last_poll")
        if not force and last and now - datetime.fromisoformat(last) < timedelta(minutes=INBOX_POLL_MINUTES):
            return {}
        self.store.set_state("inbox:last_poll", now_iso(now))
        out = {"bounces": 0, "replies": 0}
        for box in self.inboxes:
            try:
                messages, marker = (self._fetch or fetch_new)(box, self.store.get_state(f"imap:{box.address}"))
            except Exception as exc:
                log.warning("não consegui ler a caixa %s: %s", box.address, exc)
                continue
            for msg in messages:
                bounce = parse_bounce(msg)
                if bounce:
                    self.handle_event("hard_bounce", bounce.recipient, bounce.message_id, bounce.detail)
                    out["bounces"] += 1
                    continue
                reply = parse_reply(msg)
                if reply and self.handle_reply(reply):
                    out["replies"] += 1
            self.store.set_state(f"imap:{box.address}", marker)
        return out

    def handle_reply(self, reply) -> bool:
        row = next((r for r in (self.store.by_message(i) for i in reply.message_ids) if r is not None), None)
        if row is None:
            return False
        email = row["email"]
        self.store.event(row["id"], email, "replied", reply.text[:1000])
        if reply.opt_out:
            self.unsubscribe(email, row["profile"], source="resposta")
            return True
        self.store._exec("UPDATE emails SET status='blocked', last_error='contato respondeu' "
                         "WHERE email=? AND status='queued'", (email,))
        if row["conversation_id"]:
            try:
                cw = self.cw(row["account_id"])
                cw.update_labels(row["conversation_id"], add={self.labels.replied})
                cw.private_note(row["conversation_id"], f"💬 {email} respondeu o e-mail \"{row['subject']}\":\n\n"
                                                        f"{reply.text}\n\nResponder pela caixa {row['sender']}.")
            except Exception as exc:
                log.warning("não registrei a resposta no Chatwoot: %s", exc)
        return True

    def replied(self, email: str) -> bool:
        return self.store.conn.execute("SELECT 1 FROM email_events WHERE email=? AND event='replied' LIMIT 1",
                                       (email.lower(),)).fetchone() is not None

    def tick(self) -> dict[str, int]:
        if self.settings.mode == "off":
            return {}
        if self.inboxes:
            self.poll_inboxes()
        now = self._clock()
        done: dict[str, int] = {}
        full: set[str] = set()
        checked = {p.name: self.check_health(p) for p in self.profiles.items if p.enabled}
        for row in self.store.due(now):
            p = self.profiles.get(row["profile"])
            if p is None:
                self.store.update(row["id"], status="blocked", last_error="perfil removido")
                continue
            if not p.enabled or p.name in full:
                continue
            if self.settings.mode == "dry-run" and done.get(p.name, 0) >= DRY_RUN_PER_TICK:
                continue
            if checked.get(p.name):
                continue
            window = policy.next_window(p, now)
            if window > now + timedelta(minutes=1):
                self.store.update(row["id"], next_attempt_at=now_iso(window))
                continue
            sender = self.pick_sender(p, avoid=row["sender"] if row["last_error"] else None)
            if sender is None:
                full.add(p.name)   # todos os remetentes no limite agora: fica para o próximo ciclo
                continue
            try:
                self.process(row, p, sender)
            except Exception as exc:  # um contato com erro não para a fila
                log.exception("falha no e-mail %s", row["id"])
                self.store.update(row["id"], last_error=str(exc)[:500],
                                  next_attempt_at=now_iso(now + timedelta(minutes=30)))
            done[p.name] = done.get(p.name, 0) + 1
        return done

    # ---- remetentes -----------------------------------------------------------------------------------
    def sender_status(self, p: EmailProfile, s: Sender) -> dict[str, Any]:
        now = self._clock()
        first = self.store.first_send_at(s.address)
        days = (now - first).days if first else 0
        cap = p.warmup.cap(days)
        today = self.store.sent_since(s.address, day_start(now, ZoneInfo(p.timezone)))
        hour = self.store.sent_since(s.address, hours_ago(now, 1))
        last = self.store.last_send_at(s.address)
        return {"sender": s.address, "transport": s.transport, "days_active": days, "cap_today": cap,
                "sent_today": today, "sent_last_hour": hour, "last_send": now_iso(last) if last else None}

    def usable_transport(self, p: EmailProfile, s: Sender) -> str | None:
        """Motivo para não usar o remetente, ou None."""
        if s.transport not in self.transports:
            return f"transporte {s.transport!r} não configurado (EMAIL_SMTP_{s.transport.upper()})"
        if p.audience == "cold" and s.transport == "brevo":
            return "o Brevo proíbe lista fria nos termos de uso (risco de suspender a conta): público 'cold' só por SMTP próprio"
        return None

    def pick_sender(self, p: EmailProfile, avoid: str | None = None) -> Sender | None:
        now = self._clock()
        best: tuple[int, Sender] | None = None
        candidates = [s for s in p.senders if s.address != avoid] or list(p.senders)
        tz = ZoneInfo(p.timezone)
        domain_full: dict[str, bool] = {}
        for s in candidates:
            if self.resting(s.address):
                continue
            if p.domain_daily_max or p.domain_warmup:
                if s.domain not in domain_full:
                    domain_full[s.domain] = (self.store.sent_since_domain(s.domain, day_start(now, tz))
                                             >= self.domain_cap(p, s.domain))
                if domain_full[s.domain]:
                    continue
            why = self.usable_transport(p, s)
            # na simulação nada sai: dá para revisar os textos antes de o SMTP existir
            if why and not (self.settings.mode == "dry-run" and s.transport not in self.transports
                            and not (p.audience == "cold" and s.transport == "brevo")):
                continue
            st = self.sender_status(p, s)
            if st["sent_today"] >= st["cap_today"] or st["sent_last_hour"] >= p.hourly_max_per_sender:
                continue
            last = self.store.last_send_at(s.address)
            gap = p.min_gap_seconds * (1 + 0.5 * self._rand())  # variação: envio não sai em ritmo de robô
            if gap and last and (now - last).total_seconds() < gap:
                continue
            if best is None or st["sent_today"] < best[0]:
                best = (st["sent_today"], s)
        return best[1] if best else None

    def domain_cap(self, p: EmailProfile, domain: str) -> int:
        """Teto de hoje para o domínio: aquecimento (se houver) limitado pelo teto fixo (se houver)."""
        caps = []
        if p.domain_warmup:
            first = self.store.first_send_domain(domain)
            caps.append(p.domain_warmup.cap((self._clock() - first).days if first else 0))
        if p.domain_daily_max:
            caps.append(p.domain_daily_max)
        return min(caps) if caps else 10 ** 9

    def resting(self, address: str) -> str | None:
        """Até quando a caixa descansa (bateu limite, foi restringida ou a senha falhou), ou None."""
        until = self.store.get_state(f"rest:{address}")
        if until and datetime.fromisoformat(until.split(" ", 1)[0]) > self._clock():
            return until
        return None

    def rest_sender(self, address: str, hours: float, reason: str) -> None:
        until = self._clock() + timedelta(hours=hours)
        self.store.set_state(f"rest:{address}", f"{now_iso(until)} {reason[:200]}")
        log.warning("caixa %s descansando até %s: %s", address, now_iso(until), reason)

    def _verify(self, row: sqlite3.Row, p: EmailProfile) -> str | None:
        """Motivo para não enviar segundo a verificação paga; "retry:..." para tentar mais tarde; None = ok."""
        if not (self.verifier and p.verify):
            return None
        email = row["email"]
        result = self.store.verification(email, self._clock() - timedelta(days=30))
        if result is None:
            result = self.verifier.verify(email)
            if result != "unknown":   # "unknown" não fica em cache: tenta de novo depois
                self.store.save_verification(email, result)
        if result == "ok" or (result == "catch_all" and p.allow_catch_all):
            return None
        if result == "catch_all":
            return "domínio aceita qualquer endereço (catch-all): não dá para confirmar que a caixa existe"
        if result == "unknown":
            return "retry:verificação inconclusiva"
        self.store.suppress(email, f"verificação: {result}", "verificador")
        return f"verificação do endereço: {'não existe' if result == 'invalid' else 'descartável'}"

    # ---- um e-mail ---------------------------------------------------------------------------------------
    def _block(self, row: sqlite3.Row, reason: str, note: bool = True) -> None:
        self.store.update(row["id"], status="blocked", last_error=reason)
        if note and row["conversation_id"]:
            try:
                cw = self.cw(row["account_id"])
                cw.update_labels(row["conversation_id"], add={self.labels.blocked}, remove={self.labels.trigger})
                cw.private_note(row["conversation_id"], f"🚫 E-mail não enviado para {row['email']}: {reason}.")
            except Exception as exc:
                log.warning("não registrei o bloqueio no Chatwoot: %s", exc)

    def _retry(self, row: sqlite3.Row, error: str, minutes: int, sender: str | None = None) -> None:
        attempts = row["attempts"] + 1
        if attempts >= MAX_ATTEMPTS:
            self.store.update(row["id"], status="failed", attempts=attempts, last_error=error, sender=sender)
            return
        self.store.update(row["id"], attempts=attempts, last_error=error, sender=sender,
                          next_attempt_at=now_iso(self._clock() + timedelta(minutes=minutes)))

    def _contact_and_history(self, row: sqlite3.Row, p: EmailProfile) -> tuple[dict[str, str], str, str | None]:
        """(dados do contato, histórico, motivo de bloqueio)."""
        ctx = json.loads(row["context"] or "{}")
        name = row["name"] or ctx.get("nome") or ""
        contact = {"nome": name, "primeiro_nome": name.split(" ")[0] if name else "", "email": row["email"],
                   "empresa": ctx.get("empresa") or ctx.get("company") or ""}
        contact.update({k: str(v) for k, v in ctx.items() if k not in contact and v})
        if not row["conversation_id"]:
            if (p.consent_required or p.audience == "contacts") and \
                    not _truthy(ctx.get("consentimento") or ctx.get("consent")):
                return contact, "", "sem consentimento registrado na lista (coluna consentimento)"
            if _truthy(ctx.get("nao_enviar_email")):
                return contact, "", "marcado na lista para não receber e-mail"
            return contact, "", None
        cw = self.cw(row["account_id"])
        conv = cw.conversation(row["conversation_id"])
        labels = list(conv.get("labels") or [])
        person = contact_of(conv)
        attrs = person.get("custom_attributes") or {}
        add = person.get("additional_attributes") or {}
        contact["empresa"] = contact["empresa"] or str(attrs.get("company") or add.get("company_name") or "")
        if self.labels.opt_out in labels or any(_truthy(attrs.get(k)) for k in ("nao_enviar_email", "email_opt_out")):
            return contact, "", "contato pediu para não receber e-mail"
        if p.consent_required:
            ok = (p.consent_label and p.consent_label in labels) or \
                 (p.consent_attribute and _truthy(attrs.get(p.consent_attribute)))
            if not ok:
                need = " ou ".join(x for x in (p.consent_label and f"etiqueta '{p.consent_label}'",
                                               p.consent_attribute and f"atributo '{p.consent_attribute}'") if x)
                return contact, "", f"sem consentimento para e-mail ({need or 'configure email.consent no perfil'})"
        lines = []
        wrote = False
        for m in cw.messages(row["conversation_id"]):
            if m.get("private") or m.get("message_type") not in (0, 1) or not (m.get("content") or "").strip():
                continue
            wrote = wrote or m.get("message_type") == 0
            lines.append(f"{'Cliente' if m.get('message_type') == 0 else 'Equipe'}: {m['content'].strip()}")
        if p.audience == "contacts" and not wrote:
            return contact, "", "o contato nunca escreveu nesta conversa (público 'contacts' é só quem falou conosco)"
        return contact, "\n".join(lines)[-HISTORY_CHARS:], None

    def process(self, row: sqlite3.Row, p: EmailProfile, sender: Sender) -> None:
        email = row["email"]
        sup = self.store.suppressed(email)
        if sup:
            return self._block(row, f"endereço na lista de supressão ({sup['reason']})", note=False)
        if self.replied(email):
            return self._block(row, "o contato já respondeu um e-mail nosso: seguir a conversa por uma pessoa")
        if self.store.sent_to_contact_since(email, self._clock() - timedelta(days=30)) >= p.max_emails_per_contact_30d:
            return self._block(row, f"limite de {p.max_emails_per_contact_30d} e-mails em 30 dias para o contato")
        addr = check_address(email, mx=self.mx, skip_free_mail=p.skip_free_mail,
                             skip_role_accounts=p.skip_role_accounts, allowed_tlds=p.allowed_tlds)
        if not addr.ok:
            if addr.temporary:
                return self._retry(row, addr.reason, 60)
            return self._block(row, addr.reason, note=False)
        contact, history, blocked = self._contact_and_history(row, p)
        if blocked:
            return self._block(row, blocked)
        problem = self._verify(row, p)
        if problem and problem.startswith("retry:"):
            return self._retry(row, problem[6:], 6 * 60)
        if problem:
            return self._block(row, problem, note=False)
        if self.settings.mode == "on" and not (self.settings.public_url and self.settings.unsubscribe_secret):
            return self._block(row, "faltam EMAIL_PUBLIC_URL e EMAIL_UNSUBSCRIBE_SECRET (descadastro obrigatório)",
                               note=False)
        camp = self.store.get_campaign(row["campaign_id"])
        if row["subject"] and row["body"]:
            # tentativa anterior parou na caixa que envia: reaproveita o texto (não paga a IA de novo)
            text = Composed(row["subject"], row["body"], row["content_source"] or "ia")
        else:
            try:
                text = compose(p, self.writer, contact, history, camp["brief"] or "")
            except ComposeBlocked as exc:
                return self._block(row, str(exc))
        msg = build_email(profile=p, sender=sender, to_email=email, to_name=row["name"] or "", subject=text.subject,
                          body=text.body, public_url=self.settings.public_url or "https://example.invalid",
                          secret=self.settings.unsubscribe_secret or "dry-run", campaign=camp["name"],
                          email_id=row["id"])
        fields = dict(subject=text.subject, body=text.body, content_source=text.source, sender=sender.address,
                      transport=sender.transport, message_id=msg.message_id)
        if self.settings.mode == "dry-run":
            self.store.update(row["id"], status="dry_run", last_error=text.note or None, **fields)
            return
        try:
            sent = self.transports[sender.transport].send(msg)
        except TransportError as exc:
            if exc.kind == "sender":
                # problema da caixa que envia: ela descansa, o destinatário volta para a fila sem perder tentativa
                hours = 24 if "senha" in str(exc) or "auth" in str(exc).lower() else p.sender_cooldown_hours
                self.rest_sender(sender.address, hours, str(exc))
                self.store.update(row["id"], sender=sender.address, last_error=f"caixa {sender.address}: {exc}"[:500],
                                  subject=text.subject, body=text.body, content_source=text.source,
                                  next_attempt_at=now_iso(self._clock() + timedelta(minutes=1)))
                return
            if exc.permanent:
                self.store.suppress(email, "bounce na entrega", sender.transport)
                self.store.update(row["id"], status="bounced", last_error=str(exc)[:500],
                                  sent_at=now_iso(self._clock()), **fields)
                return
            return self._retry(row, str(exc)[:500], 15, sender=sender.address)
        self.store.update(row["id"], status="sent", provider_id=sent.provider_id, sent_at=now_iso(self._clock()),
                          attempts=row["attempts"] + 1, last_error=None, **fields)
        if row["conversation_id"]:
            try:
                cw = self.cw(row["account_id"])
                cw.update_labels(row["conversation_id"], add={self.labels.sent}, remove={self.labels.trigger})
                origem = "escrito pela IA" if text.source == "ia" else "modelo de reserva"
                cw.private_note(row["conversation_id"],
                                f"📧 E-mail enviado para {email} por {sender.address} (campanha {camp['name']}, "
                                f"{origem}).\nAssunto: {text.subject}\n\n{text.body}")
            except Exception as exc:
                log.warning("e-mail %s enviado, mas não registrei no Chatwoot: %s", row["id"], exc)

    # ---- eventos do provedor e descadastro ------------------------------------------------------------------
    def handle_event(self, event: str, email: str, message_ref: str = "", detail: str = "") -> dict:
        event = event.strip().lower()
        row = self.store.by_message(message_ref) if message_ref else None
        email = normalize_email(email) or (row["email"] if row else "")
        if not email:
            return {"ignored": "evento sem e-mail"}
        self.store.event(row["id"] if row else None, email, event, detail)
        if event in HARD_EVENTS:
            self.store.suppress(email, "bounce", event)
            self._mark(row, "bounced", self.labels.bounced, f"⚠️ E-mail para {email} voltou (bounce): {detail}")
        elif event in COMPLAINT_EVENTS:
            self.store.suppress(email, "marcou como spam", event)
            self._mark(row, "complained", self.labels.opt_out, f"⚠️ {email} marcou nosso e-mail como spam. "
                                                               "Não enviar mais e-mails.")
        elif event in UNSUB_EVENTS:
            self.unsubscribe(email, row["profile"] if row else "", source=event)
        elif event in POLICY_EVENTS:
            p = self.profiles.get(row["profile"]) if row else None
            if p:
                since = self._clock() - timedelta(hours=24)
                blocks = self.store.conn.execute("SELECT COUNT(*) FROM email_events WHERE event='policy_block' "
                                                 "AND created_at>=?", (now_iso(since),)).fetchone()[0]
                sent, _b, _c = self.store.rates(p.name, since)
                if blocks >= POLICY_PAUSE_MIN and blocks > POLICY_PAUSE_RATE * max(sent, 1):
                    reason = (f"{blocks} recusas por reputação em 24 h ({detail[:120]}): o domínio está esfriando; "
                              "reduza o volume e revise lista/texto antes de retomar")
                    self.store.set_state(f"paused:{p.name}", f"{now_iso(self._clock())} {reason}")
                    log.error("perfil %s PAUSADO: %s", p.name, reason)
            if row and row["attempts"] < MAX_ATTEMPTS:
                # o endereço não tem culpa: tenta de novo em 2 dias (o texto já escrito é reaproveitado)
                self.store.update(row["id"], status="queued", last_error=f"recusado por reputação: {detail}"[:500],
                                  next_attempt_at=now_iso(self._clock() + timedelta(days=2)))
        elif event in SOFT_EVENTS:
            soft = self.store.conn.execute("SELECT COUNT(*) FROM email_events WHERE email=? AND event IN "
                                           f"({','.join('?' * len(SOFT_EVENTS))})", (email, *SOFT_EVENTS)).fetchone()[0]
            if soft >= SOFT_LIMIT:
                self.store.suppress(email, f"{soft} bounces temporários", event)
        p = self.profiles.get(row["profile"]) if row else None
        if p and (event in HARD_EVENTS or event in COMPLAINT_EVENTS):
            self.check_health(p)
        return {"event": event, "email_id": row["id"] if row else None}

    def _mark(self, row: sqlite3.Row | None, status: str, label: str, note: str) -> None:
        if row is None:
            return
        self.store.update(row["id"], status=status)
        if row["conversation_id"]:
            try:
                cw = self.cw(row["account_id"])
                cw.update_labels(row["conversation_id"], add={label})
                cw.private_note(row["conversation_id"], note)
            except Exception as exc:
                log.warning("não registrei o evento no Chatwoot: %s", exc)

    def unsubscribe(self, email: str, profile: str = "", source: str = "link") -> None:
        email = email.lower()
        self.store.suppress(email, "descadastro", source)
        self.store.event(None, email, "unsubscribed", source)
        row = self.store.last_sent_to(email)
        self._mark(row, "unsubscribed", self.labels.opt_out, f"🔕 {email} pediu para não receber mais e-mails.")
        # e-mails ainda na fila para este endereço não saem
        self.store._exec("UPDATE emails SET status='blocked', last_error='descadastro' "
                         "WHERE email=? AND status='queued'", (email,))

    def unsubscribe_token(self, token: str) -> str | None:
        found = read_unsubscribe_token(self.settings.unsubscribe_secret, token) if self.settings.unsubscribe_secret else None
        if not found:
            return None
        self.unsubscribe(found[0], found[1], "link")
        return found[0]
