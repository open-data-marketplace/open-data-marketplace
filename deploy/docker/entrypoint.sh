#!/bin/sh
set -eu

# Read production credentials from mounted files before importing application settings.
for name in DB_PASSWORD ENCRYPTION_KEY; do
    case "$name" in
        DB_PASSWORD) file=${DB_PASSWORD_FILE:-} ;;
        ENCRYPTION_KEY) file=${ENCRYPTION_KEY_FILE:-} ;;
    esac
    if [ -n "$file" ]; then
        if [ ! -r "$file" ] || [ ! -s "$file" ]; then
            echo "Required secret file for $name is unreadable or empty" >&2
            exit 1
        fi
        value=$(cat "$file")
        export "$name=$value"
    fi
done

role=$1
shift
case "$role" in
    api) exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log --proxy-headers --forwarded-allow-ips "${ODM_TRUSTED_PROXY:-127.0.0.1}" --timeout-graceful-shutdown 30 "$@" ;;
    worker)
        python -m scripts.release_preflight
        exec python -m scripts.sync_worker "$@"
        ;;
    migrate) exec python -m app.core.container_runtime migrate "$@" ;;
    health) exec python -m app.core.container_runtime "$@" ;;
    admin) exec python -m scripts.container_admin "$@" ;;
    *) echo "Unknown ODM role" >&2; exit 64 ;;
esac
