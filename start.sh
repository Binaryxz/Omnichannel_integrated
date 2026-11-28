#!/usr/bin/env bash
# Prepara o ambiente e mostra o estado do plugin. Usado pela rotina "start" (ver CLAUDE.md).
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q --disable-pip-version-check -e '.[dev]'

[ -f .env ] || { cp .env.example .env; echo "Criei .env a partir do exemplo: preencha os tokens."; }
[ -f config/profiles.yaml ] || { cp config/profiles.example.yaml config/profiles.yaml; echo "Criei config/profiles.yaml."; }

echo "== Testes"
.venv/bin/pytest -q -p no:warnings

echo "== Configuração"
.venv/bin/omnichannel check || echo "(o check apontou pendências acima)"

echo "== WhatsApp (Meta)"
.venv/bin/omnichannel whatsapp || echo "(pendências acima)"

echo "== E-mail"
.venv/bin/omnichannel email check || echo "(pendências do e-mail acima)"

echo "== Fila"
.venv/bin/omnichannel fila --limite 10 || true
