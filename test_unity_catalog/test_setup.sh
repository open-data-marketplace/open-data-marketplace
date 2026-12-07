#!/usr/bin/env bash
# Exercise setup and startup without downloading source or changing real containers.
set -euo pipefail
demo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
fixture=$(mktemp -d "${TMPDIR:-/tmp}/unity-catalog-setup.XXXXXX")
trap 'rm -rf -- "$fixture"' EXIT
mkdir -p "$fixture/demo with spaces" "$fixture/bin"
cp "$demo_dir/install_osx.sh" "$demo_dir/start_unity_catalog_demo.sh" "$fixture/demo with spaces/"
export SETUP_TEST_LOG="$fixture/calls"
export PATH="$fixture/bin:$PATH"

# Simulate macOS and external tools so the suite runs on Linux as well as macOS.
cat >"$fixture/bin/uname" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "${SETUP_TEST_OS:-Darwin}"
FAKE
cat >"$fixture/bin/docker" <<'FAKE'
#!/usr/bin/env bash
printf 'docker %s root=%s\n' "$*" "${UC_DOCS_ROOT:-}" >>"$SETUP_TEST_LOG"
if [[ "$*" == info && "${SETUP_TEST_NO_DOCKER:-}" == 1 ]]; then exit 1; fi
if [[ "$*" == 'compose build' && "${SETUP_TEST_BUILD_FAIL:-}" == 1 ]]; then exit 1; fi
if [[ "$*" == 'compose up '* && "${SETUP_TEST_UP_FAIL:-}" == 1 ]]; then exit 1; fi
FAKE
cat >"$fixture/bin/git" <<'FAKE'
#!/usr/bin/env bash
printf 'git %s\n' "$*" >>"$SETUP_TEST_LOG"
if [[ "${SETUP_TEST_BAD_CHECKOUT:-}" == 1 ]]; then exit 1; fi
if [[ "$1" == clone ]]; then
    mkdir -p "${@: -1}/ui"
    touch "${@: -1}/ui/Dockerfile"
elif [[ "${SETUP_TEST_WRONG_TAG:-}" == 1 && "${@: -1}" == HEAD ]]; then
    printf 'wrong-version\n'
else
    printf 'matching-version\n'
fi
FAKE
cat >"$fixture/bin/python3" <<'FAKE'
#!/usr/bin/env bash
printf 'python3 %s root=%s\n' "$*" "${UC_DOCS_ROOT:-}" >>"$SETUP_TEST_LOG"
FAKE
chmod +x "$fixture/bin/"*
install_script="$fixture/demo with spaces/install_osx.sh"
start_script="$fixture/demo with spaces/start_unity_catalog_demo.sh"

expect_failure() {
    # Check the recovery message and ensure setup never reports success on failure.
    local message=$1
    shift
    if "$@" >"$fixture/output" 2>&1; then
        printf 'Expected failure: %s\n' "$message" >&2
        exit 1
    fi
    if [[ -n "$message" ]]; then
        grep -Fq -- "$message" "$fixture/output"
    fi
}

# Usage must work without touching Docker, and startup must explain missing setup.
bash "$install_script" --help >"$fixture/help"
test ! -e "$SETUP_TEST_LOG"
expect_failure 'Unknown argument' bash "$install_script" --invalid
expect_failure 'targets macOS' env SETUP_TEST_OS=Linux bash "$install_script"
expect_failure 'Missing UI source' bash "$start_script"
expect_failure 'Start Docker Desktop' env SETUP_TEST_NO_DOCKER=1 bash "$install_script"
! grep -q 'git clone' "$SETUP_TEST_LOG"

# Setup from another directory must keep paths with spaces intact and reuse source.
bash "$install_script" >"$fixture/output"
bash "$install_script" >>"$fixture/output"
test "$(grep -c 'git clone' "$SETUP_TEST_LOG")" = 1
grep -Fq 'compose up -d --wait --wait-timeout 600' "$SETUP_TEST_LOG"
test -d "$fixture/demo with spaces/.runtime/data"
! grep -q 'seed_unity_catalog_demo.py --apply' "$SETUP_TEST_LOG"
expect_failure 'existing files were preserved' env SETUP_TEST_WRONG_TAG=1 bash "$install_script"
expect_failure 'existing files were preserved' env SETUP_TEST_BAD_CHECKOUT=1 bash "$install_script"

# Failed builds must stop before startup; successful startup passes seed options on.
: >"$SETUP_TEST_LOG"
expect_failure '' env SETUP_TEST_BUILD_FAIL=1 bash "$install_script"
! grep -q 'compose up' "$SETUP_TEST_LOG"
expect_failure '' env SETUP_TEST_UP_FAIL=1 bash "$start_script"
! grep -q 'seed_unity_catalog_demo.py --apply' "$SETUP_TEST_LOG"
bash "$start_script" --domains customer >"$fixture/output"
grep -Fq 'compose up -d --build --wait --wait-timeout 600' "$SETUP_TEST_LOG"
grep -Fq 'seed_unity_catalog_demo.py --apply --domains customer' "$SETUP_TEST_LOG"
grep -Fq "root=$(cd "$fixture/demo with spaces/.runtime/data" && pwd -P)" "$SETUP_TEST_LOG"
printf 'PASS: setup safeguards, repeat installation, paths, startup and seed forwarding\n'
