"""omnichannel serve | ligar | disparar | fila | rodar-fila | rodada | check | whatsapp"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import Settings, load_profiles
from .service import VoiceService
from .store import Store
from .voice.elevenlabs import ElevenLabs


def _load_dotenv(path: str = ".env") -> None:
    import os
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def build_service() -> VoiceService:
    import os
    from .gateway.provider import GatewayProvider, RoutingProvider
    from .meta import Meta
    settings = Settings.from_env()
    profiles = load_profiles(settings.profiles_file)
    elevenlabs = ElevenLabs(settings.elevenlabs_api_url, settings.elevenlabs_api_key)
    gateway = None
    if any(p.telephony == "meta" for p in profiles.items):
        token_by_phone = {phone_id: os.environ.get(p.meta_token_env, "")
                          for p in profiles.items for phone_id in p.whatsapp_numbers.values()}
        gateway = GatewayProvider(el_api_url=settings.elevenlabs_api_url, el_api_key=settings.elevenlabs_api_key,
                                  meta_for=lambda phone_id: Meta(token_by_phone.get(phone_id, "")),
                                  ice_servers=list(settings.stun_servers))
    service = VoiceService(settings, profiles, Store(settings.database_path), RoutingProvider(elevenlabs, gateway))
    service.gateway = gateway
    return service


def cmd_check(service: VoiceService) -> int:
    s = service.settings
    print(f"CALL_MODE={s.mode} · Chatwoot {s.chatwoot_url} · perfis em {s.profiles_file}")
    problems = 0
    for name, ok in (("CHATWOOT_API_TOKEN", s.chatwoot_api_token), ("CHATWOOT_WEBHOOK_TOKEN", s.chatwoot_webhook_token),
                     ("ELEVENLABS_WEBHOOK_SECRET", s.elevenlabs_webhook_secret), ("OMNICHANNEL_API_TOKEN", s.api_token)):
        if not ok:
            problems += 1
            print(f"  falta {name}")
    try:
        agents = {a.get("agent_id"): a.get("name") for a in service.provider.agents()}
        numbers = {n.get("phone_number_id"): n.get("phone_number") for n in service.provider.phone_numbers()}
        print(f"ElevenLabs: {len(agents)} agente(s), {len(numbers)} número(s)")
    except Exception as exc:
        problems += 1
        agents, numbers = {}, {}
        print(f"ElevenLabs: erro ({exc})")
    for p in service.profiles.items:
        state = "desligado" if not p.enabled else "pronto" if p.ready else "ligado, falta agente de voz/número/modelo"
        print(f"- {p.name}: {state} · conta {p.account_id} · caixas {list(p.inbox_ids) or 'todas'} · {p.telephony}")
        if p.enabled:
            if p.agent_id and p.agent_id not in agents:
                problems += 1
                print(f"    agent_id {p.agent_id} não existe na ElevenLabs")
            if p.telephony != "whatsapp" and p.phone_number_id and p.phone_number_id not in numbers:
                problems += 1
                print(f"    phone_number_id {p.phone_number_id} não existe na ElevenLabs")
            try:
                service.cw(p.account_id)._req("GET", "/inboxes")
                print("    Chatwoot: acesso ok")
            except Exception as exc:
                problems += 1
                print(f"    Chatwoot: erro ({exc})")
    return 1 if problems else 0


def cmd_whatsapp(service: VoiceService, enable: bool, create_template: bool = False) -> int:
    """Para cada perfil de WhatsApp: número da caixa, chamadas na Meta e modelo de permissão."""
    import os
    from .meta import Meta, create_permission_template
    problems = 0
    for p in service.profiles.items:
        if p.telephony != "whatsapp" or not p.whatsapp_numbers:
            continue
        meta = Meta(os.environ.get(p.meta_token_env, ""))
        try:
            inboxes = {i["id"]: i for i in service.cw(p.account_id)._req("GET", "/inboxes").get("payload", [])}
        except Exception as exc:
            problems += 1
            print(f"- {p.name}: Chatwoot conta {p.account_id} inacessível ({exc})")
            continue
        print(f"- {p.name} ({'ligado' if p.enabled else 'desligado'}), modelo {p.permission_template or '(falta)'}")
        for inbox_id, phone_id in p.whatsapp_numbers.items():
            inbox = inboxes.get(inbox_id) or {}
            waba = (inbox.get("provider_config") or {}).get("business_account_id")
            line = f"    caixa {inbox_id} {inbox.get('name', '?')} {inbox.get('phone_number', '')}: "
            try:
                st = meta.calling_settings(phone_id)
                if enable and st.get("status") != "ENABLED":
                    meta.enable_calling(phone_id)
                    st = meta.calling_settings(phone_id)
                line += f"chamadas {st.get('status')} ({st.get('call_permission_mode', '')})"
                tpls = meta.permission_templates(waba) if waba else []
                mine = [t for t in tpls if t["name"] == p.permission_template]
                if create_template and waba and p.permission_template and not mine:
                    create_permission_template(meta, waba, p.permission_template, p.template_language)
                    mine = [t for t in meta.permission_templates(waba) if t["name"] == p.permission_template]
                ok = [t for t in mine if t["status"] == "APPROVED"]
                state = "aprovado" if ok else (f"{mine[0]['status']} na Meta" if mine else "NÃO encontrado")
                line += f" · modelo {state}"
                if not ok:
                    problems += 1
                    if tpls:
                        line += f" (existem: {', '.join(t['name'] for t in tpls)})"
                if st.get("status") != "ENABLED":
                    problems += 1
            except Exception as exc:
                problems += 1
                line += f"erro ({exc})"
            print(line)
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(prog="omnichannel", description="Plugin omnichannel · ligações")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve", help="sobe o servidor (webhooks + fila)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8090)
    p = sub.add_parser("ligar", help="pede ligação para uma conversa")
    p.add_argument("--conta", type=int, required=True)
    p.add_argument("--conversa", type=int, required=True)
    p.add_argument("--motivo", default="")
    p = sub.add_parser("disparar", help="enfileira ligações para todas as conversas com uma etiqueta")
    p.add_argument("--conta", type=int, required=True)
    p.add_argument("--etiqueta", required=True)
    p.add_argument("--motivo", default="")
    p.add_argument("--limite", type=int)
    p = sub.add_parser("fila", help="mostra as últimas ligações")
    p.add_argument("--limite", type=int, default=30)
    sub.add_parser("rodar-fila", help="processa a fila uma vez (para cron, se não usar o serve)")
    p = sub.add_parser("rodada", help="rodada completa sem servidor: retoma do Chatwoot, pega etiquetas, liga e grava resultados")
    p.add_argument("--conta", type=int, action="append", required=True)
    sub.add_parser("check", help="confere configuração, ElevenLabs e Chatwoot")
    p = sub.add_parser("whatsapp", help="chamadas na Meta e modelo de permissão de cada número")
    p.add_argument("--ativar", action="store_true", help="liga as chamadas nos números que estão desligados")
    p.add_argument("--criar-modelo", action="store_true", help="cria o modelo de permissão onde faltar")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    service = build_service()
    if args.cmd == "serve":
        import uvicorn
        from .server import create_app
        uvicorn.run(create_app(service), host=args.host, port=args.port)
        return 0
    if args.cmd == "ligar":
        print(json.dumps(service.request_call(args.conta, args.conversa, args.motivo, "cli"), ensure_ascii=False))
        return 0
    if args.cmd == "disparar":
        result = service.enqueue_label(args.conta, args.etiqueta, args.motivo, args.limite)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "fila":
        for r in service.store.recent(args.limite):
            print(f"#{r['id']} {r['status']:<9} {r['profile']:<12} conta {r['account_id']} conversa "
                  f"{r['conversation_id']} tent. {r['attempts']} próx. {r['next_attempt_at'] or '-'} "
                  f"{r['last_error'] or ''}")
        return 0
    if args.cmd == "rodada":
        result = service.round(args.conta)
        fila = result.pop("fila")
        print(json.dumps(result, ensure_ascii=False))
        for r in fila:
            print(f"#{r['id']} {r['status']:<9} conversa {r['conversation_id']} tent. {r['attempts']} "
                  f"{r['provider_call_id'] or ''} {r['last_error'] or ''}")
        return 0
    if args.cmd == "rodar-fila":
        service.tick()
        return 0
    if args.cmd == "check":
        return cmd_check(service)
    if args.cmd == "whatsapp":
        return cmd_whatsapp(service, args.ativar, args.criar_modelo)
    return 2


if __name__ == "__main__":
    sys.exit(main())
