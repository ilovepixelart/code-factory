#!/usr/bin/env bash
# Exercise an actual frontend checkout alongside a running board in the disposable CI distro.
set -euo pipefail
pid=$(cat /runner-tmp/board.pid)
memory_kib=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
if (( memory_kib > 8 * 1024 * 1024 || memory_kib < 7 * 1024 * 1024 )); then
    echo "Expected an 8 GiB WSL guest, found $memory_kib KiB"
    exit 1
fi

oom_count() { awk '$1 == "oom_kill" {print $2}' /proc/vmstat; }
sample() {
    awk '/^(VmRSS|VmHWM):/ {print "board", $0}' "/proc/$pid/status"
    awk '/^(MemAvailable|SwapFree):/ {print "guest", $0}' /proc/meminfo
}

echo "WSL guest total $memory_kib KiB"
before=$(oom_count)
sample
# The runner starts without web dependencies. Use the same commands as local startup.
(
    pnpm --dir web install --frozen-lockfile
    pnpm --dir web build
) &
build=$!
while kill -0 "$build" 2>/dev/null; do
    sample
    curl -q --silent --show-error --fail --max-time 10 http://127.0.0.1:4321/api/health >/dev/null
    sleep 3
done
wait "$build"
sample
after=$(oom_count)
echo "WSL OOM kills during frontend workload: $((after - before))"
test "$after" = "$before"
