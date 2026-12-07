#!/usr/bin/env bash
set -euo pipefail

# Find the seed beside this script, even when launched from another directory.
seed_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${1:-}" == --help ]]; then
    printf 'Usage: %s [seed options]\nStarts the local containers and applies the seed. Run install_osx.sh first on macOS.\n' "$0"
    python3 "$seed_dir/seed_unity_catalog_demo.py" --help
    exit 0
fi
if [[ ! -f "$seed_dir/.runtime/unitycatalog-source/ui/Dockerfile" ]]; then
    printf 'Missing UI source. Run %s/install_osx.sh first.\n' "$seed_dir" >&2
    exit 1
fi

# Always register CSVs under the same physical path mounted by this Compose project.
if ! command -v docker >/dev/null 2>&1; then
    export PATH="$PATH:${HOME}/.docker/bin:/Applications/Docker.app/Contents/Resources/bin"
fi
mkdir -p "$seed_dir/.runtime/data"
export UC_DOCS_ROOT="$(cd -- "$seed_dir/.runtime/data" && pwd -P)"

# Wait for the catalog services before rebuilding and starting the browser UI.
cd -- "$seed_dir"
docker compose up -d --build --wait --wait-timeout 600

# Extend the demo catalog; the seed safely reuses matching existing objects.
cd -- "$seed_dir"
python3 seed_unity_catalog_demo.py --apply "$@"

printf 'Unity Catalog demo is ready. Open http://localhost:3000\n'
