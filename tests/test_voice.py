from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from omnichannel import policy
from omnichannel.config import Consent, load_profiles
from omnichannel.server import create_app, trigger_from_chatwoot
from omnichannel.voice.elevenlabs import parse_conversation, parse_webhook, verify_signature

from conftest import make_profile


def finished(conv_id: str, call_id: int, *, answered=True, summary="Quer reunião à tarde", data=None):
    transcript = [{"role": "agent", "message": "Oi Maria?"}]
    if answered:
        transcript.append({"role": "user", "message": "Oi, pode falar"})
    return parse_conversation({
        "conversation_id": conv_id, "status": "done", "transcript": transcript,
        "metadata": {"call_duration_secs": 95 if answered else 0},
        "analysis": {"call_successful": "success" if answered else "unknown", "transcript_summary": summary,
                     "data_collection_results": {k: {"value": v} for k, v in (data or {}).items()}},
        "conversation_initiation_client_data": {"dynamic_variables": {"chatwoot_call_id": str(call_id)}},
    })


def test_call_starts_with_context_and_labels(env):
    service, cw, provider, _ = env()
    cw.add(10, labels=["ligar", "lead"])
    out = service.request_call(2, 10, "pediu ligação", "chatwoot")
    assert out["status"] == "calling"
    req = provider.calls[0]
    assert req.to_number == "+5511999990000" and req.agent_id == "agent_x" and req.telephony == "twilio"
    assert req.variables["primeiro_nome"] == "Maria"
    assert req.variables["atendente"] == "Aline"
    assert "Cliente: Quero um app de banco digital" in req.variables["historico"]
    assert "nota interna" not in req.variables["historico"]
    assert cw.label_store[10] == ["lead", "ligacao-em-andamento"]
    assert "Ligando para +5511999990000" in cw.notes[-1][1]


def test_duplicate_request_does_not_call_twice(env):
    service, cw, provider, _ = env()
    cw.add(10, labels=["ligar"])
    service.request_call(2, 10)
    again = service.request_call(2, 10)
    assert again["created"] is False and len(provider.calls) == 1


def test_outside_business_hours_waits_for_window(env):
    service, cw, provider, clock = env()
    clock.now = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)  # sábado
    cw.add(10, labels=["ligar"])
    out = service.request_call(2, 10)
    assert out["status"] == "queued" and not provider.calls
    assert out["next_attempt_at"] == "2026-11-30T13:00:00+00:00"  # segunda 10h em SP
    clock.now = datetime(2026, 11, 30, 13, 1, tzinfo=timezone.utc)
    service.tick()
    assert len(provider.calls) == 1


def test_blocks_do_not_call_missing_phone_and_foreign_number(env):
    service, cw, provider, _ = env()
    cw.add(1, labels=["ligar", "nao-ligar"])
    cw.add(2, phone=None, labels=["ligar"])
    cw.add(3, phone="+447700900000", labels=["ligar"])
    for conv in (1, 2, 3):
        assert service.request_call(2, conv)["status"] == "blocked"
        assert "ligacao-bloqueada" in cw.label_store[conv] and "ligar" not in cw.label_store[conv]
    assert not provider.calls


def test_consent_required(env):
    profile = make_profile(consent=Consent(label="call-ok", contact_attribute="call_consent"))
    service, cw, provider, _ = env(profiles=[profile])
    cw.add(1, labels=["ligar"])
    cw.add(2, labels=["ligar", "call-ok"])
    cw.add(3, labels=["ligar"], contact_attrs={"call_consent": "yes"})
    assert service.request_call(2, 1)["status"] == "blocked"
    assert service.request_call(2, 2)["status"] == "calling"
    assert service.request_call(2, 3)["status"] == "calling"


def test_dry_run_never_calls(env):
    service, cw, provider, _ = env(mode="dry-run")
    cw.add(10, labels=["ligar"])
    assert service.request_call(2, 10)["status"] == "dry_run"
    assert not provider.calls and "simulação" in cw.notes[-1][1]


def test_unknown_inbox_and_disabled_profile_are_ignored(env):
    service, cw, provider, _ = env(profiles=[make_profile(), make_profile(name="europa", account_id=8,
                                                                           inbox_ids=(), enabled=False)])
    cw.add(10, inbox_id=999)
    assert "nenhum perfil" in service.request_call(2, 10)["ignored"]
    assert "desligado" in service.request_call(8, 10, inbox_id=1)["ignored"]


def test_outcome_answered_writes_note_and_labels(env):
    service, cw, provider, _ = env()
    cw.add(10, labels=["ligar"])
    call = service.request_call(2, 10)
    result = service.handle_outcome(finished("conv_1", call["call_id"], data={"email": "m@x.com"}))
    assert result["status"] == "done"
    assert cw.label_store[10] == ["ligacao-feita"]
    note = cw.notes[-1][1]
    assert "Ligação feita" in note and "Quer reunião à tarde" in note and "email: m@x.com" in note
    assert "Cliente: Oi, pode falar" in note
    assert cw.attrs[10]["ultima_ligacao_status"] == "done"
    assert "ignored" in service.handle_outcome(finished("conv_1", call["call_id"]))  # webhook repetido


def test_no_answer_retries_then_gives_up(env):
    service, cw, provider, clock = env(profiles=[make_profile(max_attempts=2)])
    cw.add(10, labels=["ligar"])
    call = service.request_call(2, 10)
    out = service.handle_outcome(finished("conv_1", call["call_id"], answered=False))
    assert out["retry_at"] is not None and "ligacao-sem-resposta" in cw.label_store[10]
    clock.now += timedelta(hours=3)
    service.tick()
    assert len(provider.calls) == 2
    out = service.handle_outcome(finished("conv_2", call["call_id"], answered=False))
    assert out["retry_at"] is None
    assert service.store.get(call["call_id"])["status"] == "no_answer"


def test_do_not_call_request_during_call(env):
    service, cw, provider, _ = env()
    cw.add(10, labels=["ligar"])
    call = service.request_call(2, 10)
    service.handle_outcome(finished("conv_1", call["call_id"], data={"nao_ligar": "true"}))
    assert "nao-ligar" in cw.label_store[10]


def test_start_failure_is_retried(env):
    service, cw, provider, _ = env()
    provider.fail = "número inválido"
    cw.add(10, labels=["ligar"])
    out = service.request_call(2, 10)
    assert out["status"] == "queued" and "número inválido" in out["error"]


def test_stale_call_is_polled(env):
    service, cw, provider, clock = env()
    cw.add(10, labels=["ligar"])
    call = service.request_call(2, 10)
    provider.outcomes["conv_1"] = finished("conv_1", call["call_id"])
    clock.now += timedelta(minutes=30)
    service.tick()
    assert service.store.get(call["call_id"])["status"] == "done"


def test_concurrency_limit(env):
    service, cw, provider, clock = env(profiles=[make_profile(max_concurrent_calls=1)])
    clock.now = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)  # sábado: tudo fica na fila
    for i in (1, 2):
        cw.add(i, labels=["campanha"])
    service.enqueue_label(2, "campanha", "campanha teste")
    clock.now = datetime(2026, 11, 30, 14, 0, tzinfo=timezone.utc)
    service.tick()
    assert len(provider.calls) == 1


def test_next_window_and_phone():
    p = make_profile()
    assert policy.next_window(p, datetime(2026, 11, 24, 17, 0, tzinfo=timezone.utc)).hour == 17
    assert policy.next_window(p, datetime(2026, 11, 24, 22, 0, tzinfo=timezone.utc)) == \
        datetime(2026, 11, 25, 13, 0, tzinfo=timezone.utc)
    assert policy.normalize_phone("+55 (11) 99999-0000") == "+5511999990000"
    assert policy.normalize_phone("11999990000") is None


def test_signature():
    body = b'{"type":"post_call_transcription"}'
    ts = str(int(time.time()))
    sig = hmac.new(b"s", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert verify_signature(body, f"t={ts},v0={sig}", "s")
    assert not verify_signature(body, f"t={ts},v0={sig}", "other")
    assert not verify_signature(body, f"t={int(ts) - 7200},v0={sig}", "s")
    assert not verify_signature(body, None, "s")


def test_parse_initiation_failure():
    out = parse_webhook({"type": "call_initiation_failure",
                         "data": {"conversation_id": "c1", "failure_reason": "busy"}})
    assert out.status == "no_answer" and out.finished
    assert parse_webhook({"type": "post_call_audio", "data": {}}) is None


def test_chatwoot_triggers():
    assert trigger_from_chatwoot({"event": "conversation_updated", "id": 5, "inbox_id": 66,
                                  "account": {"id": 2}, "labels": ["ligar"]}, "ligar")[:3] == (2, 5, 66)
    assert trigger_from_chatwoot({"event": "conversation_updated", "id": 5, "account": {"id": 2},
                                  "labels": []}, "ligar") is None
    found = trigger_from_chatwoot({"event": "message_created", "private": True, "content": "/ligar quer proposta",
                                   "account": {"id": 2}, "conversation": {"id": 7, "inbox_id": 66}}, "ligar")
    assert found == (2, 7, 66, "quer proposta")
    assert trigger_from_chatwoot({"event": "message_created", "private": False, "content": "/ligar",
                                  "account": {"id": 2}, "conversation": {"id": 7}}, "ligar") is None


def test_server_endpoints(env):
    service, cw, provider, _ = env()
    cw.add(10, labels=["ligar"])
    client = TestClient(create_app(service, run_scheduler=False))
    assert client.get("/health").json()["profiles"] == {"binary_br": "pronto"}
    assert client.post("/webhooks/chatwoot?token=errado", json={}).status_code == 401
    r = client.post("/webhooks/chatwoot?token=cwsecret",
                    json={"event": "conversation_updated", "id": 10, "inbox_id": 66, "account": {"id": 2},
                          "labels": ["ligar"]})
    assert r.json() == {"accepted": 10} and len(provider.calls) == 1
    assert client.post("/calls", json={"account_id": 2, "conversation_id": 10}).status_code == 401
    assert client.get("/calls", headers={"Authorization": "Bearer apitoken"}).json()[0]["status"] == "calling"

    body = json.dumps({"type": "post_call_transcription", "data": {
        "conversation_id": "conv_1", "status": "done",
        "transcript": [{"role": "user", "message": "alô"}], "metadata": {}, "analysis": {}}}).encode()
    ts = str(int(time.time()))
    sig = hmac.new(b"elsecret", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert client.post("/webhooks/elevenlabs", content=body).status_code == 401
    r = client.post("/webhooks/elevenlabs", content=body, headers={"ElevenLabs-Signature": f"t={ts},v0={sig}"})
    assert r.json()["status"] == "done"


def test_example_profiles_load():
    profiles = load_profiles("config/profiles.example.yaml")
    assert profiles.resolve(2, 66).name == "binary_br"
    br = profiles.get("binary_br")
    assert br.telephony == "whatsapp" and br.caller_id(107) == "1177079652165138"
    assert profiles.resolve(2, 59) is None  # caixa new fica de fora
    assert profiles.get("europa").consent.required
    assert not profiles.get("core").enabled


def test_whatsapp_call_uses_inbox_number_and_permission_template(env):
    profile = make_profile(telephony="whatsapp", phone_number_id="", whatsapp_numbers={66: "6641"},
                           permission_template="permissao_ligacao_v1")
    service, cw, provider, _ = env(profiles=[profile])
    cw.add(10, labels=["ligar"], inbox_id=66)
    cw.add(11, labels=["ligar"], inbox_id=107)  # caixa sem número no perfil
    assert service.request_call(2, 10)["status"] == "calling"
    req = provider.calls[0]
    assert req.phone_number_id == "6641" and req.permission_template == "permissao_ligacao_v1"
    assert "pelo WhatsApp" in cw.notes[-1][1]
    assert service.request_call(2, 11)["status"] == "blocked"


def test_elevenlabs_whatsapp_body():
    import httpx
    from omnichannel.voice.base import CallRequest
    from omnichannel.voice.elevenlabs import ElevenLabs
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"success": True, "conversation_id": "c9"})

    el = ElevenLabs("https://el.test", "k", transport=httpx.MockTransport(handler))
    started = el.start_call(CallRequest(agent_id="a", phone_number_id="p", telephony="whatsapp",
                                        to_number="+5511999990000", variables={"nome": "M"},
                                        permission_template="t", template_language="pt_BR"))
    assert started.provider_call_id == "c9" and seen["path"] == "/v1/convai/whatsapp/outbound-call"
    assert seen["body"]["whatsapp_user_id"] == "5511999990000"
    assert seen["body"]["whatsapp_call_permission_request_template_name"] == "t"


def test_whatsapp_requires_contact_to_have_written(env):
    profile = make_profile(telephony="whatsapp", phone_number_id="", whatsapp_numbers={66: "6641"},
                           permission_template="t")
    service, cw, provider, _ = env(profiles=[profile])
    cw.add(10, labels=["ligar"], inbox_id=66)
    cw.messages = lambda _c: [{"message_type": 1, "content": "oi, aqui é a Binary XZ"}]
    assert service.request_call(2, 10)["status"] == "blocked" and not provider.calls


def test_failure_reason_from_whatsapp_error():
    out = parse_conversation({"conversation_id": "c", "status": "failed", "transcript": [], "metadata": {
        "error": {"code": 138038, "reason": "WhatsApp could not place the call."}}})
    assert out.status == "failed" and "138038" in out.failure_reason


def test_meta_mode_asks_permission_then_calls_when_accepted(env, monkeypatch):
    from omnichannel import meta as meta_api
    profile = make_profile(telephony="meta", phone_number_id="", whatsapp_numbers={66: "6641"},
                           permission_template="retorno_contato_ligacao_v1")
    service, cw, provider, clock = env(profiles=[profile])
    service._meta_factory = lambda _p: None
    state = {"status": "no_permission"}
    monkeypatch.setattr(meta_api, "call_permission", lambda m, phone, wa: {
        "status": state["status"], "can_request": True, "can_call": state["status"] == "permanent"})
    cw.add(10, labels=["ligar"], inbox_id=66)
    out = service.request_call(2, 10)
    assert out["status"] == "queued" and not provider.calls
    assert cw.templates == [(10, "retorno_contato_ligacao_v1", "pt_BR", ["Maria"])]
    service.tick()                                  # ainda sem permissão: não pede de novo
    assert len(cw.templates) == 1 and not provider.calls
    state["status"] = "permanent"                   # contato tocou em permitir (webhook da Meta)
    assert service.permission_granted("5511999990000") == 1
    assert len(provider.calls) == 1 and provider.calls[0].telephony == "meta"
    assert service.store.get(out["call_id"])["attempts"] == 1


def test_meta_mode_gives_up_after_seven_days(env, monkeypatch):
    from datetime import timedelta
    from omnichannel import meta as meta_api
    profile = make_profile(telephony="meta", phone_number_id="", whatsapp_numbers={66: "6641"},
                           permission_template="t")
    service, cw, provider, clock = env(profiles=[profile])
    service._meta_factory = lambda _p: None
    monkeypatch.setattr(meta_api, "call_permission", lambda *a: {
        "status": "no_permission", "can_request": True, "can_call": False})
    cw.add(10, labels=["ligar"], inbox_id=66)
    call = service.request_call(2, 10)
    clock.now += timedelta(days=8)
    service.tick()
    assert service.store.get(call["call_id"])["status"] == "blocked"


def test_round_without_local_database_recovers_from_chatwoot(env):
    """Sessão nova do Claude (banco vazio): a rodada retoma do Chatwoot e grava o resultado."""
    from omnichannel.config import Labels, Profiles
    from omnichannel.service import VoiceService
    from omnichannel.store import Store
    from conftest import make_settings
    service, cw, provider, clock = env()
    cw.add(10, labels=["ligar"])
    first = service.round([2])
    assert first[2]["pedidos_novos"] == 1 and len(provider.calls) == 1
    assert cw.attrs[10]["ligacao_id"] == "conv_1" and "ligacao-em-andamento" in cw.label_store[10]

    fresh = VoiceService(make_settings(), Profiles(Labels(), (make_profile(),)), Store(":memory:"), provider,
                         chatwoot_factory=lambda _a: cw, clock=clock)
    provider.outcomes["conv_1"] = finished("conv_1", 999, answered=False)
    clock.now += timedelta(minutes=5)
    second = fresh.round([2])
    assert second[2]["em_andamento"] == 1
    assert "ligacao-sem-resposta" in cw.label_store[10] and cw.attrs[10]["proxima_ligacao_em"]

    newer = VoiceService(make_settings(), Profiles(Labels(), (make_profile(),)), Store(":memory:"), provider,
                         chatwoot_factory=lambda _a: cw, clock=clock)
    clock.now += timedelta(hours=3)
    third = newer.round([2])
    assert third[2]["novas_tentativas"] == 1 and len(provider.calls) == 2
    assert provider.calls[1].to_number == "+5511999990000"


def test_out_of_hours_note_only_once_across_sessions(env):
    from omnichannel.config import Labels, Profiles
    from omnichannel.service import VoiceService
    from omnichannel.store import Store
    from conftest import make_settings
    service, cw, provider, clock = env()
    clock.now = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)  # sábado
    cw.add(10, labels=["ligar"])
    service.round([2])
    for _ in range(3):                                   # sessões novas de hora em hora
        clock.now += timedelta(hours=1)
        VoiceService(make_settings(), Profiles(Labels(), (make_profile(),)), Store(":memory:"), provider,
                     chatwoot_factory=lambda _a: cw, clock=clock).round([2])
    assert sum("Fora do horário" in n for _, n in cw.notes) == 1 and not provider.calls
