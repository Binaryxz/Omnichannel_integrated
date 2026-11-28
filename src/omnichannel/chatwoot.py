"""Cliente mínimo da Application API do Chatwoot (self-hosted ou nuvem).

Só o que o plugin precisa: ler a conversa e o contato, gravar nota privada, trocar etiquetas,
gravar atributos e listar conversas por etiqueta (para disparos em lote).
"""
from __future__ import annotations

from typing import Any, Iterator

import httpx


class ChatwootError(RuntimeError):
    pass


class Chatwoot:
    def __init__(self, base_url: str, account_id: int, api_token: str,
                 transport: httpx.BaseTransport | None = None, timeout: float = 30.0):
        self.account_id = int(account_id)
        self.http = httpx.Client(
            base_url=f"{base_url.rstrip('/')}/api/v1/accounts/{self.account_id}",
            # Sem token no .env, o proxy da sessão do Claude injeta o segredo do ambiente.
            headers={"api_access_token": api_token or "injected-by-proxy"},
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self.http.close()

    def _req(self, method: str, url: str, **kw: Any) -> Any:
        resp = self.http.request(method, url, **kw)
        if resp.status_code >= 400:
            raise ChatwootError(f"{method} {url} -> {resp.status_code}: {resp.text[:300]}")
        return resp.json() if resp.content else {}

    # ---- leitura -------------------------------------------------------------
    def conversation(self, conversation_id: int) -> dict:
        return self._req("GET", f"/conversations/{conversation_id}")

    def messages(self, conversation_id: int, pages: int = 5) -> list[dict]:
        """Mensagens mais recentes (até `pages` páginas de 20), em ordem cronológica."""
        out: dict[int, dict] = {}
        before = None
        for _ in range(pages):
            params = {"before": before} if before else None
            batch = self._req("GET", f"/conversations/{conversation_id}/messages", params=params).get("payload") or []
            if not batch:
                break
            out.update({m["id"]: m for m in batch if "id" in m})
            oldest = min(m["id"] for m in batch if "id" in m)
            if before is not None and oldest >= before:
                break
            before = oldest
            if len(batch) < 20:
                break
        return sorted(out.values(), key=lambda m: m.get("created_at") or 0)

    def conversations_with_label(self, label: str) -> Iterator[dict]:
        page = 1
        body = {"payload": [{"attribute_key": "labels", "filter_operator": "equal_to",
                             "values": [label], "query_operator": None}]}
        while True:
            data = self._req("POST", "/conversations/filter", params={"page": page}, json=body)
            items = data.get("payload") or []
            if not items:
                return
            yield from items
            page += 1

    # ---- escrita -------------------------------------------------------------
    def private_note(self, conversation_id: int, text: str) -> dict:
        return self._req("POST", f"/conversations/{conversation_id}/messages",
                         json={"content": text, "message_type": "outgoing", "private": True})

    def send_template(self, conversation_id: int, content: str, name: str, language: str,
                      params: list[str], category: str = "MARKETING") -> dict:
        """Modelo do WhatsApp enviado pela conversa (aparece no Chatwoot como mensagem normal)."""
        return self._req("POST", f"/conversations/{conversation_id}/messages", json={
            "content": content, "message_type": "outgoing",
            "template_params": {"name": name, "category": category, "language": language,
                                "processed_params": {str(i + 1): v for i, v in enumerate(params)}}})

    def labels(self, conversation_id: int) -> list[str]:
        return list(self._req("GET", f"/conversations/{conversation_id}/labels").get("payload") or [])

    def update_labels(self, conversation_id: int, add: set[str] = frozenset(),
                      remove: set[str] = frozenset()) -> list[str]:
        """O endpoint do Chatwoot substitui a lista inteira: lê, ajusta e regrava."""
        current = self.labels(conversation_id)
        new = [l for l in current if l not in remove]
        new += sorted(l for l in add if l not in new)
        if new != current:
            self._req("POST", f"/conversations/{conversation_id}/labels", json={"labels": new})
        return new

    def set_conversation_attributes(self, conversation_id: int, attrs: dict[str, Any]) -> None:
        self._req("POST", f"/conversations/{conversation_id}/custom_attributes",
                  json={"custom_attributes": attrs})


def contact_of(conversation: dict) -> dict:
    return ((conversation.get("meta") or {}).get("sender")) or {}
