# E-mails prontos · prospecção fria Binary XZ (Brasil, B2B)

Sequência de 3 e-mails para copiar e colar enquanto o envio automático (Zoho) não está ligado.
As variáveis entre `{{ }}` vêm da planilha de leads (`config/leads.example.csv`). Quase toda
ferramenta de mala direta (Zoho Mail, Gmail, extensões de "mail merge") entende esse formato; se não
entender, troque à mão.

Regras para não queimar o envio temporário:
- No máximo **30 a 40 por caixa por dia**, espaçados (não tudo de uma vez), só em dia útil, 8h-18h.
- **Nunca pelas caixas do `binaryxz.com`** (o e-mail do dia a dia e o do Chatwoot dependem dele).
- Um e-mail por pessoa, com o nome dela no "Para" (nunca vários destinatários no mesmo e-mail, nem CCO).
- Texto puro, **sem link, sem imagem, sem anexo**. A assinatura também sem link.
- Quem responder sai da sequência. Quem pedir para sair: nunca mais.
- Rodapé de descadastro e endereço da empresa em todo e-mail (obrigação da LGPD e boa prática).

---

## E-mail 1 · primeiro contato (dia 1)

**Assunto (escolha um; alterne entre eles):**
- A. `{{empresa}}: software sob medida em 90 dias`
- B. `Pergunta rápida sobre a operação da {{empresa}}`
- C. `{{primeiro_nome}}, ideia para a {{empresa}}`

**Corpo:**

```
Olá, {{primeiro_nome}}, tudo bem?

Sou a Aline, da Binary XZ. A gente desenvolve software sob medida (aplicativos, sistemas e
automações) para empresas que precisam de tecnologia própria sem montar um time inteiro.

O que costuma chamar atenção: entregamos até 10x mais rápido e com cerca de 40% menos custo que um
projeto tradicional, em média em 90 dias.

Imagino que na {{empresa}} existam processos que ainda dependem de planilha ou de trabalho manual.
Faz sentido uma conversa de 20 minutos para eu entender o cenário de vocês? Você escolhe o dia.

Aline
Binary XZ · software sob medida

--
Se preferir não receber mais nossos e-mails, é só responder "remover".
Binary XZ · {{endereco_empresa}}
```

---

## E-mail 2 · lembrete curto (dia 4, só para quem não respondeu)

Enviar como **resposta** ao e-mail 1 (mesmo assunto, com "Re:"), para ficar na mesma conversa.

```
Oi, {{primeiro_nome}}.

Voltando aqui rapidinho: a ideia não é vender nada agora, só entender se a {{empresa}} tem algum
projeto de sistema ou automação parado por falta de time ou de prazo.

Se tiver, consigo te mostrar em 20 minutos como faríamos. Se não for o momento, me avisa que eu não
insisto.

Aline
Binary XZ

--
Para não receber mais, responda "remover".
Binary XZ · {{endereco_empresa}}
```

---

## E-mail 3 · encerramento (dia 10, só para quem não respondeu)

Também como resposta na mesma conversa.

```
{{primeiro_nome}}, este é meu último e-mail sobre isso.

Se em algum momento a {{empresa}} precisar tirar um projeto de software do papel (aplicativo,
sistema interno ou automação), é só responder esta mensagem que eu retomo de onde paramos.

Obrigada pela atenção.

Aline
Binary XZ

--
Para não receber mais, responda "remover".
Binary XZ · {{endereco_empresa}}
```

---

## Variação para fintechs / financeiro (troque o 2º e o 3º parágrafo do e-mail 1)

```
Trabalhamos com o Fintech OS, uma base pronta para conta digital, carteira e meios de pagamento,
que encurta muito o caminho de quem quer lançar um produto financeiro próprio.

Se a {{empresa}} tem algo nessa linha no planejamento, faz sentido conversarmos 20 minutos? Você
escolhe o dia.
```

## Respostas rápidas (quando o lead responder)

- **"Quanto custa?"** — "Depende do escopo, mas para referência: projetos de automação/operação
  começam em R$ 14 mil, e o Fintech OS a partir de R$ 30 mil, com parcelamento mediante aprovação.
  Na conversa de 20 minutos o especialista te passa uma estimativa para o seu caso. Qual dia fica
  melhor para você?"
- **"Pode mandar mais informações?"** — responder com 3 linhas do que fazemos e repetir o convite.
- **"Não tenho interesse" / "remover"** — "Combinado, {{primeiro_nome}}, não vou mais te escrever.
  Obrigada!" e tirar da lista para sempre.
- **Interessado** — passar para a equipe confirmar o horário pelo WhatsApp (a Aline não confirma
  reunião por e-mail).

## Antes de disparar

1. Preencha `{{endereco_empresa}}` com o endereço real da Binary XZ.
2. Monte a planilha (modelo em `config/leads.example.csv`) e **verifique os e-mails** (MillionVerifier
   ou similar) antes de enviar: endereço que volta (bounce) derruba a caixa.
3. Mande o e-mail 1 para você mesmo (Gmail e Outlook) e veja se cai na caixa de entrada.
4. Quando o Zoho estiver conectado, esta mesma sequência vira o modelo de reserva do sistema, e a IA
   passa a escrever cada e-mail a partir do histórico e dos dados de cada lead.
