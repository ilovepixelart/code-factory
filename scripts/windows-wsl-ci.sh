#!/usr/bin/env bash
# Runs only inside the ephemeral Ubuntu distribution in the Windows CI job.
set -eu
cd /opt/factory
export PATH="/opt/factory-tools/bin:$PATH"
export CODE_FACTORY_DATABASE_URL=postgresql+asyncpg://pilot:pilot@127.0.0.1:5432/pilot_test
if [ "${1:-}" = serve ]; then
    export CODE_FACTORY_PORT=4321
    echo "$$" > /runner-tmp/board.pid
    exec .venv/bin/code-factory serve
fi

if [ "${1:-}" = workload ]; then
    exec bash scripts/windows-wsl-memory.sh
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y --no-install-recommends git python3-venv postgresql libsecret-tools dbus-x11 gnome-keyring bubblewrap socat ripgrep gh libatomic1 curl ca-certificates xz-utils
install -d -m 755 /opt/factory-tools
node_dist=node-v26.13.1-linux-x64
(
    cd /tmp
    curl --fail --silent --show-error --remote-name "https://nodejs.org/dist/v26.13.1/$node_dist.tar.xz"
    curl --fail --silent --show-error https://nodejs.org/dist/v26.13.1/SHASUMS256.txt |
        awk -v name="$node_dist.tar.xz" '$2 == name' | sha256sum --check --strict -
    tar -xJf "$node_dist.tar.xz" --directory=/opt/factory-tools --strip-components=1 --no-same-owner --no-same-permissions
)
node --version
npm install --global --prefix /opt/factory-tools @anthropic-ai/sandbox-runtime@0.0.83 pnpm@12.14.0
useradd -m -s /bin/bash factory
XDG_RUNTIME_DIR="/run/user/$(id -u factory)"
export XDG_RUNTIME_DIR
install -d -m 700 -o factory -g factory "$XDG_RUNTIME_DIR"
chown -R factory:factory /opt/factory
service postgresql start
runuser -u postgres -- createuser pilot
runuser -u postgres -- psql -c "ALTER ROLE pilot WITH PASSWORD 'pilot'"
runuser -u postgres -- createdb -O pilot pilot_test
runuser -u factory -- python3 -m venv /home/factory/bootstrap
runuser -u factory -- /home/factory/bootstrap/bin/pip install uv==0.13.9
runuser -u factory -- /home/factory/bootstrap/bin/uv sync --frozen
runuser -u factory -- dbus-run-session -- bash -ec '
    eval "$(printf ci-password | gnome-keyring-daemon --unlock --components=secrets)"
    printf trial | secret-tool store --label=pilot probe factory
    test "$(secret-tool lookup probe factory)" = trial
    secret-tool clear probe factory
'
runuser -u factory -- srt --version
install -d -m 700 -o factory -g factory /runner-tmp
export TMPDIR=/runner-tmp
runuser -u factory -- .venv/bin/python scripts/probe_registries.py || echo "Registry probe unavailable"
runuser -u factory -- .venv/bin/pytest -o addopts= -q tests/integration/runs/test_run_launching.py tests/integration/git/test_ticket_promotion.py tests/integration/git/test_git_names.py tests/integration/checks/test_checks_composed.py tests/integration/checks/test_private_pnpm.py
runuser -u factory -- .venv/bin/pytest -o addopts= -q tests/e2e/platform/test_shared_factory_dispatch.py
runuser -u factory -- .venv/bin/pytest -o addopts= -q tests/e2e/platform/test_frontend_pilot.py
runuser -u factory -- .venv/bin/pytest -o addopts= -q \
    tests/e2e/platform/test_review_merge.py::test_complete_spec_merges_checked_head_without_owner
runuser -u factory -- .venv/bin/alembic upgrade head
