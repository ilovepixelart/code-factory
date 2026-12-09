#!/bin/sh
set -eu
cd "$(dirname "$0")"
project=cf-team-test-$$
dc() { docker compose -p "$project" "$@"; }
trap 'dc down --volumes --remove-orphans --rmi local >/dev/null' EXIT
board() {
  dc exec -d "$1" sh -c 'exec code-factory serve --no-open > /data/serve.log 2>&1'
  dc exec -T "$1" python -c '
import time, httpx
for _ in range(60):
    try:
        if httpx.get("http://127.0.0.1:4000/api/ready").is_success: break
    except httpx.TransportError: pass
    time.sleep(0.5)
else: raise RuntimeError("server unavailable")' || { dc exec -T "$1" tail -30 /data/serve.log; return 1; }
}
fixture() { dc exec -T "$1" python /fixture.py "$2"; }
dc up -d --build
dc exec -T alice code-factory db upgrade
for host in alice bob; do
  dc exec -T "$host" git init -q "/tmp/$host/trial"
  dc exec -T "$host" code-factory track "/tmp/$host/trial"
done
board alice
sleep 3
fixture alice seed
sleep 3
alice_view=$(fixture alice browse)
echo "Alice ticket: $alice_view"
test "$alice_view" = "run visible=True, preview running=True"
before=$(fixture alice snapshot)
echo "Alice control: $before"
test "$before" = "(None, 'pending', True)"
board bob
sleep 3
echo "After Bob started: $(fixture bob snapshot)"
bob_view=$(fixture bob browse)
echo "Bob ticket: $bob_view"
sleep 32
after=$(fixture bob snapshot)
echo "After Bob browsed and housekeeping ran: $after"
fixture alice alive
echo "Alice's run and preview processes are still live."
# Suspend only the owner board; its run, preview and database remain available.
owner_pid=$(dc exec -T alice pgrep -fo '^/opt/factory/bin/python.*code-factory serve')
dc exec -T alice kill -STOP "$owner_pid"
set -- $(fixture alice prepare-stop)
stop_pid=$1
code=$(dc exec -T bob python /fixture.py stop "$stop_pid" "$2")
dc exec -T alice kill -0 "$stop_pid"
echo "Owner paused; remote stop recorded exit: $code"
test "$code" = None
dc exec -T alice kill -CONT "$owner_pid"
dc exec -T db sh -ec '
for i in $(seq 1 30); do
  code=$(psql -U postgres -Atc "select exit_code from runs where ticket_id=2")
  [ "$code" != -15 ] || exit 0
  sleep 1
done
exit 1'
echo "Owner resumed and acknowledged stop."
test "$before" = "$after" && test "$bob_view" = "$alice_view"
