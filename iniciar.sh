#!/usr/bin/env bash
# Inicia o Resolvedor de Atividades (Linux/Mac). Uso: ./iniciar.sh
cd "$(dirname "$0")" || exit 1
for PY in python3.12 python3.13 python3.11 python3.10 python3 python; do
  if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "import sys; sys.exit(0 if sys.version_info>=(3,9) else 1)" 2>/dev/null; then
    exec "$PY" launcher.py
  fi
done
echo
echo "Python 3.9 ou mais novo não foi encontrado."
echo "  Ubuntu/Debian: sudo apt install python3 python3-venv python3-pip"
echo "  Mac: instale em https://www.python.org/downloads/ (ou: brew install python)"
exit 1
