#!/usr/bin/env bash
# Help a new contributor prepare and run a local Marketplace without replacing secrets.
set -Eeuo pipefail
umask 077

PROJECT_ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
CHECK_ONLY=false
PREPARE_SETUP=true
SMOKE_TEST=false
SKIP_PYTHON_INSTALL=false
API_PORT=8000
CLIENT_PORT=8080
API_PID=
CLIENT_PID=
LOG_DIR=

usage() {
    # Keep the first-run choices understandable without knowledge of the toolchain.
    cat <<'HELP'
Usage: bash scripts/first-install.sh [options]

Ubuntu and macOS local development setup (Bash 3.2 or newer).
Checks tools, installs locked Python/npm packages, helps create server/.env,
checks local PostgreSQL 16+, applies migrations, and starts the API and client.
Keep this terminal open; Ctrl+C stops both development servers.

  --check                Check an existing setup without installing, migrating or starting.
  --run-only             Start both servers using an existing setup without installing or migrating.
  --smoke-test           Verify startup on temporary ports, then stop both servers.
                         Combine with --run-only to skip setup.
  --skip-python-install  Reuse an existing server/.venv.
  --api-port PORT        API port on 127.0.0.1 (default 8000 outside smoke tests).
  --client-port PORT     Client port on 127.0.0.1 (default 8080 outside smoke tests).
  --help                 Show these instructions.

First create your local PostgreSQL database/user: docs/installation.md#postgresql
For managed package access, see docs/installation.md#server-setup.
Existing server/.env and its encryption key are preserved. Only local DEVELOPMENT
databases are accepted. Back up existing local data before applying migrations.
Optional AI, Qdrant, indexing workers and demo data need their separate guides.
HELP
}

fail() {
    # Give the contributor one actionable failure instead of continuing a partial setup.
    printf '\nERROR: %s\n' "$*" >&2
    exit 1
}

node_version_supported() {
    # Keep prerequisite checks aligned with the client engine's supported version floors.
    node -e '
const [major, minor, patch] = process.versions.node.split(".").map(Number);
const valid = (major === 22 && (minor > 22 || (minor === 22 && patch >= 2))) ||
              (major === 24 && minor >= 15) || major >= 26;
process.exit(valid ? 0 : 1);
'
}

activate_node_environment() {
    # Automated shells may not load the NVM setup that makes Node/npm available in Terminal.
    if command -v node >/dev/null 2>&1 && command -v npm >/dev/null 2>&1 &&
       node_version_supported; then return; fi
    local nvm_script
    for nvm_script in "${NVM_DIR:-$HOME/.nvm}/nvm.sh" \
        "${XDG_CONFIG_HOME:-$HOME/.config}/nvm/nvm.sh"; do
        if test -s "$nvm_script"; then
            # Activate only the saved default; never download Node or run an entire shell profile.
            if source "$nvm_script" --no-use >/dev/null 2>&1 &&
               nvm use --silent default >/dev/null 2>&1; then
                hash -r
                printf 'Activated existing NVM default for this installer session.\n'
                return
            fi
            printf 'Found NVM, but its installed default could not be activated.\n' >&2
            printf 'Run nvm use in your normal terminal, then rerun the installer there.\n' >&2
            return
        fi
    done
}

check_prerequisites() {
    # Identify supported machines before suggesting platform-specific setup steps.
    case "$(uname -s)" in
        Darwin) printf 'Platform: macOS\n' ;;
        Linux)
            if ! test -r /etc/os-release || ! grep -q '^ID=ubuntu$' /etc/os-release; then
                fail 'This installer supports Ubuntu and macOS.'
            fi
            printf 'Platform: Ubuntu\n'
            ;;
        *) fail 'This installer supports Ubuntu and macOS (use Ubuntu in WSL on Windows).' ;;
    esac

    activate_node_environment
    # A PATH lookup cannot prove that software is absent from the machine.
    local missing=false tool
    for tool in uv node npm curl; do
        if ! command -v "$tool" >/dev/null 2>&1; then
            printf 'Prerequisite unavailable on PATH: %s\n' "$tool" >&2
            missing=true
        fi
    done
    if "$missing"; then
        cat >&2 <<'TOOLS'
These tools may already be installed through a version manager or in another
shell. Open your normal terminal, activate that environment and rerun before
installing anything. The installer tries an existing NVM default automatically.
On Ubuntu: install curl and PostgreSQL 16+ with your approved package manager.
On macOS with Homebrew: brew install node@24 postgresql@16 uv
Then: brew services start postgresql@16
Follow Homebrew's PATH instructions for versioned packages and reopen Terminal.
On either platform, install Node 24 LTS (24.15.0+) including npm from nodejs.org,
and uv following https://docs.astral.sh/uv/getting-started/installation/.
uv selects Python 3.12 and downloads it if needed. Managed environments can
provide an installed 3.12 interpreter and set UV_PYTHON_DOWNLOADS=never.
On managed devices, follow your organization’s software installation process.
After installing the missing tools, rerun this command.
TOOLS
        return 1
    fi
    node_version_supported || fail 'Node is too old or unsupported. Activate a supported version, or install Node 24 LTS, version 24.15.0+.'
    printf 'Prerequisites: OK (Node %s, npm %s, %s)\n' \
        "$(node --version)" "$(npm --version)" "$(uv --version)"
}

configure_environment() {
    # Parse dotenv as application configuration; never execute it as a shell script.
    "$PROJECT_ROOT/server/.venv/bin/python" - "$PREPARE_SETUP" <<'PY'
import getpass
import os
import sys
from base64 import b64decode, urlsafe_b64encode
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import dotenv_values, set_key

path = Path(".env")
prepare_setup = sys.argv[1] == "true"
if not path.exists():
    # New installations get their own key; existing installations keep all saved values.
    if not prepare_setup:
        sys.exit("Missing server/.env. Run bash scripts/first-install.sh or follow docs/installation.md#server-setup.")
    try:
        with open("/dev/tty") as terminal, open("/dev/tty", "w") as prompt:
            values = {}
            for name, default in (("DB_HOST", "127.0.0.1"), ("DB_PORT", "5432"),
                                  ("DB_NAME", "marketplace"), ("DB_USER", "marketplace")):
                prompt.write(f"{name} [{default}]: ")
                prompt.flush()
                answer = terminal.readline()
                if not answer:
                    sys.exit("Setup cancelled: no configuration input available.")
                values[name] = answer.strip() or default
            values["DB_PASSWORD"] = getpass.getpass("PostgreSQL password (hidden): ", stream=prompt)
    except OSError:
        sys.exit("No interactive terminal. Create server/.env using docs/installation.md#server-setup.")
    # Exclusive creation protects a configuration created by another setup session.
    with path.open("x") as target:
        target.write(Path(".env.example").read_text())
    path.chmod(0o600)
    values["ENCRYPTION_KEY"] = Fernet.generate_key().decode()
    for name, value in values.items():
        set_key(path, name, value, quote_mode="always")
    print("Created private server/.env with a unique encryption key. Keep a safe backup.")

# Shell overrides must not silently redirect migrations to a different database.
values = dotenv_values(path)
# Match the server's optional defaults without modifying an existing configuration file.
for name, default in (("ENV", "DEVELOPMENT"), ("DB_HOST", "127.0.0.1"), ("DB_PORT", "5432")):
    if not (values.get(name) or "").strip():
        values[name] = default
protected = ("ENV", "DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD", "ENCRYPTION_KEY")
conflicts = [name for name in protected if name in os.environ and os.environ[name] != values.get(name)]
if conflicts:
    sys.exit("Conflicting shell overrides: " + ", ".join(conflicts) + ". Unset them and rerun.")
# Recognize python-dotenv's real switch while retaining guidance for the old installer flag.
for switch in ("PYTHON_DOTENV_DISABLED", "DOTENV_DISABLED"):
    if os.environ.get(switch, "").lower() in ("1", "true", "yes", "t", "y"):
        sys.exit(f"Unset {switch} so the API and migrations can read server/.env.")
if (values.get("ENV") or "").upper() != "DEVELOPMENT":
    sys.exit("This installer requires ENV=DEVELOPMENT in server/.env.")
if values.get("DB_HOST") not in ("localhost", "127.0.0.1", "::1"):
    sys.exit("Use a local PostgreSQL database: DB_HOST must be localhost, 127.0.0.1 or ::1.")
for name in ("DB_NAME", "DB_USER", "DB_PASSWORD", "ENCRYPTION_KEY"):
    if not (values.get(name) or "").strip() or values[name].startswith(("your_", "replace_with_", "<")):
        sys.exit(f"Set {name} in server/.env; see docs/installation.md#server-setup.")
try:
    if not 1 <= int(values.get("DB_PORT") or "") <= 65535:
        raise ValueError
    Fernet(values["ENCRYPTION_KEY"].encode())
    decoded = b64decode(values["ENCRYPTION_KEY"], altchars=b"-_", validate=True)
    if urlsafe_b64encode(decoded).decode() != values["ENCRYPTION_KEY"]:
        raise ValueError
except (ValueError, TypeError):
    sys.exit("Invalid DB_PORT or ENCRYPTION_KEY in server/.env. Restore an existing key; never replace it.")
if path.stat().st_mode & 0o077:
    sys.exit("Protect saved credentials first: chmod 600 server/.env")
print("Environment configuration: OK (existing secrets preserved)")
PY
}

check_database() {
    # Confirm authentication and the supported database before any schema writes.
    "$PROJECT_ROOT/server/.venv/bin/python" - <<'PY'
import sys

import psycopg
from dotenv import dotenv_values

values = dotenv_values(".env")
try:
    connection = psycopg.connect(
        host=values.get("DB_HOST") if (values.get("DB_HOST") or "").strip() else "127.0.0.1",
        port=int(values.get("DB_PORT") if (values.get("DB_PORT") or "").strip() else "5432"),
        dbname=values["DB_NAME"],
        user=values["DB_USER"], password=values["DB_PASSWORD"], connect_timeout=10,
    )
    cursor = connection.cursor()
    cursor.execute("SELECT current_setting('server_version_num')::integer")
    version = cursor.fetchone()[0]
    cursor.close()
    connection.close()
except psycopg.Error as error:
    # Connection exceptions can contain credentials; expose only the diagnostic code.
    sys.exit(f"PostgreSQL connection failed (SQLSTATE {error.sqlstate or 'unavailable'}). "
             "Check server/.env and start PostgreSQL. "
             "Create the database/user first: docs/installation.md#postgresql")
if version < 160000:
    sys.exit("PostgreSQL 16 or newer is required.")
print("PostgreSQL authentication and version: OK")
PY
}

select_ports() {
    # Keep both sockets open until selection ends so temporary ports are distinct.
    node - "$API_PORT" "$CLIENT_PORT" <<'JS'
const net = require('node:net');
const requests = process.argv.slice(2).map((port, index) => ({
    port: Number(port),
    option: index === 0 ? '--api-port' : '--client-port',
}));
async function selectPorts() {
    const servers = [];
    // Bind explicitly requested ports first so automatic allocation cannot take them.
    const ordered = [...requests].sort((left, right) => right.port - left.port);
    try {
        for (const request of ordered) {
            const server = net.createServer();
            try {
                await new Promise((resolve, reject) => {
                    server.once('error', reject);
                    server.listen(request.port, '127.0.0.1', resolve);
                });
            } catch (error) {
                console.error(`Cannot bind 127.0.0.1:${request.port} (${error.code}). Choose a free port with ${request.option} PORT.`);
                process.exitCode = 1;
                return;
            }
            servers.push(server);
            request.selected = server.address().port;
        }
        console.log(requests.map((request) => request.selected).join(' '));
    } finally {
        for (const server of servers) server.close();
    }
}
selectPorts();
JS
}

validate_port() {
    # Reject option names and invalid numbers before Bash interprets the value as arithmetic.
    [[ "$2" =~ ^[1-9][0-9]{0,4}$ ]] && (( $2 <= 65535 )) ||
        fail "$1 requires a port from 1 to 65535."
}

cleanup() {
    # Stop only process groups created here, including hot-reload and npm children.
    local pid attempt running
    for pid in "$API_PID" "$CLIENT_PID"; do
        if test -n "$pid"; then kill -TERM -- "-$pid" 2>/dev/null || true; fi
    done
    for attempt in 1 2 3 4 5; do
        running=false
        for pid in "$API_PID" "$CLIENT_PID"; do
            if test -n "$pid" && kill -0 -- "-$pid" 2>/dev/null; then running=true; fi
        done
        if ! "$running"; then break; fi
        sleep 1
    done
    for pid in "$API_PID" "$CLIENT_PID"; do
        if test -n "$pid"; then
            kill -KILL -- "-$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
}

wait_for_url() {
    # Wait for both the HTTP response and our own server processes to be healthy.
    local url=$1 label=$2 attempt
    for attempt in {1..60}; do
        kill -0 "$API_PID" 2>/dev/null || fail "API stopped. Inspect $LOG_DIR/api.log"
        kill -0 "$CLIENT_PID" 2>/dev/null || fail "Client stopped. Inspect $LOG_DIR/client.log"
        if curl --noproxy '*' --fail --silent --max-time 2 "$url" >/dev/null; then
            printf '%s: OK\n' "$label"
            return
        fi
        sleep 1
    done
    fail "$label did not become ready. Inspect $LOG_DIR/api.log and $LOG_DIR/client.log"
}

main() {
    # Resolve paths from the script so it can also run outside the source directory.
    local api_port_requested=false client_port_requested=false selected_ports
    while test "$#" -gt 0; do
        case "$1" in
            --help|-h) usage; return ;;
            --check) CHECK_ONLY=true; PREPARE_SETUP=false ;;
            --run-only) PREPARE_SETUP=false ;;
            --smoke-test) SMOKE_TEST=true ;;
            --skip-python-install) SKIP_PYTHON_INSTALL=true ;;
            --api-port|--client-port)
                validate_port "$1" "${2:-}"
                if [[ "$1" == --api-port ]]; then
                    API_PORT=$2
                    api_port_requested=true
                else
                    CLIENT_PORT=$2
                    client_port_requested=true
                fi
                shift
                ;;
            *) fail "Unknown option: $1 (use --help)" ;;
        esac
        shift
    done
    if "$CHECK_ONLY" && "$SMOKE_TEST"; then fail 'Choose --check or --smoke-test.'; fi
    # Let the OS choose unspecified smoke-test ports. Keep fixed ports for normal startup.
    if "$SMOKE_TEST"; then
        if ! "$api_port_requested"; then API_PORT=0; fi
        if ! "$client_port_requested"; then CLIENT_PORT=0; fi
    fi
    [[ "$API_PORT" == 0 || "$API_PORT" != "$CLIENT_PORT" ]] || fail 'Choose different API and client ports.'
    check_prerequisites
    # Detect occupied fixed ports before dependency installation or database writes.
    if ! "$CHECK_ONLY" && [[ "$API_PORT" != 0 || "$CLIENT_PORT" != 0 ]]; then
        select_ports >/dev/null
    fi
    cd "$PROJECT_ROOT/server"

    # Only the installer provisions dependencies and applies migrations.
    if "$PREPARE_SETUP"; then
        if ! "$SKIP_PYTHON_INSTALL"; then
            printf '\nInstalling locked Python packages...\n'
            uv sync --locked --python 3.12 || fail 'Python setup failed. Check interpreter, registry and certificate settings in docs/installation.md#server-setup.'
        fi
        printf '\nInstalling locked npm packages...\n'
        (cd "$PROJECT_ROOT/client" && npm ci) || fail 'npm install failed. Check registry login, network and CA settings.'
    fi
    test -x .venv/bin/python || fail 'Missing server/.venv. Run bash scripts/first-install.sh or follow docs/installation.md#server-setup.'
    configure_environment
    check_database
    if "$PREPARE_SETUP"; then
        printf '\nApplying pending migrations to the configured local development database...\n'
        uv run --no-sync alembic upgrade head
    fi
    uv run --no-sync python -c 'from app.core.database.migrations import require_current_revision; require_current_revision(); print("Database migrations: OK")'
    (cd "$PROJECT_ROOT/client" && npm ls --depth=0) || fail 'Client packages are missing or inconsistent; rerun the installer.'
    if "$CHECK_ONLY"; then printf '\nExisting setup checks passed. No services started.\n'; return; fi

    # Allocate temporary ports just before startup, after preparation may have taken minutes.
    selected_ports=$(select_ports)
    read -r API_PORT CLIENT_PORT <<<"$selected_ports"
    printf 'Development ports %s and %s: available\n' "$API_PORT" "$CLIENT_PORT"

    # Keep optional model downloads out of the basic first-run connectivity check.
    LOG_DIR=$(mktemp -d "${TMPDIR:-/tmp}/marketplace-install.XXXXXX")
    printf '\nStarting development servers. Private logs: %s\n' "$LOG_DIR"
    printf 'AI/model downloads, Qdrant, workers and demo data are not validated by this setup.\n'
    set -m
    trap cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    (
        cd "$PROJECT_ROOT/server"
        export EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP=false EMBEDDING_MODEL_LOAD_ON_STARTUP=false
        exec uv run --no-sync uvicorn app.main:app --reload --no-access-log --host 127.0.0.1 --port "$API_PORT"
    ) >"$LOG_DIR/api.log" 2>&1 &
    API_PID=$!
    (
        cd "$PROJECT_ROOT/client"
        export MARKETPLACE_API_TARGET="http://127.0.0.1:$API_PORT"
        exec npm run dev -- --host 127.0.0.1 --port "$CLIENT_PORT" --strictPort
    ) >"$LOG_DIR/client.log" 2>&1 &
    CLIENT_PID=$!
    wait_for_url "http://127.0.0.1:$API_PORT/openapi.json" 'API schema'
    wait_for_url "http://127.0.0.1:$CLIENT_PORT/" 'Client page'
    wait_for_url "http://127.0.0.1:$CLIENT_PORT/api/auth/providers" 'Client-to-API proxy'
    printf '\nMarketplace is ready: http://127.0.0.1:%s\nAPI documentation: http://127.0.0.1:%s/docs\n' "$CLIENT_PORT" "$API_PORT"
    if "$SMOKE_TEST"; then printf 'Startup verification passed; stopping test servers.\n'; return; fi
    printf 'Keep this terminal open. Press Ctrl+C to stop both servers.\n'
    # A later server failure should stop its companion and return a failed run.
    while kill -0 "$API_PID" 2>/dev/null && kill -0 "$CLIENT_PID" 2>/dev/null; do sleep 2; done
    fail "A development server stopped. Inspect logs in $LOG_DIR"
}

# Sourcing permits focused installer tests without installing packages or touching a database.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then main "$@"; fi
