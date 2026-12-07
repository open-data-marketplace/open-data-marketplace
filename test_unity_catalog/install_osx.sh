#!/usr/bin/env bash
# Prepare the local Unity Catalog server and matching UI on a Mac.
set -euo pipefail

demo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if [[ "${1:-}" == --help ]]; then
    printf 'Usage: %s\nRequires macOS, running Docker Desktop (Compose v2+), Git and Python 3.10+.\nBuilds and starts containers; run start_unity_catalog_demo.sh afterward to seed.\n' "$0"
    exit 0
fi
if [[ $# -ne 0 ]]; then
    printf 'Unknown argument. Use --help.\n' >&2
    exit 1
fi
if [[ "$(uname -s)" != Darwin ]]; then
    printf 'This installer targets macOS.\n' >&2
    exit 1
fi

# Docker Desktop includes Compose; surface missing prerequisites before downloading.
if ! command -v docker >/dev/null 2>&1; then
    export PATH="$PATH:${HOME}/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"
fi
for tool in docker git python3; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        printf 'Missing prerequisite: %s. See README.md for setup instructions.\n' "$tool" >&2
        exit 1
    fi
done
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else "Python 3.10+ is required.")'
docker compose version >/dev/null
if ! docker info >/dev/null 2>&1; then
    printf 'Start Docker Desktop, complete its initial setup, then rerun this script.\n' >&2
    exit 1
fi

# Keep the server and UI on the same released version, without overwriting a checkout.
source_dir="$demo_dir/.runtime/unitycatalog-source"
mkdir -p "$demo_dir/.runtime"
if [[ ! -e "$source_dir" ]]; then
    git clone --depth 1 --branch v0.7.0 \
        https://github.com/unitycatalog/unitycatalog.git "$source_dir"
fi
if ! source_commit=$(git -C "$source_dir" rev-parse HEAD) ||
    ! release_commit=$(git -C "$source_dir" rev-parse 'v0.7.0^{commit}') ||
    [[ "$source_commit" != "$release_commit" ]]; then
    printf 'Expected the v0.7.0 UI checkout at %s; existing files were preserved.\n' "$source_dir" >&2
    exit 1
fi

# The physical path avoids macOS /var and /tmp aliases in registered CSV locations.
mkdir -p "$demo_dir/.runtime/data"
export UC_DOCS_ROOT="$(cd -- "$demo_dir/.runtime/data" && pwd -P)"
cd -- "$demo_dir"
docker compose build
docker compose up -d --wait --wait-timeout 600
printf 'Unity Catalog API: http://localhost:8081/api/2.1/unity-catalog/catalogs\nUI: http://localhost:3000\nRun %s/start_unity_catalog_demo.sh to apply the demo seed.\n' "$demo_dir"
