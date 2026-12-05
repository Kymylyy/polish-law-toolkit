#!/usr/bin/env bash
# Uruchamia interfejs: tworzy .venv i instaluje zależności, jeśli ich brak,
# sprawdza PostgreSQL, a potem startuje serwer (domyślnie http://127.0.0.1:8000).
# Użycie: ./uruchom.sh [--port 8010] [--host 0.0.0.0]
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x .venv/bin/python ]; then
  echo "Tworzę .venv…"
  python3 -m venv .venv
fi
if ! .venv/bin/python -c "import dotenv, fastapi, psycopg" 2>/dev/null; then
  echo "Instaluję zależności z requirements.txt…"
  .venv/bin/python -m pip install -r requirements.txt
fi
if command -v pg_isready >/dev/null && ! pg_isready -q -h 127.0.0.1 -p 5432; then
  echo "Uwaga: PostgreSQL nie odpowiada na 127.0.0.1:5432 — uruchom go przed serwerem." >&2
fi

exec .venv/bin/python -m polish_law_toolkit serve "$@"
