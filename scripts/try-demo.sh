#!/bin/sh
# Start a fresh disposable board without reading a checkout's Compose .env.
set -eu
cd "$(dirname "$0")/.."

FACTORY_DEMO_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
test "${#FACTORY_DEMO_PASSWORD}" -eq 48
export FACTORY_DEMO_PASSWORD

demo() {
  docker compose --env-file /dev/null -p code-factory-demo -f compose.demo.yaml "$@"
}

case "${1:-start}" in
  stop) demo down; exit ;;
  logs) demo logs --tail 40; exit ;;
  start) ;;
  *) echo "Usage: sh scripts/try-demo.sh [start|stop|logs]" >&2; exit 2 ;;
esac

port=${CODE_FACTORY_DEMO_PORT:-4321}
case "$port" in
  *[!0-9]*|0*|5432) echo "Choose a numerical demo port other than 5432." >&2; exit 2 ;;
esac
if [ "${#port}" -gt 5 ] || [ "$port" -gt 65535 ]; then
  echo "Choose a demo port between 1 and 65535." >&2
  exit 2
fi
echo "Building the demo and loading fictional tickets. The first build may take a few minutes."
demo up -d --build --force-recreate --wait --wait-timeout 240 || {
  echo "Check Docker and port ${CODE_FACTORY_DEMO_PORT:-4321}. For details run sh scripts/try-demo.sh logs." >&2
  exit 1
}
if ! curl -q --noproxy '*' -fsS --max-time 5 "http://127.0.0.1:${CODE_FACTORY_DEMO_PORT:-4321}/api/health" >/dev/null; then
  echo "The demo started but its local port is unreachable. Check Docker port forwarding." >&2
  exit 1
fi
demo logs --no-color --no-log-prefix board | awk '/^sign in: / {print; found=1} END {exit !found}'
echo "Open the private link above, then choose Tickets. Stop with sh scripts/try-demo.sh stop"
