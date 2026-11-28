from __future__ import annotations

from datetime import datetime, timezone

import pytest

from omnichannel.config import Consent, Labels, Profile, Profiles, Settings
from omnichannel.service import VoiceService
from omnichannel.store import Store
from omnichannel.voice.base import CallOutcome, StartedCall

# Terça-feira, 14h em São Paulo (17h UTC): dentro do horário 10h-18h.
TUESDAY_2PM_SP = datetime(2026, 11, 24, 17, 0, tzinfo=timezone.utc)


class FakeChatwoot:
    def __init__(self):
        self.conversations: dict[int, dict] = {}
        self.label_store: dict[int, list[str]] = {}
        self.notes: list[tuple[int, str]] = []
        self.attrs: dict[int, dict] = {}

    def add(self, conv_id: int, *, phone="+5511999990000", name="Maria Souza", labels=(), inbox_id=66,
            contact_attrs=None):
        self.conversations[conv_id] = {
            "id": conv_id, "inbox_id": inbox_id,
            "meta": {"sender": {"id": 1, "name": name, "phone_number": phone,
                                "custom_attributes": contact_attrs or {}, "additional_attributes": {}}},
        }
        self.label_store[conv_id] = list(labels)

    def conversation(self, conv_id):
        conv = dict(self.conversations[conv_id])
        conv["labels"] = list(self.label_store[conv_id])
        conv["custom_attributes"] = dict(self.attrs.get(conv_id, {}))
        return conv

    def messages(self, conv_id):
        return [{"message_type": 0, "content": "Quero um app de banco digital", "created_at": 1},
                {"message_type": 1, "content": "Perfeito! Para quando?", "created_at": 2},
                {"message_type": 1, "content": "nota interna", "private": True, "created_at": 3}]

    def labels(self, conv_id):
        return list(self.label_store[conv_id])

    def update_labels(self, conv_id, add=frozenset(), remove=frozenset()):
        cur = [l for l in self.label_store[conv_id] if l not in remove]
        cur += sorted(l for l in add if l not in cur)
        self.label_store[conv_id] = cur
        return cur

    def send_template(self, conv_id, content, name, language, params, category="MARKETING"):
        self.templates = getattr(self, "templates", []) + [(conv_id, name, language, params)]

    def private_note(self, conv_id, text):
        self.notes.append((conv_id, text))

    def set_conversation_attributes(self, conv_id, attrs):
        self.attrs.setdefault(conv_id, {}).update(attrs)

    def conversations_with_label(self, label):
        return [self.conversation(i) for i, ls in self.label_store.items() if label in ls]


class FakeProvider:
    def __init__(self):
        self.calls = []
        self.fail = None
        self.outcomes: dict[str, CallOutcome] = {}

    def start_call(self, req):
        if self.fail:
            raise RuntimeError(self.fail)
        self.calls.append(req)
        return StartedCall(provider_call_id=f"conv_{len(self.calls)}", raw={})

    def get_outcome(self, provider_call_id):
        return self.outcomes[provider_call_id]


def make_profile(**over) -> Profile:
    base = dict(name="binary_br", enabled=True, account_id=2, inbox_ids=(66, 107), agent_id="agent_x",
                phone_number_id="phnum_x", telephony="twilio", language="pt", timezone="America/Sao_Paulo",
                business_hours="10:00-18:00", business_days="1-5", allowed_prefixes=("+55",), max_attempts=3,
                retry_after_minutes=120, max_concurrent_calls=2, history_messages=15, consent=Consent(),
                extra_variables={"atendente": "Aline"})
    base.update(over)
    return Profile(**base)


def make_settings(mode="on") -> Settings:
    return Settings(chatwoot_url="https://cw.test", chatwoot_api_token="t", chatwoot_webhook_token="cwsecret",
                    elevenlabs_api_url="https://el.test", elevenlabs_api_key="k", elevenlabs_webhook_secret="elsecret",
                    api_token="apitoken", database_path=":memory:", profiles_file="", mode=mode,
                    scheduler_interval_seconds=60, stale_call_minutes=20)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def env():
    def build(mode="on", profiles=None):
        cw = FakeChatwoot()
        provider = FakeProvider()
        clock = Clock(TUESDAY_2PM_SP)
        service = VoiceService(make_settings(mode), Profiles(Labels(), tuple(profiles or [make_profile()])),
                               Store(":memory:"), provider, chatwoot_factory=lambda _a: cw, clock=clock)
        return service, cw, provider, clock
    return build
