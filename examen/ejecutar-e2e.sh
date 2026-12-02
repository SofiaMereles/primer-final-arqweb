#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export COMPOSE_PROJECT_NAME="examen-${GITHUB_RUN_ID:-local}-$$"
export EXAMEN_RUNTIME="$PWD/resultados/$COMPOSE_PROJECT_NAME"
mkdir -p "$EXAMEN_RUNTIME"
compose=(docker compose -f examen/compose.yml)
cleanup() {
    status=$?
    trap - EXIT
    "${compose[@]}" logs --no-color > "$EXAMEN_RUNTIME/compose.log" 2>&1 || true
    "${compose[@]}" down -v --remove-orphans || true
    bash examen/verificar.sh || true
    exit "$status"
}
trap cleanup EXIT
rm -f resultados/e2e.xml
openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 2 \
    -keyout "$EXAMEN_RUNTIME/gateway.key" -out "$EXAMEN_RUNTIME/gateway.crt" \
    -subj /CN=localhost -addext 'subjectAltName=DNS:localhost' > /dev/null 2>&1
sed -e 's/192\.168\.145\.130:8081/search:8000/' \
    -e 's/192\.168\.145\.130:8085/bridge:8000/' \
    cna/deploy/b5-gateway/cna-api.conf > "$EXAMEN_RUNTIME/gateway.conf"
"${compose[@]}" up --build -d
export EXAMEN_GATEWAY_PORT=$("${compose[@]}" port gateway 443 | sed 's/.*://')
export EXAMEN_FIXTURE_PORT=$("${compose[@]}" port fixture 8000 | sed 's/.*://')
"${PYTHON:-python3}" -m pytest -q --junitxml=resultados/e2e.xml examen/tests/test_compose_e2e.py
