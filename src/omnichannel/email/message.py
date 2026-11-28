"""Montagem da mensagem: texto + HTML simples, cabeçalhos que os provedores exigem e descadastro.

O que conta para a credibilidade (Gmail/Yahoo 2024, Microsoft 2025):
- `List-Unsubscribe` com URL HTTPS + `List-Unsubscribe-Post: List-Unsubscribe=One-Click` (RFC 8058);
- `Message-ID` no domínio do remetente (alinhado com o DKIM/SPF do subdomínio de envio);
- versão em texto puro, HTML leve sem imagens remotas nem pixel de rastreio, sem encurtador de link;
- identificação da empresa e endereço físico no rodapé.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import re
import uuid
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import format_datetime, formataddr
from datetime import datetime, timezone
from urllib.parse import quote

from .config import EmailProfile, Sender


# ---- descadastro --------------------------------------------------------------------------
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def unsubscribe_token(secret: str, email: str, profile: str) -> str:
    payload = f"{email.lower()}|{profile}".encode()
    sig = hmac.new(secret.encode(), payload, hashlib.sha256).digest()[:16]
    return f"{_b64(payload)}.{_b64(sig)}"


def read_unsubscribe_token(secret: str, token: str) -> tuple[str, str] | None:
    """(e-mail, perfil) se o token for válido; senão None."""
    try:
        p, s = token.split(".", 1)
        payload = _unb64(p)
        expected = hmac.new(secret.encode(), payload, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(expected, _unb64(s)):
            return None
        email, profile = payload.decode().split("|", 1)
        return email, profile
    except Exception:
        return None


# ---- corpo ------------------------------------------------------------------------------------
URL_RE = re.compile(r"https?://[^\s<>()]+")

FOOTER = {
    "pt": ("Você recebeu este e-mail porque {motivo}. Se não quiser receber mais, "
           "descadastre-se aqui: {link}"),
    "en": "You are receiving this email because {motivo}. If you'd rather not hear from us, unsubscribe here: {link}",
}
REASON = {
    ("pt", "cold"): "sua empresa atua em um segmento que atendemos",
    ("pt", "contacts"): "você conversou com a {empresa}",
    ("en", "contacts"): "you have been in touch with {empresa}",
    ("pt", "consent"): "você aceitou receber contato da {empresa}",
    ("pt", "newsletter"): "você se inscreveu para receber conteúdo da {empresa}",
    ("en", "cold"): "your company works in a field we serve",
    ("en", "consent"): "you agreed to hear from {empresa}",
    ("en", "newsletter"): "you subscribed to {empresa} updates",
}


def _lang(profile: EmailProfile) -> str:
    return "en" if profile.language.lower().startswith("en") else "pt"


def footer_text(profile: EmailProfile, unsubscribe_url: str) -> str:
    lang = _lang(profile)
    motivo = REASON[(lang, profile.audience)].format(empresa=profile.company_name or "nossa empresa")
    parts = [FOOTER[lang].format(motivo=motivo, link=unsubscribe_url)]
    ident = " · ".join(x for x in (profile.company_name, profile.physical_address) if x)
    if ident:
        parts.append(ident)
    return "\n".join(parts)


def text_to_html(text: str) -> str:
    def para(block: str) -> str:
        escaped = html.escape(block)
        escaped = URL_RE.sub(lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', escaped)
        return "<p>" + escaped.replace("\n", "<br>") + "</p>"
    return "\n".join(para(b) for b in re.split(r"\n\s*\n", text.strip()) if b.strip())


def render_html(body: str, footer: str) -> str:
    return ("<!doctype html><html><head><meta charset=\"utf-8\"></head>"
            "<body style=\"font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;color:#222\">"
            f"{text_to_html(body)}"
            "<hr style=\"border:none;border-top:1px solid #ddd;margin:24px 0 12px\">"
            f"<div style=\"font-size:12px;color:#777\">{text_to_html(footer)}</div>"
            "</body></html>")


@dataclass
class OutgoingEmail:
    sender: Sender
    to_email: str
    to_name: str
    subject: str
    text: str
    html: str
    message_id: str
    reply_to: str = ""
    bounce_address: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    tags: tuple[str, ...] = ()

    def mime(self) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = formataddr((self.sender.name, self.sender.address))
        msg["To"] = formataddr((self.to_name, self.to_email)) if self.to_name else self.to_email
        msg["Subject"] = self.subject
        msg["Date"] = format_datetime(datetime.now(timezone.utc))
        msg["Message-ID"] = self.message_id
        if self.reply_to:
            msg["Reply-To"] = self.reply_to
        for k, v in self.headers.items():
            msg[k] = v
        msg.set_content(self.text)
        msg.add_alternative(self.html, subtype="html")
        return msg


def build_email(*, profile: EmailProfile, sender: Sender, to_email: str, to_name: str, subject: str, body: str,
                public_url: str, secret: str, campaign: str, email_id: int) -> OutgoingEmail:
    token = unsubscribe_token(secret, to_email, profile.name)
    url = f"{public_url}/email/unsubscribe?t={token}"
    footer = footer_text(profile, url)
    signature = profile.signature.strip()
    full_body = body.strip() + (f"\n\n{signature}" if signature and signature not in body[-200:] else "")
    unsub = [f"<{url}>"]
    if profile.unsubscribe_mailto:
        unsub.append(f"<mailto:{profile.unsubscribe_mailto}?subject={quote('unsubscribe ' + token)}>")
    headers = {
        "List-Unsubscribe": ", ".join(unsub),
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        # Feedback-ID: o Gmail agrupa reclamações por campanha no Postmaster Tools
        "Feedback-ID": f"{campaign}:{profile.name}:{profile.audience}:binaryxz",
        "X-Omnichannel-Id": str(email_id),
    }
    if profile.audience in ("consent", "newsletter"):
        headers["Precedence"] = "bulk"
    return OutgoingEmail(
        sender=sender, to_email=to_email, to_name=to_name, subject=subject.strip(),
        text=f"{full_body}\n\n--\n{footer}\n", html=render_html(full_body, footer),
        message_id=f"<{uuid.uuid4().hex}@{sender.domain}>", reply_to=profile.reply_to,
        bounce_address=profile.bounce_address or sender.address, headers=headers, tags=(campaign, profile.name),
    )
