"""Confere o DNS do domínio de envio: SPF, DKIM, DMARC e MX (para respostas e bounces)."""
from __future__ import annotations

from .dnsq import query

COMMON_SELECTORS = ("default", "mail", "dkim", "s1", "s2", "k1", "kumo", "postal", "brevo1", "brevo2",
                    "mlsend", "mlsend2", "zmail", "google", "selector1", "selector2")


def _txt(name: str) -> list[str] | None:
    return query(name, "TXT")


def _mx(name: str) -> list[str] | None:
    return query(name, "MX")


def check_domain(domain: str, selectors: tuple[str, ...] = ()) -> list[tuple[bool, str]]:
    """Lista de (ok, linha) para mostrar no `omnichannel email check`."""
    out: list[tuple[bool, str]] = []
    root = _txt(domain)
    if root is None:
        return [(False, f"não consegui consultar o DNS de {domain} (rede sem DNS e sem DNS por HTTPS)")]
    spf = [t for t in root if t.lower().startswith("v=spf1")]
    if len(spf) == 1:
        strict = spf[0].rstrip().endswith(("-all", "~all"))
        out.append((strict, f"SPF {spf[0]}" + ("" if strict else "  ← termine com -all ou ~all")))
    else:
        out.append((False, f"SPF: {'nenhum registro' if not spf else 'mais de um registro (inválido)'} em {domain}"))
    found = []
    for sel in dict.fromkeys(selectors + COMMON_SELECTORS):
        recs = [t for t in (_txt(f"{sel}._domainkey.{domain}") or []) if "p=" in t]
        if recs:
            found.append(sel)
    out.append((bool(found), f"DKIM: seletores {', '.join(found)}" if found else
                f"DKIM: nenhum seletor encontrado em {domain} (configure no MTA/provedor e publique a chave)"))
    parts = domain.split(".")
    dmarc, where = [], ""
    for i in range(0, max(1, len(parts) - 1)):
        name = "_dmarc." + ".".join(parts[i:])
        dmarc = [t for t in (_txt(name) or []) if t.lower().startswith("v=dmarc1")]
        if dmarc:
            where = name
            break
    if dmarc:
        tags = {k.strip().lower(): v.strip() for k, _, v in (p.partition("=") for p in dmarc[0].split(";")) if k.strip()}
        pol = tags.get("sp" if where != f"_dmarc.{domain}" and "sp" in tags else "p", "none").lower()
        ok = pol in ("quarantine", "reject")
        out.append((ok, f"DMARC ({where}): p={pol}" + ("" if ok else
                    "  ← só monitora; suba para quarantine e depois reject quando os relatórios estiverem limpos")))
        if "rua" not in tags:
            out.append((False, "DMARC sem rua= (sem relatórios, você não vê quem envia em seu nome)"))
    else:
        out.append((False, f"DMARC: nenhum registro para {domain} nem domínios acima"))
    mx = _mx(domain) or []
    out.append((bool(mx), f"MX: {', '.join(mx)}" if mx else
                f"MX: nenhum em {domain} (respostas e bounces precisam de um destino; ex.: Reply-To para a caixa do Chatwoot)"))
    return out
