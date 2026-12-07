#!/usr/bin/env bash
# Exercise first-run safeguards in temporary files, without installing or migrating.
set -Eeuo pipefail
TEST_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
source "$TEST_ROOT/scripts/first-install.sh"
FIXTURE=$(mktemp -d "${TMPDIR:-/tmp}/marketplace-installer-test.XXXXXX")
trap 'rm -rf -- "$FIXTURE"' EXIT
mkdir -p "$FIXTURE/server"
ln -s "$TEST_ROOT/server/.venv" "$FIXTURE/server/.venv"
PROJECT_ROOT=$FIXTURE
PREPARE_SETUP=false
cd "$FIXTURE/server"
# Isolate test configuration from whichever application environment launched the suite.
unset ENV DB_HOST DB_PORT DB_NAME DB_USER DB_PASSWORD ENCRYPTION_KEY DOTENV_DISABLED
unset PYTHON_DOTENV_DISABLED

# All resets of this disposable installation use the same test key.
fixture_key=$("$TEST_ROOT/server/.venv/bin/python" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')

valid_environment() {
    # Use synthetic credentials containing shell syntax to prove dotenv is never executed.
    cat >.env <<'ENVIRONMENT'
ENV=DEVELOPMENT
DB_HOST=127.0.0.1
DB_PORT=5432
DB_NAME=installer_test
DB_USER=installer
DB_PASSWORD='$(touch should-not-exist)'
ENVIRONMENT
    printf 'ENCRYPTION_KEY=%s\n' "$fixture_key" >>.env
    chmod 600 .env
}

expect_failure() {
    # Assert the user-facing recovery message as well as the unsuccessful exit status.
    local expected=$1
    shift
    if ("$@") >"$FIXTURE/output" 2>&1; then
        printf 'FAIL: expected failure containing %s\n' "$expected" >&2
        exit 1
    fi
    if ! grep -Fq -- "$expected" "$FIXTURE/output"; then
        cat "$FIXTURE/output" >&2
        exit 1
    fi
    printf 'PASS: %s\n' "$expected"
}

# Existing secrets must survive successful validation byte for byte.
valid_environment
cp .env "$FIXTURE/original"
configure_environment
cmp .env "$FIXTURE/original"
test ! -e should-not-exist
printf 'PASS: preserves secrets and treats dotenv as data\n'

# A minimal configuration and blank optional slots use the same local defaults as the API.
sed '/^ENV=/d; /^DB_HOST=/d; /^DB_PORT=/d' "$FIXTURE/original" >.env
configure_environment
env ENV=DEVELOPMENT DB_HOST=127.0.0.1 DB_PORT=5432 \
    bash -c 'source "$1"; PROJECT_ROOT=$2; PREPARE_SETUP=false; configure_environment' \
    bash "$TEST_ROOT/scripts/first-install.sh" "$FIXTURE"
printf 'ENV=  \nDB_HOST=\nDB_PORT=  \n' >>.env
configure_environment
valid_environment

# Unsafe or incomplete installations must stop before migration or startup.
expect_failure 'Conflicting shell overrides: DB_NAME' env DB_NAME=other \
    bash -c 'source "$1"; PROJECT_ROOT=$2; PREPARE_SETUP=false; configure_environment' \
    bash "$TEST_ROOT/scripts/first-install.sh" "$FIXTURE"
expect_failure 'Unset DOTENV_DISABLED' env DOTENV_DISABLED=1 \
    bash -c 'source "$1"; PROJECT_ROOT=$2; PREPARE_SETUP=false; configure_environment' \
    bash "$TEST_ROOT/scripts/first-install.sh" "$FIXTURE"
expect_failure 'Unset PYTHON_DOTENV_DISABLED' env PYTHON_DOTENV_DISABLED=1 \
    bash -c 'source "$1"; PROJECT_ROOT=$2; PREPARE_SETUP=false; configure_environment' \
    bash "$TEST_ROOT/scripts/first-install.sh" "$FIXTURE"
sed 's/DEVELOPMENT/PRODUCTION/' "$FIXTURE/original" >.env
expect_failure 'requires ENV=DEVELOPMENT' configure_environment
sed 's/127.0.0.1/remote.example/' "$FIXTURE/original" >.env
expect_failure 'Use a local PostgreSQL database' configure_environment
sed 's/DB_PORT=5432/DB_PORT=invalid/' "$FIXTURE/original" >.env
expect_failure 'Invalid DB_PORT or ENCRYPTION_KEY' configure_environment
sed 's/ENCRYPTION_KEY=.*/ENCRYPTION_KEY=invalid/' "$FIXTURE/original" >.env
expect_failure 'Invalid DB_PORT or ENCRYPTION_KEY' configure_environment
sed 's/DB_USER=installer/DB_USER=your_database_user/' "$FIXTURE/original" >.env
expect_failure 'Set DB_USER' configure_environment
valid_environment
chmod 644 .env
expect_failure 'chmod 600 server/.env' configure_environment
rm .env
expect_failure 'Missing server/.env' configure_environment
test ! -e .env

# A real terminal exercises first-run prompts and hidden password entry without human input.
cp "$TEST_ROOT/server/.env.example" .env.example
"$TEST_ROOT/server/.venv/bin/python" - "$TEST_ROOT" "$FIXTURE" <<'TERMINAL'
import os
import pty
import select
import signal
import sys
import time
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import dotenv_values

root, fixture = sys.argv[1:]
pid, descriptor = pty.fork()
if pid == 0:
    os.execvp("bash", ["bash", "-c", 'source "$1"; PROJECT_ROOT=$2; configure_environment',
                      "bash", f"{root}/scripts/first-install.sh", fixture])
prompts = [b"DB_HOST [127.0.0.1]: ", b"DB_PORT [5432]: ", b"DB_NAME [marketplace]: ",
           b"DB_USER [marketplace]: ", b"PostgreSQL password (hidden): "]
password = "local'password\\with$symbols"
output = b""
deadline = time.monotonic() + 15
try:
    # Send each answer only after its prompt, particularly after password echo is disabled.
    while time.monotonic() < deadline:
        if not select.select([descriptor], [], [], 0.1)[0]:
            continue
        try:
            chunk = os.read(descriptor, 4096)
        except OSError:
            break
        if not chunk:
            break
        output += chunk
        if prompts and prompts[0] in output:
            prompt = prompts.pop(0)
            os.write(descriptor, (password + "\n").encode() if b"password" in prompt else b"\n")
    else:
        os.kill(pid, signal.SIGKILL)
        raise AssertionError("Interactive setup timed out")
finally:
    os.close(descriptor)
    _, status = os.waitpid(pid, 0)
assert os.waitstatus_to_exitcode(status) == 0, output.decode()
assert not prompts, output.decode()
assert password.encode() not in output, "Password was echoed"
values = dotenv_values(".env")
assert values["DB_PASSWORD"] == password
assert values["DB_USER"] == "marketplace"
Fernet(values["ENCRYPTION_KEY"].encode())
assert Path(".env").stat().st_mode & 0o077 == 0
print("PASS: interactive setup, hidden password, unique key and private file")
TERMINAL

# Database diagnostics must reject unsupported servers and keep connection details private.
valid_environment
mkdir -p "$FIXTURE/fakes"
cat >"$FIXTURE/fakes/psycopg.py" <<'CONNECTOR'
import os

# Model only the database operations used by the first-install connectivity check.
class Error(Exception):
    sqlstate = "28P01"

class Connection:
    def cursor(self):
        return self

    def execute(self, statement):
        assert statement == "SELECT current_setting('server_version_num')::integer"

    def fetchone(self):
        return (int(os.environ.get("INSTALLER_TEST_POSTGRES_VERSION", "160015")),)

    def close(self):
        pass

def connect(**options):
    assert options["host"] == "127.0.0.1"
    assert options["port"] == 5432
    assert options["dbname"] == "installer_test"
    assert options["connect_timeout"] == 10
    if os.environ.get("INSTALLER_TEST_POSTGRES_ERROR"):
        raise Error("sensitive connection information")
    return Connection()
CONNECTOR
(
    export PYTHONPATH="$FIXTURE/fakes"
    check_database
    sed '/^ENV=/d; /^DB_HOST=/d; /^DB_PORT=/d' "$FIXTURE/original" >.env
    check_database
    printf 'DB_HOST=  \nDB_PORT=  \n' >>.env
    check_database
    export INSTALLER_TEST_POSTGRES_VERSION=150000
    expect_failure 'PostgreSQL 16 or newer is required' check_database
    export INSTALLER_TEST_POSTGRES_VERSION=170000
    check_database
    export INSTALLER_TEST_POSTGRES_ERROR=1
    expect_failure 'PostgreSQL connection failed (SQLSTATE 28P01)' check_database
    ! grep -q 'sensitive connection information' "$FIXTURE/output"
)

# CLI guidance must work even before any dependencies or configuration exist.
bash "$TEST_ROOT/scripts/first-install.sh" --help >"$FIXTURE/help"
grep -Fq -- '--run-only' "$FIXTURE/help"
grep -Fq -- '--skip-python-install' "$FIXTURE/help"
grep -Fq -- '--api-port' "$FIXTURE/help"
grep -Fq -- '--client-port' "$FIXTURE/help"
expect_failure 'Unknown option' bash "$TEST_ROOT/scripts/first-install.sh" --invalid
expect_failure 'Choose --check or --smoke-test' bash "$TEST_ROOT/scripts/first-install.sh" --check --smoke-test
expect_failure '--api-port requires a port' bash "$TEST_ROOT/scripts/first-install.sh" --api-port
expect_failure '--client-port requires a port' bash "$TEST_ROOT/scripts/first-install.sh" --client-port 65536
expect_failure 'Choose different API and client ports' bash "$TEST_ROOT/scripts/first-install.sh" --api-port 18080 --client-port 18080

# The shortcut should require existing setup without installing packages or touching the schema.
(
    PREPARE_SETUP=true
    mkdir -p "$FIXTURE/client"
    check_prerequisites() { :; }
    select_ports() { :; }
    check_database() { :; }
    uv() {
        [[ "$1 $2 $3" == 'run --no-sync python' ]] || fail 'Unexpected uv setup command'
    }
    npm() {
        [[ "$*" == 'ls --depth=0' ]] || fail 'Unexpected npm setup command'
        return 1
    }
    rm .env
    expect_failure 'Missing server/.env' main --run-only
    test ! -e .env
    valid_environment
    expect_failure 'Client packages are missing or inconsistent' main --run-only
    cmp .env "$FIXTURE/original"
)

# Test a real occupied loopback port without disturbing any existing listener.
"$TEST_ROOT/server/.venv/bin/python" - "$TEST_ROOT/scripts/first-install.sh" <<'PORTS'
import socket
import subprocess
import sys

with socket.socket() as busy:
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    port = str(busy.getsockname()[1])
    for role, option in (("API_PORT", "--api-port"), ("CLIENT_PORT", "--client-port")):
        # Port zero asks the OS for an unused port for the other bind in this test only.
        command = f'source "$1"; API_PORT=0; CLIENT_PORT=0; {role}=$2; select_ports'
        observed = subprocess.run(
            ["bash", "-c", command, "bash", sys.argv[1], port],
            capture_output=True, text=True, timeout=5,
        )
        assert observed.returncode != 0 and f"with {option} PORT" in observed.stderr, observed
    # Automatic allocations must avoid occupied ports and stay distinct within one launch.
    def select(api, client):
        observed = subprocess.run(
            ["bash", "-c", 'source "$1"; API_PORT=$2; CLIENT_PORT=$3; select_ports',
             "bash", sys.argv[1], str(api), str(client)],
            check=True, capture_output=True, text=True, timeout=5,
        )
        return tuple(map(int, observed.stdout.split()))

    automatic = select(0, 0)
    assert len(set(automatic)) == 2 and int(port) not in automatic
    assert all(0 < selected <= 65535 for selected in automatic)
    api, client = select(automatic[0], 0)
    assert api == automatic[0] and api != client
    api, client = select(0, automatic[1])
    assert client == automatic[1] and api != client
    with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
        pass
print("PASS: temporary ports are distinct, preserve explicit ports, and leave occupied listeners running")
PORTS

# Exercise mode selection before setup, without installing packages or touching the database.
(
    cd "$FIXTURE/server"
    check_prerequisites() { :; }
    select_ports() { :; }
    configure_environment() {
        fail "fixture ports: $API_PORT $CLIENT_PORT"
    }
    expect_failure 'fixture ports: 0 0' main --run-only --smoke-test
    expect_failure 'fixture ports: 8080 0' main --run-only --smoke-test --api-port 8080
    expect_failure 'fixture ports: 18080 8080' main --run-only --api-port 18080 --client-port 8080
)

# Check supported Node version floors without depending on the host's Node installation.
(
    activate_node_environment() { :; }
    uname() { printf 'Darwin\n'; }
    node() { if [[ "$1" == '-e' ]]; then return 1; fi; printf 'v22.22.1\n'; }
    npm() { printf '11.0.0\n'; }
    expect_failure 'Node is too old or unsupported' check_prerequisites
    node() { if [[ "$1" == '-e' ]]; then return 0; fi; printf 'v24.15.0\n'; }
    check_prerequisites
)

# Reproduce an automated shell with only old system Node and an installed NVM default.
mkdir -p "$FIXTURE/system-bin" "$FIXTURE/node-bin" "$FIXTURE/nvm"
for tool in uname grep uv curl cat; do
    ln -s "$(command -v "$tool")" "$FIXTURE/system-bin/$tool"
done
cat >"$FIXTURE/system-bin/node" <<'OLD_NODE'
#!/bin/bash
if [[ "$1" == '-e' ]]; then exit 1; fi
printf 'v22.22.1\n'
OLD_NODE
cat >"$FIXTURE/node-bin/node" <<'NEW_NODE'
#!/bin/bash
if [[ "$1" == '-e' ]]; then exit 0; fi
printf 'v22.23.2\n'
NEW_NODE
cat >"$FIXTURE/node-bin/npm" <<'NPM'
#!/bin/bash
printf '10.9.8\n'
NPM
cat >"$FIXTURE/nvm/nvm.sh" <<'NVM'
# Simulate activation without downloading anything or relying on the user's NVM files.
nvm() {
    [[ "$*" == 'use --silent default' ]] || return 1
    export PATH="$INSTALLER_TEST_NODE_BIN:$PATH"
}
NVM
chmod +x "$FIXTURE/system-bin/node" "$FIXTURE/node-bin/node" "$FIXTURE/node-bin/npm"
(
    export PATH="$FIXTURE/system-bin"
    export NVM_DIR="$FIXTURE/nvm" XDG_CONFIG_HOME="$FIXTURE/no-config"
    export INSTALLER_TEST_NODE_BIN="$FIXTURE/node-bin"
    check_prerequisites >"$FIXTURE/nvm-output"
    grep -Fq 'Activated existing NVM default' "$FIXTURE/nvm-output"
    grep -Fq 'Node v22.23.2, npm 10.9.8' "$FIXTURE/nvm-output"
    test "$(command -v npm)" = "$FIXTURE/node-bin/npm"
    printf 'PASS: activates installed NVM Node/npm without a python3 command on PATH\n'
)
(
    export PATH="$FIXTURE/node-bin:$FIXTURE/system-bin"
    export NVM_DIR="$FIXTURE/nvm" XDG_CONFIG_HOME="$FIXTURE/no-config"
    check_prerequisites >"$FIXTURE/nvm-output"
    ! grep -Fq 'Activated existing NVM default' "$FIXTURE/nvm-output"
    printf 'PASS: preserves an already supported Node/npm environment\n'
)
(
    export PATH="$FIXTURE/system-bin"
    export NVM_DIR="$FIXTURE/no-nvm" XDG_CONFIG_HOME="$FIXTURE/no-config"
    expect_failure 'Prerequisite unavailable on PATH: npm' check_prerequisites
    grep -Fq 'may already be installed' "$FIXTURE/output"
    ! grep -Fq 'Missing prerequisite' "$FIXTURE/output"
)
cat >"$FIXTURE/nvm/nvm.sh" <<'NVM_FAILURE'
# An NVM installation without an installed default needs the user's environment selection.
nvm() { return 1; }
NVM_FAILURE
(
    export PATH="$FIXTURE/system-bin"
    export NVM_DIR="$FIXTURE/nvm" XDG_CONFIG_HOME="$FIXTURE/no-config"
    expect_failure 'Found NVM, but its installed default could not be activated' check_prerequisites
    grep -Fq 'Prerequisite unavailable on PATH: npm' "$FIXTURE/output"
)

# Timeouts and crashed child processes must produce a failed startup, not a ready message.
(
    API_PID=111
    CLIENT_PID=222
    LOG_DIR=$FIXTURE
    kill() { return 0; }
    sleep() { :; }
    curl() { return 1; }
    expect_failure 'did not become ready' wait_for_url http://localhost/ 'Test service'
    kill() { return 1; }
    expect_failure 'API stopped' wait_for_url http://localhost/ 'Test service'
    kill() { [[ "$2" == 111 ]]; }
    expect_failure 'Client stopped' wait_for_url http://localhost/ 'Test service'
    kill() { return 0; }
    curl() { return 0; }
    wait_for_url http://localhost/ 'Test service'
)

# The exit cleanup must stop the groups it owns, leaving no running test servers.
(
    set -m
    sleep 60 &
    API_PID=$!
    sleep 60 &
    CLIENT_PID=$!
    cleanup
    ! kill -0 "$API_PID" 2>/dev/null
    ! kill -0 "$CLIENT_PID" 2>/dev/null
    printf 'PASS: development server cleanup\n'
)
printf '\nAll installer regression checks passed.\n'
