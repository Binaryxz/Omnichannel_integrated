"""Orquestra as ligações: pedido → fila → regras → ligação → resultado gravado no Chatwoot."""
from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Callable

from . import policy
from .chatwoot import Chatwoot, contact_of
from .config import Profile, Profiles, Settings
from .store import Store, now_iso
from .voice.base import CallOutcome, CallRequest, VoiceProvider

log = logging.getLogger("omnichannel.voice")

HISTORY_CHARS = 3000
TRANSCRIPT_CHARS = 6000
GIVE_UP_HOURS = 2


def _first_name(name: str) -> str:
    return (name or "").strip().split(" ")[0] if name else ""


def build_variables(profile: Profile, conversation: dict, messages: list[dict], reason: str,
                    call_id: int) -> dict[str, str]:
    """Variáveis dinâmicas que o prompt do agente de voz usa como {{nome}}, {{historico}}..."""
    contact = contact_of(conversation)
    name = str(contact.get("name") or "").strip()
    add = contact.get("additional_attributes") or {}
    attrs = contact.get("custom_attributes") or {}
    company = str(attrs.get("company") or add.get("company_name") or add.get("company") or "")
    lines = []
    for m in messages:
        if m.get("private") or m.get("message_type") not in (0, 1) or not (m.get("content") or "").strip():
            continue
        who = "Cliente" if m.get("message_type") == 0 else "Equipe"
        lines.append(f"{who}: {m['content'].strip()}")
    history = "\n".join(lines[-profile.history_messages:])[-HISTORY_CHARS:]
    variables = {
        "nome": name or "cliente",
        "primeiro_nome": _first_name(name) or "cliente",
        "empresa": company,
        "telefone": str(contact.get("phone_number") or ""),
        "motivo": reason or "retorno do atendimento",
        "historico": history or "(sem mensagens anteriores)",
        "perfil": profile.name,
        "chatwoot_account_id": str(profile.account_id),
        "chatwoot_conversation_id": str(conversation.get("id")),
        "chatwoot_call_id": str(call_id),
    }
    variables.update(profile.extra_variables)
    return variables


def format_outcome_note(outcome: CallOutcome, attempt: int, max_attempts: int, retry_at: str | None) -> str:
    titles = {"done": "📞 Ligação feita", "no_answer": "📵 Ligação não atendida", "failed": "⚠️ Ligação falhou"}
    lines = [f"{titles.get(outcome.status, 'Ligação')} (tentativa {attempt}/{max_attempts})"]
    if outcome.duration_secs:
        lines.append(f"Duração: {outcome.duration_secs // 60} min {outcome.duration_secs % 60:02d} s")
    if outcome.success:
        lines.append(f"Avaliação do agente: {outcome.success}")
    if outcome.failure_reason and outcome.status != "done":
        lines.append(f"Motivo: {outcome.failure_reason}")
    if outcome.summary:
        lines += ["", "Resumo:", outcome.summary]
    if outcome.data:
        lines += ["", "Dados coletados:"] + [f"- {k}: {v}" for k, v in outcome.data.items()]
    if outcome.transcript:
        text = "\n".join(f"{'Agente' if r == 'agent' else 'Cliente'}: {m}" for r, m in outcome.transcript)
        if len(text) > TRANSCRIPT_CHARS:
            text = text[:TRANSCRIPT_CHARS] + "\n[...transcrição cortada; íntegra no painel da ElevenLabs]"
        lines += ["", "Transcrição:", text]
    if retry_at:
        lines += ["", f"Nova tentativa agendada para {retry_at} (UTC)."]
    lines.append(f"\nID na ElevenLabs: {outcome.provider_call_id}")
    return "\n".join(lines)


class VoiceService:
    def __init__(self, settings: Settings, profiles: Profiles, store: Store, provider: VoiceProvider,
                 chatwoot_factory: Callable[[int], Chatwoot] | None = None,
                 clock: Callable[[], datetime] | None = None):
        self.settings = settings
        self.profiles = profiles
        self.store = store
        self.provider = provider
        self.labels = profiles.labels
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._factory = chatwoot_factory or self._default_chatwoot
        self._clients: dict[int, Chatwoot] = {}

    # ---- Chatwoot por conta ---------------------------------------------------
    def _default_chatwoot(self, account_id: int) -> Chatwoot:
        import os
        token = self.settings.chatwoot_api_token
        for p in self.profiles.items:
            if p.account_id == account_id and p.chatwoot_api_token_env and os.environ.get(p.chatwoot_api_token_env):
                token = os.environ[p.chatwoot_api_token_env]
                break
        return Chatwoot(self.settings.chatwoot_url, account_id, token)

    def cw(self, account_id: int) -> Chatwoot:
        if account_id not in self._clients:
            self._clients[account_id] = self._factory(account_id)
        return self._clients[account_id]

    # ---- pedido -----------------------------------------------------------------
    def request_call(self, account_id: int, conversation_id: int, reason: str = "", source: str = "api",
                     inbox_id: int | None = None) -> dict:
        if self.settings.mode == "off":
            return {"ignored": "CALL_MODE=off"}
        account_id, conversation_id = int(account_id), int(conversation_id)
        if inbox_id is None:
            inbox_id = self.cw(account_id).conversation(conversation_id).get("inbox_id")
        profile = self.profiles.resolve(account_id, inbox_id)
        if profile is None:
            return {"ignored": f"nenhum perfil para conta {account_id} / caixa {inbox_id}"}
        if not profile.enabled:
            return {"ignored": f"perfil {profile.name} desligado"}
        row, created = self.store.enqueue(profile=profile.name, account_id=account_id,
                                          conversation_id=conversation_id, reason=reason, source=source,
                                          when=self._clock())
        if created:
            self._attempt(row)
            row = self.store.get(row["id"])
        return {"call_id": row["id"], "status": row["status"], "profile": profile.name, "created": created,
                "next_attempt_at": row["next_attempt_at"], "error": row["last_error"]}

    def enqueue_label(self, account_id: int, label: str, reason: str, limit: int | None = None) -> list[dict]:
        """Disparo em lote: enfileira todas as conversas da conta com a etiqueta."""
        out = []
        for conv in self.cw(account_id).conversations_with_label(label):
            out.append(self.request_call(account_id, conv["id"], reason=reason, source=f"lote:{label}",
                                         inbox_id=conv.get("inbox_id")))
            if limit and len(out) >= limit:
                break
        return out

    # ---- ciclo do agendador -----------------------------------------------------------
    def tick(self) -> None:
        self.check_stale()
        self.process_due()

    def process_due(self) -> None:
        for row in self.store.due(self._clock()):
            profile = self.profiles.get(row["profile"])
            if profile and self.store.count_calling(profile.name) >= profile.max_concurrent_calls:
                continue
            try:
                self._attempt(row)
            except Exception as exc:  # uma conversa com erro não para a fila
                log.exception("falha ao processar ligação %s", row["id"])
                self.store.update(row["id"], last_error=str(exc)[:500],
                                  next_attempt_at=now_iso(self._clock() + timedelta(minutes=10)))

    def check_stale(self) -> None:
        """Ligações sem webhook há muito tempo: consulta o resultado direto na ElevenLabs."""
        now = self._clock()
        for row in self.store.calling():
            started = datetime.fromisoformat(row["started_at"]) if row["started_at"] else now
            if now - started < timedelta(minutes=self.settings.stale_call_minutes):
                continue
            try:
                outcome = self.provider.get_outcome(row["provider_call_id"])
            except Exception as exc:
                log.warning("não consegui consultar a ligação %s: %s", row["provider_call_id"], exc)
                continue
            if outcome.finished:
                self.handle_outcome(outcome)
            elif now - started > timedelta(hours=GIVE_UP_HOURS):
                self.store.update(row["id"], status="failed", last_error="sem resultado da ElevenLabs")

    # ---- uma tentativa -----------------------------------------------------------------
    def _block(self, row: sqlite3.Row, reason: str) -> None:
        cw = self.cw(row["account_id"])
        self.store.update(row["id"], status="blocked", last_error=reason)
        cw.update_labels(row["conversation_id"], add={self.labels.blocked},
                         remove={self.labels.trigger, self.labels.in_progress})
        cw.private_note(row["conversation_id"], f"🚫 Ligação não feita: {reason}.")

    def _attempt(self, row: sqlite3.Row) -> None:
        profile = self.profiles.get(row["profile"])
        if profile is None:
            self.store.update(row["id"], status="cancelled", last_error="perfil removido")
            return
        cw = self.cw(row["account_id"])
        conv_id = row["conversation_id"]
        conversation = cw.conversation(conv_id)
        contact = contact_of(conversation)
        verdict = policy.check(profile, self.labels, list(conversation.get("labels") or []), contact,
                               row["attempts"])
        if not verdict.ok:
            self._block(row, verdict.reason)
            return
        if self.settings.mode == "on" and not profile.ready:
            self._block(row, f"perfil {profile.name} incompleto (agente da ElevenLabs, número ou modelo de permissão)")
            return
        caller = profile.caller_id(conversation.get("inbox_id"))
        if self.settings.mode == "on" and not caller:
            self._block(row, f"a caixa {conversation.get('inbox_id')} não tem número WhatsApp Cloud no perfil "
                             f"{profile.name}")
            return

        now = self._clock()
        window = policy.next_window(profile, now)
        if window > now + timedelta(minutes=1):
            self.store.update(row["id"], next_attempt_at=now_iso(window))
            if row["attempts"] == 0 and row["next_attempt_at"] <= now_iso(now):
                cw.private_note(conv_id, f"🕘 Fora do horário de ligação ({profile.business_hours}, "
                                         f"{profile.timezone}). Ligação agendada para {now_iso(window)} (UTC).")
            return

        phone = policy.normalize_phone(contact.get("phone_number"))
        messages = cw.messages(conv_id)
        if profile.telephony == "whatsapp" and not any(m.get("message_type") == 0 and not m.get("private")
                                                       for m in messages):
            # Os modelos de permissão dizem "você entrou em contato": só vale para quem escreveu.
            self._block(row, "o contato nunca escreveu nesta conversa (o pedido de ligação diz que ele entrou em contato)")
            return
        variables = build_variables(profile, conversation, messages, row["reason"] or "", row["id"])

        if self.settings.mode == "dry-run":
            self.store.update(row["id"], status="dry_run", phone=phone)
            cw.update_labels(conv_id, remove={self.labels.trigger})
            via = "pelo WhatsApp" if profile.telephony == "whatsapp" else f"por {profile.telephony}"
            cw.private_note(conv_id, f"[simulação, CALL_MODE=dry-run] Ligaria agora {via} para {phone} com o perfil "
                                     f"{profile.name}. Motivo: {variables['motivo']}.")
            return

        attempt = row["attempts"] + 1
        try:
            started = self.provider.start_call(CallRequest(
                agent_id=profile.agent_id, phone_number_id=caller, telephony=profile.telephony,
                to_number=phone, variables=variables, permission_template=profile.permission_template,
                template_language=profile.template_language))
        except Exception as exc:
            self._after_failure(row, profile, attempt, f"erro ao iniciar: {exc}"[:500])
            return
        self.store.update(row["id"], status="calling", attempts=attempt, phone=phone,
                          provider_call_id=started.provider_call_id, started_at=now_iso(now), last_error=None)
        cw.update_labels(conv_id, add={self.labels.in_progress},
                         remove={self.labels.trigger, self.labels.no_answer, self.labels.failed})
        how = ("pelo WhatsApp; se o contato ainda não deu permissão, ele recebe o pedido de permissão "
               "e a ligação sai quando aceitar") if profile.telephony == "whatsapp" else f"por {profile.telephony}"
        cw.private_note(conv_id, f"📞 Ligando para {phone} {how} (tentativa {attempt}/{profile.max_attempts}, "
                                 f"perfil {profile.name}).")

    def _after_failure(self, row: sqlite3.Row, profile: Profile, attempt: int, error: str) -> None:
        cw = self.cw(row["account_id"])
        if attempt < profile.max_attempts:
            when = policy.next_window(profile, self._clock() + timedelta(minutes=profile.retry_after_minutes))
            self.store.update(row["id"], status="queued", attempts=attempt, last_error=error,
                              next_attempt_at=now_iso(when))
            cw.private_note(row["conversation_id"], f"⚠️ Ligação não iniciada ({error}). "
                                                    f"Nova tentativa em {now_iso(when)} (UTC).")
        else:
            self.store.update(row["id"], status="failed", attempts=attempt, last_error=error)
            cw.update_labels(row["conversation_id"], add={self.labels.failed},
                             remove={self.labels.trigger, self.labels.in_progress})
            cw.private_note(row["conversation_id"], f"⚠️ Ligação falhou na última tentativa: {error}")

    # ---- resultado ------------------------------------------------------------------------
    def handle_outcome(self, outcome: CallOutcome) -> dict:
        row = self.store.by_provider_id(outcome.provider_call_id) if outcome.provider_call_id else None
        if row is None and outcome.variables.get("chatwoot_call_id", "").isdigit():
            row = self.store.get(int(outcome.variables["chatwoot_call_id"]))
        if row is None:
            return {"ignored": "ligação desconhecida"}
        if row["status"] != "calling" or (row["provider_call_id"] and outcome.provider_call_id
                                          and row["provider_call_id"] != outcome.provider_call_id):
            return {"ignored": f"ligação {row['id']} já processada ({row['status']})"}
        if not outcome.finished:
            return {"ignored": "ligação ainda em andamento"}
        profile = self.profiles.get(row["profile"])
        cw = self.cw(row["account_id"])
        conv_id = row["conversation_id"]
        attempt = row["attempts"]
        retry_at = None
        if outcome.status == "done":
            self.store.update(row["id"], status="done", last_error=None)
            add = self.labels.done
        elif profile and attempt < profile.max_attempts:
            when = policy.next_window(profile, self._clock() + timedelta(minutes=profile.retry_after_minutes))
            retry_at = now_iso(when)
            self.store.update(row["id"], status="queued", next_attempt_at=retry_at,
                              last_error=outcome.failure_reason)
            add = self.labels.no_answer if outcome.status == "no_answer" else self.labels.failed
        else:
            self.store.update(row["id"], status=outcome.status, last_error=outcome.failure_reason)
            add = self.labels.no_answer if outcome.status == "no_answer" else self.labels.failed
        labels_to_add = {add}
        if outcome.data.get("nao_ligar", "").lower() in policy.TRUTHY:
            labels_to_add.add(self.labels.do_not_call)
            if retry_at:
                self.store.update(row["id"], status="cancelled", last_error="pediu para não ligar")
                retry_at = None
        cw.update_labels(conv_id, add=labels_to_add, remove={self.labels.in_progress, self.labels.trigger})
        cw.private_note(conv_id, format_outcome_note(outcome, attempt, profile.max_attempts if profile else attempt,
                                                     retry_at))
        try:
            cw.set_conversation_attributes(conv_id, {
                "ultima_ligacao_status": outcome.status,
                "ultima_ligacao_em": now_iso(self._clock()),
                "ligacao_tentativas": attempt,
            })
        except Exception as exc:  # atributos são opcionais no Chatwoot; não perder o resultado por isso
            log.warning("não gravei os atributos da conversa %s: %s", conv_id, exc)
        return {"call_id": row["id"], "status": outcome.status, "retry_at": retry_at}
