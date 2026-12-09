#!/bin/sh
set -eu
cd "$(dirname "$0")"
project=cf-team-test-$$
dc() { docker compose -p "$project" "$@"; }
trap 'dc down --volumes --remove-orphans --rmi local >/dev/null' EXIT
board() {
  dc exec -d "$1" code-factory serve --no-open
  dc exec -T "$1" python -c '
import time, httpx
for _ in range(60):
    try:
        if httpx.get("http://127.0.0.1:4000/api/ready").is_success: break
    except httpx.TransportError: pass
    time.sleep(0.5)
else: raise RuntimeError("server unavailable")'
}
fixture() { dc exec -T "$1" python /fixture.py "$2"; }
dc up -d --build
dc exec -T alice code-factory db upgrade
for host in alice bob; do dc exec -T "$host" git init -q "/tmp/$host/trial"; done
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
set -- $(fixture alice prepare-stop)
stop_pid=$1
code=$(dc exec -T bob python /fixture.py stop "$stop_pid" "$2")
if dc exec -T alice kill -0 "$stop_pid"; then
  echo "Remote stop returned success; Alice process alive; recorded exit code: $code"
  test "$code" = None
fi
test "$before" = "$after" && test "$bob_view" = "$alice_view"
