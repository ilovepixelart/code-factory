#!/bin/sh
# The gate. The static checks run first as one && chain, so a red one stops the run; then pytest
# and the web checks run side by side, each writing its whole output to its own log, and the gate
# passes only when both exit 0 (each status is read from `wait`, never through a pipe).
# Python tests use a disposable PostgreSQL database, from the runner or the macOS keychain.
# Non-interactive dash cannot create process groups with set -m. Bash can,
# including when a CI runner starts the gate as sh without a terminal.
if [ -z "${BASH_VERSION:-}" ] && [ -x /bin/bash ]; then
  exec /bin/bash --posix -p "$0" "$@"
fi
set -eu
unset CDPATH
cd -P -- "$(dirname "$0")/.."

force=0
fast=0
base_ref=""
audit=0
secrets=0
diff_coverage=0
mutation=0
semgrep_rules=""
spec_receipt=""
part=""
shard=""
while [ "$#" -gt 0 ]; do
  case $1 in
    --force) force=1 ;;
    --fast) fast=1 ;;
    --audit) audit=1 ;;
    --secrets) secrets=1 ;;
    --diff-coverage) diff_coverage=1; export CODE_FACTORY_WEB_TEST_SCRIPT=test:coverage ;;
    --mutation) mutation=1 ;;
    --spec-lock)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "gate: --spec-lock needs an owner receipt file" >&2
        exit 2
      fi
      spec_receipt=$2
      shift
      ;;
    --semgrep)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "gate: --semgrep needs a local rules file" >&2
        exit 2
      fi
      semgrep_rules=$2
      shift
      ;;
    --part)
      case ${2:-} in
        static | backend-unit | backend-integration | backend-e2e | web | web-static | web-tests) part=$2 ;;
        *)
          echo "gate: --part takes static, backend-unit, backend-integration, backend-e2e, web, web-static or web-tests" >&2
          exit 2
          ;;
      esac
      shift
      ;;
    --shard)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "gate: --shard needs INDEX/COUNT, such as 1/2" >&2
        exit 2
      fi
      shard=$2
      shift
      ;;
    --base)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "gate: --base needs a Git ref" >&2
        exit 2
      fi
      base_ref=$2
      shift
      ;;
    *)
      echo "usage: sh scripts/gate.sh [--force] [--fast] [--part PART [--shard I/N]] [--base REF] [--secrets] [--audit]" >&2
      echo "       [--diff-coverage] [--semgrep FILE] [--spec-lock FILE] [--mutation]" >&2
      exit 2
      ;;
  esac
  shift
done

delta() {
  if [ -n "$base_ref" ]; then
    uv run --no-sync python scripts/gate_delta.py "$1" --base "$base_ref"
  else
    uv run --no-sync python scripts/gate_delta.py "$1"
  fi
}

timed() {
  phase=$1
  shift
  began=$(date +%s)
  echo "gate: $phase starts"
  if "$@"; then
    echo "gate: $phase passed in $(($(date +%s) - began))s"
  else
    status=$?
    echo "gate: $phase failed (exit $status)"
    return "$status"
  fi
}

advisory() {
  phase=$1
  shift
  began=$(date +%s)
  echo "gate: $phase starts"
  if "$@"; then
    echo "gate: $phase passed in $(($(date +%s) - began))s"
  else
    echo "gate: warning: $phase exited $?; see the scanner output above"
  fi
}

KEYCHAIN_ACCOUNT=code_factory
KEYCHAIN_SERVICE=code-factory-postgres
TEST_DATABASE=${CODE_FACTORY_TEST_DATABASE:-code_factory_test}
# The name goes into a URL: plain lowercase words only, so no query or host can ride along.
# The letters are spelled out so the locale cannot widen a range.
case $TEST_DATABASE in
  "" | _test | *[!abcdefghijklmnopqrstuvwxyz0123456789_]*) invalid_test_database=1 ;;
  *_test) invalid_test_database=0 ;;
  *) invalid_test_database=1 ;;
esac
if [ "$invalid_test_database" = 1 ]; then
  echo "gate: CODE_FACTORY_TEST_DATABASE must match [a-z0-9_]+_test (lowercase letters, digits and underscores, ending in _test)" >&2
  exit 1
fi

runner_database_url=${CODE_FACTORY_GATE_DATABASE_URL:-}
unset CODE_FACTORY_GATE_DATABASE_URL CODE_FACTORY_DATABASE_URL

prepare_database() {
  if [ -n "$runner_database_url" ]; then
    CODE_FACTORY_GATE_DATABASE_URL=$runner_database_url PYTHONPATH=tests/support uv run --no-sync python -c '
import os
from database_guard import UnsafeDatabaseError, assert_test_database

try:
    assert_test_database(os.environ["CODE_FACTORY_GATE_DATABASE_URL"])
except UnsafeDatabaseError as error:
    raise SystemExit(str(error)) from None
' || return 1
    CODE_FACTORY_DATABASE_URL=$runner_database_url
  else
    PASSWORD=$(security find-generic-password -a "$KEYCHAIN_ACCOUNT" -s "$KEYCHAIN_SERVICE" -w 2>/dev/null) || {
      echo "gate: no keychain entry (account $KEYCHAIN_ACCOUNT, service $KEYCHAIN_SERVICE); see README.md" >&2
      return 1
    }
    CODE_FACTORY_DATABASE_URL="postgresql+asyncpg://$KEYCHAIN_ACCOUNT:$PASSWORD@127.0.0.1:5432/$TEST_DATABASE"
  fi
  export CODE_FACTORY_DATABASE_URL

  # The gate names the database, so it names the schema too: a local .env.local written for the
  # board's own database would otherwise point this check at a schema the test database lacks.
  CODE_FACTORY_DB_SCHEMA=public uv run --no-sync --quiet code-factory db check >/dev/null 2>&1 ||
    CODE_FACTORY_DB_SCHEMA=public uv run --no-sync --quiet code-factory db upgrade >/dev/null 2>&1 || {
    echo "gate: could not read or migrate the test database; check the runner's database settings" >&2
    return 1
  }
}

# The old name must appear in no commit message (tests/unit/test_no_old_name.py covers files).
# Words are assembled so this script does not match itself.
OLD_NAME="whole""cycle"
OLD_ABBREVIATION="W""C"
no_old_name_in_commits() {
  if git rev-parse --verify --quiet HEAD >/dev/null; then
    ! git log --format=%B | grep -iE "$OLD_NAME|whole[-_ ]cycle" >/dev/null &&
    ! git log --format=%B | grep -E "(^|[^[:alnum:]_])($OLD_ABBREVIATION([^[:alnum:]_]|\$)|$(echo $OLD_ABBREVIATION | tr A-Z a-z)-)" >/dev/null
  fi
}

web_install() {
  command -v pnpm >/dev/null 2>&1 || {
    echo "gate: pnpm is not on PATH; install Node 26 and pnpm (see README.md) and retry" >&2
    return 1
  }
  if [ "${CODE_FACTORY_OFFLINE:-}" = 1 ]; then
    pnpm --dir web install --frozen-lockfile --offline
  else
    pnpm --dir web install --frozen-lockfile
  fi
}

# The database URL holds the password, and none of the web steps reads it.
web_checks() (
  unset CODE_FACTORY_DATABASE_URL
  timed web-install web_install || exit $?
  if [ "$part" != web-tests ]; then
    timed web-lint pnpm --dir web lint &&
    timed web-typecheck pnpm --dir web typecheck &&
    timed web-format pnpm --dir web format:check &&
    timed web-unused pnpm --dir web unused || exit $?
  fi
  if [ "$part" != web-static ]; then
    timed web-test pnpm --dir web run "${CODE_FACTORY_WEB_TEST_SCRIPT:-test}" --maxWorkers="$WEB_TEST_WORKERS" || exit $?
  fi
)
# The build empties and rewrites the directory the app serves, which pytest reads while it builds
# its app, so it runs after pytest has finished.
web_build() (
  unset CODE_FACTORY_DATABASE_URL
  pnpm --dir web build
)

# Each pytest worker migrates a schema of its own inside the one test database (tests/conftest.py).
# Match CI's connection budget. Browser boards and other gates share the same PostgreSQL
# server, so lower these overrides further when running those suites concurrently.
PYTEST_WORKERS=${CODE_FACTORY_TEST_WORKERS:-3}
FAST_PYTEST_WORKERS=${CODE_FACTORY_FAST_TEST_WORKERS:-$PYTEST_WORKERS}
# vitest otherwise starts a worker per core in every gate that runs at once.
WEB_TEST_WORKERS=${CODE_FACTORY_WEB_TEST_WORKERS:-2}

# Waiting on an explicit child lets a signal sent only to the gate interrupt
# preparation. Reap that child before the EXIT trap removes its interpreter.
# Shell kill builtins differ in how they parse a negative process group.
send_signal() {
  kill "-$1" -- "$2" 2>/dev/null || kill "-$1" "$2" 2>/dev/null
}
prepare_pid=""
launching=0
stop_prepare() {
  trap '' HUP INT TERM
  if [ "$launching" = 1 ]; then preserve_scratch=1; fi
  if [ -n "$prepare_pid" ]; then
    target=$prepare_pid
    if send_signal 0 "-$prepare_pid"; then
      target=-$prepare_pid
    else
      # Without a distinct group the tool may have descendants we cannot verify.
      preserve_scratch=1
    fi
    send_signal TERM "$target" || true
    tries=0
    while send_signal 0 "$target" && [ "$tries" -lt 20 ]; do
      sleep 0.1
      tries=$((tries + 1))
    done
    if send_signal 0 "$target"; then
      send_signal KILL "$target" || true
      preserve_scratch=1
    else
      wait "$prepare_pid" 2>/dev/null || true
    fi
  fi
  exit 130
}
prepare_uv() {
  launching=1
  if command -v setsid >/dev/null 2>&1; then
    setsid uv "$@" &
  else
    set -m 2>/dev/null || true
    uv "$@" &
  fi
  prepare_pid=$!
  launching=0
  result=0
  wait "$prepare_pid" || result=$?
  prepare_pid=""
  return "$result"
}
prepare() {
  prepare_uv lock --check && prepare_uv sync --locked && no_old_name_in_commits
}
static_checks() {
  uv run --no-sync ruff format --check . &&
    uv run --no-sync ruff check . &&
    uv run --no-sync ty check &&
    uv run --no-sync lint-imports
}

affected_python() {
  # A module suite can keep several workers busy. Individual files avoid the worker startup cost.
  for target in "$@"; do
    case $target in
      *.py) ;;
      *) uv run --no-sync pytest --no-cov -n "$FAST_PYTEST_WORKERS" --dist worksteal "$@"; return $? ;;
    esac
  done
  uv run --no-sync pytest --no-cov "$@"
}

# Only a complete pass for the same checkout and toolchain can be reused.
# Forced runs and CI never reuse results. A fast pass cannot satisfy a full gate.
cache_key() {
  # Fingerprint the toolchain and caller PATH without this invocation's random directory.
  uv run --no-sync env -u VIRTUAL_ENV -u UV_PROJECT_ENVIRONMENT "PATH=$PATH" \
    "$UV_PROJECT_ENVIRONMENT/bin/python" scripts/gate_cache.py "$base"
}

cache_probe() {
  key=""
  if [ "$force" = 0 ] && [ -z "${CI:-}" ] && [ -z "$runner_database_url" ] && [ "$diff_coverage" = 0 ] && [ "$mutation" = 0 ]; then
    key=$(cache_key)
    if [ -n "$key" ] && [ -f "$CACHE_FILE" ] && [ "$(cat "$CACHE_FILE")" = "$key" ]; then
      if [ "$1" = fast ] || [ -f src/code_factory/platform/web/dist/index.html ]; then
        echo "gate: this tree and toolchain have already passed ($1)"
        exit 0
      fi
    fi
  fi
}

cache_save() {
  if [ -n "$key" ] && [ "$(cache_key)" = "$key" ]; then
    mkdir -p .pytest_cache
    temporary=$(mktemp .pytest_cache/code-factory-gate.XXXXXX)
    printf '%s\n' "$key" >"$temporary"
    mv -f "$temporary" "$CACHE_FILE"
  fi
}

# uv sync can replace an existing environment even offline. Never sync the caller's
# interpreter, the checkout's .venv or another gate's workspace.
temp_root=$(cd -P -- "${TMPDIR:-/tmp}" && pwd -P)
# Compare directory identity so aliases, relative targets and case-insensitive
# paths cannot put scratch files under an existing environment.
check_scratch_root() {
  ancestor=$1
  while :; do
    if [ -f "$ancestor/pyvenv.cfg" ] || [ -d "$ancestor/conda-meta" ]; then
      echo "gate: choose a TMPDIR outside Python environments" >&2
      return 1
    fi
    for target in .venv "${UV_PROJECT_ENVIRONMENT:-}" "${VIRTUAL_ENV:-}" "${CONDA_PREFIX:-}"; do
      if [ -n "$target" ] && [ "$ancestor" -ef "$target" ]; then
        echo "gate: TMPDIR is inside a protected environment" >&2
        return 1
      fi
    done
    [ "$ancestor" != / ] || break
    ancestor=${ancestor%/*}
    ancestor=${ancestor:-/}
  done
}
check_scratch_root "$temp_root"
export TMPDIR="$temp_root"
LOG_DIR=$(mktemp -d "$temp_root/code-factory-gate.XXXXXX")
readonly LOG_DIR
preserve_scratch=0
cleanup_scratch() {
  if [ "$preserve_scratch" = 1 ]; then
    echo "gate: could not confirm worker shutdown; retained $LOG_DIR" >&2
  else
    rm -rf "$LOG_DIR"
  fi
}
trap cleanup_scratch EXIT
trap stop_prepare HUP INT TERM
unset VIRTUAL_ENV CONDA_PREFIX UV_ACTIVE
export UV_PROJECT_ENVIRONMENT="$LOG_DIR/venv"

timed prepare prepare
base=$(delta base)
base_ref=$base
# A part other than `static` runs only its own suite; the checks against the base are static's.
branch_checks=0
[ -n "$part" ] && [ "$part" != static ] || branch_checks=1
[ "$branch_checks" = 0 ] || timed test-delta delta review
if [ "$branch_checks" = 1 ] && [ -n "$spec_receipt" ]; then
  (unset CODE_FACTORY_DATABASE_URL; timed spec-lock uv run --no-sync python scripts/gate_spec_lock.py verify "$spec_receipt")
fi
if [ "$branch_checks" = 0 ]; then
  :
elif [ "$secrets" = 1 ] || command -v gitleaks >/dev/null 2>&1; then
  (unset CODE_FACTORY_DATABASE_URL; timed secrets uv run --no-sync python scripts/gate_scan.py gitleaks "$base")
else
  echo "gate: Gitleaks is unavailable. Use --secrets to require the scan."
fi
if [ "$branch_checks" = 1 ] && [ "$audit" = 1 ]; then
  (unset CODE_FACTORY_DATABASE_URL; timed audit sh scripts/audit.sh --changed --base "$base")
fi
if [ "$branch_checks" = 1 ] && [ -n "$semgrep_rules" ]; then
  (unset CODE_FACTORY_DATABASE_URL; advisory semgrep uv run --no-sync python scripts/gate_scan.py semgrep "$base" --config "$semgrep_rules")
fi

if [ "$fast" = 1 ] && [ "$diff_coverage" = 0 ] && [ "$mutation" = 0 ]; then
  selected=$(delta affected)
  if [ "$selected" != full ]; then
    CACHE_FILE=.pytest_cache/code-factory-fast-pass
    cache_probe fast
    set -f
    tests=$(printf '%s\n' "$selected" | sed -n 's/^python //p')
    if [ -n "$tests" ]; then
      for target in $tests; do
        case $target in
          tests/unit/*) ;;
          *) timed database prepare_database; break ;;
        esac
      done
      timed affected-python affected_python $tests
    fi
    if printf '%s\n' "$selected" | grep -Eq '^(vue|components)$'; then
      unset CODE_FACTORY_DATABASE_URL
      timed web-install web_install
      if printf '%s\n' "$selected" | grep -qx vue; then
        timed affected-web pnpm --dir web exec vitest run --project unit --maxWorkers="$WEB_TEST_WORKERS"
      fi
      if printf '%s\n' "$selected" | grep -qx components; then
        timed affected-components pnpm --dir web exec vitest run --project component --changed "$base" --passWithNoTests --maxWorkers="$WEB_TEST_WORKERS"
      fi
    fi
    if [ -z "$selected" ]; then
      echo "gate: no affected test suites"
    else
      cache_save
    fi
    exit 0
  fi
  echo "gate: shared inputs changed, running the full gate"
fi

# One part of the gate, as a CI job runs it beside the others. Each pytest part checks no coverage
# floor: the parts' coverage files are combined and the floor is checked once, over all of them.
# With --shard a part runs only its share of the folder's test files (scripts/gate_shard.py).
part_tests() {
  if [ -z "$shard" ]; then
    uv run --no-sync pytest -n "$PYTEST_WORKERS" --dist worksteal --cov-fail-under=0 "$1"
    return
  fi
  export CODE_FACTORY_GATE_PROGRESS=1
  files=$(uv run --no-sync python scripts/gate_shard.py "$1" "$shard") || return 2
  if [ -z "$files" ]; then
    echo "gate: no test files assigned to shard $shard of $1"
    # CI combines one branch-coverage artifact per shard, including empty shards.
    if [ -n "${COVERAGE_FILE:-}" ]; then
      uv run --no-sync python -c '
from coverage import Coverage
coverage = Coverage()
coverage.erase()
coverage.get_data().add_arcs({})
coverage.save()
' || return 1
    fi
    return 0
  fi
  set -f
  # shellcheck disable=SC2086  # one test file path per word; paths hold no spaces
  uv run --no-sync pytest -n "$PYTEST_WORKERS" --dist worksteal --cov-fail-under=0 $files
}
case $part in
  "") ;;
  static) timed static static_checks; exit 0 ;;
  backend-unit) (unset CODE_FACTORY_DATABASE_URL; timed backend-unit part_tests tests/unit); exit 0 ;;
  backend-integration | backend-e2e)
    timed database prepare_database
    timed "$part" part_tests "tests/${part#backend-}"
    exit 0
    ;;
  web | web-static | web-tests)
    timed web web_checks
    if [ "$part" != web-static ]; then timed build web_build; fi
    exit 0
    ;;
esac

CACHE_FILE=.pytest_cache/code-factory-gate-pass
cache_probe full

timed database prepare_database
timed static static_checks

pytest_pid=""
web_pid=""
# Job control gives each background job a process group of its own, so a signal stops pytest, its
# workers, pnpm and its children together (a plain kill would stop only the first process of each).
set -m 2>/dev/null || true
# SIGINT first: pytest then runs its fixture teardown, which drops the schemas its workers built.
# Whatever is still running after the grace period gets SIGTERM.
GRACE_SECONDS=30
signal_jobs() {
  for pid in "$pytest_pid" "$web_pid"; do
    [ -n "$pid" ] || continue
    if ! send_signal "$1" "-$pid" && kill -0 "$pid" 2>/dev/null; then
      # Non-interactive shells may not create a process group. A direct
      # child's exit alone does not prove its descendants have stopped.
      preserve_scratch=1
      kill "-$1" "$pid" 2>/dev/null || true
    fi
  done
}
any_job_alive() {
  for pid in "$pytest_pid" "$web_pid"; do
    [ -n "$pid" ] || continue
    if send_signal 0 "-$pid" || kill -0 "$pid" 2>/dev/null; then
      return 0
    fi
  done
  return 1
}
allow_shutdown() {
  waited=0
  while any_job_alive && [ "$waited" -lt "$1" ]; do
    sleep 1
    waited=$((waited + 1))
  done
}
stop_jobs() {
  trap '' HUP INT TERM
  if [ "$launching" = 1 ]; then preserve_scratch=1; fi
  signal_jobs INT
  allow_shutdown "$GRACE_SECONDS"
  signal_jobs TERM
  allow_shutdown 5
  signal_jobs KILL
  allow_shutdown 2
  if any_job_alive; then
    preserve_scratch=1
    return
  fi
  for pid in "$pytest_pid" "$web_pid"; do
    [ -z "$pid" ] || wait "$pid" 2>/dev/null || true
  done
}
trap 'stop_jobs; exit 130' HUP INT TERM

# A step that passed shows the end of its log (the summary); one that failed shows all of it.
report() {
  if [ "$2" = 0 ]; then
    echo "gate: $1 passed"
    if [ "$1" = web ]; then
      sed -n '/^gate: web-.* passed in [0-9][0-9]*s$/p' "$LOG_DIR/web.log"
    fi
    tail -n 4 "$LOG_DIR/$1.log"
  else
    echo "gate: $1 FAILED (exit $2), full output:" >&2
    cat "$LOG_DIR/$1.log" >&2
  fi
}

# worksteal: an idle worker takes queued tests from a busy one, so a slow file never ends alone.
# Stream failure identifiers on stderr as soon as the controller receives them.
launching=1
CODE_FACTORY_GATE_PROGRESS=1 timed pytest uv run --no-sync pytest -n "$PYTEST_WORKERS" --dist worksteal >"$LOG_DIR/pytest.log" &
pytest_pid=$!
launching=0
run_web() {
  timed web web_checks >"$LOG_DIR/web.log" 2>&1 || {
    code=$?
    report web "$code"
    return "$code"
  }
  report web 0
}
launching=1
run_web &
web_pid=$!
launching=0

pytest_status=0
web_status=0
wait "$pytest_pid" || pytest_status=$?
pytest_pid=""
wait "$web_pid" || web_status=$?
web_pid=""
build_status=0
if [ "$pytest_status" = 0 ] && [ "$web_status" = 0 ]; then
  launching=1
  timed build web_build >"$LOG_DIR/build.log" 2>&1 &
  web_pid=$!
  launching=0
  wait "$web_pid" || build_status=$?
  web_pid=""
fi

report pytest "$pytest_status"
[ ! -f "$LOG_DIR/build.log" ] || report build "$build_status"
[ "$pytest_status" = 0 ] && [ "$web_status" = 0 ] && [ "$build_status" = 0 ] || exit 1
if [ "$diff_coverage" = 1 ]; then
  uv run --no-sync coverage json --fail-under=0 -o "$LOG_DIR/python-coverage.json"
  timed diff-coverage uv run --no-sync python scripts/gate_coverage.py \
    "$base" "$LOG_DIR/python-coverage.json" web/coverage/lcov.info
fi
if [ "$mutation" = 1 ]; then
  advisory mutation uv run --no-sync python scripts/gate_mutation.py "$base"
fi
cache_save
