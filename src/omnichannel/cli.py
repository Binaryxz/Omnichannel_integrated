"""omnichannel serve | ligar | disparar | fila | rodar-fila | check | whatsapp | email ..."""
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
    settings = Settings.from_env()
    profiles = load_profiles(settings.profiles_file)
    provider = ElevenLabs(settings.elevenlabs_api_url, settings.elevenlabs_api_key)
    return VoiceService(settings, profiles, Store(settings.database_path), provider)


def build_email_service(voice: VoiceService):
    """Canal de e-mail com o mesmo banco e o mesmo Chatwoot das ligações. None se não há perfil de e-mail."""
    import os
    from .email.config import EmailSettings, attach_mailboxes, load_email_profiles
    from .email.inbox import InboxServer
    from .email.verify import build_verifier
    from .email.service import EmailService
    from .email.store import EmailStore
    from .email.transports import build_transports
    profiles = load_email_profiles(voice.settings.profiles_file)
    if not profiles.items:
        return None
    settings = EmailSettings.from_env()
    profiles = attach_mailboxes(profiles, settings.mailboxes)
    writer = None
    if os.environ.get("EMAIL_AI", "on").strip().lower() not in ("off", "0", "false", "nao", "não"):
        try:
            from .email.compose import ClaudeWriter
            writer = ClaudeWriter(settings.anthropic_model)
        except Exception as exc:  # sem SDK ou sem credencial: usa o modelo de reserva
            logging.getLogger("omnichannel.email").warning("IA desligada: %s", exc)
    return EmailService(settings, profiles, EmailStore(voice.store.conn, voice.store.lock),
                        build_transports(settings), writer, voice.cw,
                        verifier=build_verifier(settings.verify_provider, settings.verify_api_key),
                        inboxes=[InboxServer(m.address, m.imap_host, m.imap_port, m.server.username, m.server.password)
                                 for m in settings.mailboxes if m.imap_host])


def cmd_email(voice: VoiceService, args) -> int:
    from .email.dns_check import check_domain
    email = build_email_service(voice)
    if email is None:
        print("Nenhum perfil com seção email no profiles.yaml.")
        return 1
    if args.ecmd == "check":
        s = email.settings
        problems = 0
        print(f"EMAIL_MODE={s.mode} · IA {'ligada (' + s.anthropic_model + ')' if email.writer else 'desligada'} · "
              f"{len(s.mailboxes)} caixa(s) em EMAIL_MAILBOXES_FILE · verificação "
              f"{s.verify_provider if email.verifier else 'desligada (EMAIL_VERIFY / EMAIL_VERIFY_API_KEY)'}")
        if not email.verifier:
            print("  sem verificação paga: em lista fria o bounce passa de 2% e as caixas caem")
        no_imap = [m.address for m in s.mailboxes if not m.imap_host and m.server.host]
        if no_imap:
            problems += 1
            print(f"  {len(no_imap)} caixa(s) sem imap_host: bounces e respostas dessas caixas não voltam "
                  f"(ex.: {no_imap[0]})")
        for name, ok in (("EMAIL_PUBLIC_URL", s.public_url), ("EMAIL_UNSUBSCRIBE_SECRET", s.unsubscribe_secret),
                         ("EMAIL_WEBHOOK_TOKEN", s.webhook_token)):
            if not ok:
                problems += 1
                print(f"  falta {name}")
        for p in email.profiles.items:
            paused = email.paused(p.name)
            print(f"- {p.name}: {'ligado' if p.enabled else 'desligado'} · público {p.audience} · conta {p.account_id}"
                  + (f" · PAUSADO: {paused}" if paused else ""))
            if not p.physical_address:
                problems += 1
                print("    falta email.physical_address (endereço da empresa no rodapé)")
            if not p.fallback_body:
                print("    sem email.fallback: se a IA falhar, o e-mail não sai")
            for snd in p.senders:
                why = email.usable_transport(p, snd)
                st = email.sender_status(p, snd)
                rest = email.resting(snd.address)
                print(f"    {snd.address} via {snd.transport}: " + (f"NÃO USA ({why})" if why else
                      f"dia {st['days_active']} do aquecimento, {st['sent_today']}/{st['cap_today']} hoje"
                      + (f" · DESCANSANDO até {rest}" if rest else "")))
                problems += bool(why)
            for domain in sorted({snd.domain for snd in p.senders}):
                print(f"    DNS {domain}:")
                for ok, line in check_domain(domain):
                    problems += not ok
                    print(f"      {'ok ' if ok else '!! '}{line}")
        return 1 if problems else 0
    if args.ecmd == "brevo":
        return cmd_brevo(email, args)
    if args.ecmd == "campanha":
        if bool(args.etiqueta) == bool(args.csv):
            print("Use --etiqueta (conversas do Chatwoot) ou --csv (lista), um dos dois.")
            return 2
        brief = open(args.brief_arquivo, encoding="utf-8").read() if args.brief_arquivo else args.brief
        if args.etiqueta:
            out = email.campaign_from_label(args.perfil, args.nome, args.etiqueta, brief, args.limite)
        else:
            out = email.campaign_from_csv(args.perfil, args.nome, args.csv, brief, args.limite)
        print(json.dumps(out, ensure_ascii=False))
        return 0
    if args.ecmd == "fila":
        print(json.dumps(email.store.summary(args.campanha), ensure_ascii=False))
        for r in email.store.recent(args.limite, args.campanha):
            print(f"#{r['id']} {r['status']:<12} {r['profile']:<10} camp {r['campaign_id']} {r['email']:<32} "
                  f"{r['sender'] or '-'} {r['subject'] or ''} {r['last_error'] or ''}")
        return 0
    if args.ecmd == "previa":
        rows = [r for r in email.store.recent(500, args.campanha) if r["subject"]][: args.limite]
        for r in rows:
            print(f"=== #{r['id']} {r['status']} para {r['email']} de {r['sender']} ({r['content_source']})\n"
                  f"Assunto: {r['subject']}\n\n{r['body']}\n")
        return 0
    if args.ecmd == "relatorio":
        rows = email.store.report(args.por, args.campanha)
        if not rows:
            print("Nada enviado ainda.")
            return 0
        print(f"{args.por:<34} {'enviados':>8} {'respostas':>9} {'%resp':>6} {'bounce':>6} {'%b':>5} "
              f"{'spam':>4} {'descad':>6} {'bloq':>5} {'fila':>5} {'simul':>5}")
        for r in rows:
            print(f"{str(r['grupo'])[:34]:<34} {r['enviados']:>8} {r['respostas']:>9} {r['taxa_resposta']:>6} "
                  f"{r['bounces']:>6} {r['taxa_bounce']:>5} {r['reclamacoes']:>4} {r['descadastros']:>6} "
                  f"{r['bloqueados']:>5} {r['na_fila']:>5} {r['simulados']:>5}")
        print("\nReferência para e-mail frio: bounce < 2%, spam < 0,1%; resposta de 1% a 5% é comum.")
        return 0
    if args.ecmd == "caixas":
        print(json.dumps(email.poll_inboxes(force=True), ensure_ascii=False))
        return 0
    if args.ecmd == "rodar":
        print(json.dumps(email.tick(), ensure_ascii=False))
        return 0
    if args.ecmd == "retomar":
        email.resume(args.perfil)
        print(f"perfil {args.perfil} retomado")
        return 0
    if args.ecmd == "descadastrar":
        email.unsubscribe(args.endereco, source="manual")
        print(f"{args.endereco} na lista de supressão")
        return 0
    return 2


def cmd_brevo(email, args) -> int:
    """Situação da conta do Brevo; com --criar-dominio / --criar-webhook, configura (mudança externa)."""
    from .email.transports import BrevoAdmin, dns_records
    s = email.settings
    brevo = BrevoAdmin(s.brevo_api_url, s.brevo_api_key)
    try:
        acc = brevo.account()
    except Exception as exc:
        print(f"Brevo inacessível: {exc}\n(cadastre EMAIL_BREVO_API_KEY no .env do servidor ou como segredo de rede "
              "do ambiente para api.brevo.com)")
        return 1
    plans = ", ".join(f"{p.get('type')} {p.get('credits', '')}".strip() for p in acc.get("plan") or [])
    print(f"Conta Brevo: {acc.get('companyName', '?')} · plano {plans or '?'}")
    wanted = sorted({snd.domain for p in email.profiles.items for snd in p.senders if snd.transport == "brevo"})
    have = {d.get("domain_name"): d for d in brevo.domains()}
    problems = 0
    for name in wanted:
        if name not in have and args.criar_dominio:
            brevo.create_domain(name)
            print(f"- {name}: criado no Brevo")
            have[name] = {"domain_name": name}
        if name not in have:
            problems += 1
            print(f"- {name}: NÃO está no Brevo (rode com --criar-dominio)")
            continue
        info = brevo.domain(name)
        ok = bool(info.get("authenticated")) and bool(info.get("verified"))
        if not ok and args.autenticar:
            try:
                brevo.authenticate_domain(name)
                info = brevo.domain(name)
                ok = bool(info.get("authenticated")) and bool(info.get("verified"))
            except Exception as exc:
                print(f"    autenticação ainda não passou: {exc}")
        problems += not ok
        print(f"- {name}: {'autenticado' if ok else 'falta autenticar'}")
        for kind, host, value, state in dns_records(info):
            print(f"    [{state}] {kind} {host} = {value}")
    url = f"{s.public_url}/webhooks/email/brevo?token={s.webhook_token}" if s.public_url and s.webhook_token else ""
    hooks = [h for h in brevo.webhooks() if "/webhooks/email/brevo" in str(h.get("url", ""))]
    if not hooks and args.criar_webhook:
        if not url:
            print("webhook: faltam EMAIL_PUBLIC_URL e EMAIL_WEBHOOK_TOKEN")
            return 1
        brevo.create_webhook(url)
        hooks = [{"url": url}]
    print(f"Webhook de eventos: {'ok' if hooks else 'falta (rode com --criar-webhook)'}")
    problems += not hooks
    return 1 if problems else 0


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
    sub.add_parser("check", help="confere configuração, ElevenLabs e Chatwoot")
    p = sub.add_parser("whatsapp", help="chamadas na Meta e modelo de permissão de cada número")
    p.add_argument("--ativar", action="store_true", help="liga as chamadas nos números que estão desligados")
    p.add_argument("--criar-modelo", action="store_true", help="cria o modelo de permissão onde faltar")
    e = sub.add_parser("email", help="disparos de e-mail").add_subparsers(dest="ecmd", required=True)
    e.add_parser("check", help="configuração, remetentes, aquecimento e DNS (SPF/DKIM/DMARC)")
    p = e.add_parser("campanha", help="cria/estende uma campanha e põe os contatos na fila")
    p.add_argument("--perfil", required=True)
    p.add_argument("--nome", required=True, help="nome da campanha (o mesmo nome continua a campanha)")
    p.add_argument("--etiqueta", help="conversas do Chatwoot com esta etiqueta")
    p.add_argument("--csv", help="lista CSV com colunas email, nome, empresa...")
    p.add_argument("--brief", default="", help="instrução da campanha para a IA")
    p.add_argument("--brief-arquivo", help="instrução da campanha num arquivo")
    p.add_argument("--limite", type=int)
    for name in ("fila", "previa"):
        p = e.add_parser(name, help="situação da fila" if name == "fila" else "textos gerados (simulação ou enviados)")
        p.add_argument("--campanha", type=int)
        p.add_argument("--limite", type=int, default=30 if name == "fila" else 5)
    e.add_parser("rodar", help="processa a fila uma vez")
    e.add_parser("caixas", help="lê agora as caixas de prospecção (bounces e respostas)")
    p = e.add_parser("relatorio", help="retorno: enviados, respostas, bounces, spam, descadastros")
    p.add_argument("--por", choices=("campaign", "sender", "day"), default="campaign",
                   help="agrupar por campanha, remetente ou dia")
    p.add_argument("--campanha", type=int)
    p = e.add_parser("brevo", help="conta, domínio de envio (DNS pedido) e webhook no Brevo")
    p.add_argument("--criar-dominio", action="store_true", help="cria no Brevo os domínios dos remetentes")
    p.add_argument("--autenticar", action="store_true", help="pede ao Brevo para conferir o DNS")
    p.add_argument("--criar-webhook", action="store_true", help="cria o webhook de bounces/spam/descadastro")
    p = e.add_parser("retomar", help="tira o perfil da pausa automática")
    p.add_argument("--perfil", required=True)
    p = e.add_parser("descadastrar", help="põe um endereço na lista de supressão")
    p.add_argument("--endereco", required=True)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    service = build_service()
    if args.cmd == "serve":
        import uvicorn
        from .server import create_app
        uvicorn.run(create_app(service, email=build_email_service(service)), host=args.host, port=args.port)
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
    if args.cmd == "rodar-fila":
        service.tick()
        return 0
    if args.cmd == "check":
        return cmd_check(service)
    if args.cmd == "email":
        return cmd_email(service, args)
    if args.cmd == "whatsapp":
        return cmd_whatsapp(service, args.ativar, args.criar_modelo)
    return 2


if __name__ == "__main__":
    sys.exit(main())
