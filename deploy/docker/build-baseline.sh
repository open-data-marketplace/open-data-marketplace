#!/usr/bin/env bash
# Package a known pre-container revision with the current deployment adapter for rollback qualification.
set -euo pipefail
revision=${1:?Usage: build-baseline.sh REV NEW_CONTEXT_DIR IMAGE}
context=${2:?Specify a new context directory}
image=${3:?Specify a local baseline image tag}
root=$(git rev-parse --show-toplevel)
cd "$root"
commit=$(git rev-parse --verify --end-of-options "$revision^{commit}")
mkdir "$context"
git archive "$commit" LICENSE client server | tar -xf - -C "$context"
mkdir -p "$context/deploy/docker"
cp Dockerfile .dockerignore "$context/"
cp deploy/docker/entrypoint.sh "$context/deploy/docker/"
# Bring forward only the small interface the Compose health, startup and admin commands need.
cp server/app/core/container_runtime.py "$context/server/app/core/"
cp server/scripts/container_admin.py "$context/server/scripts/"
python3 - "$context" <<'PY'
from pathlib import Path
import sys

server = Path(sys.argv[1]) / "server"
main = server / "app/main.py"
s = main.read_text()
needle = "app.include_router(public_config_router)"
if 'def readiness()' not in s:
    assert s.count(needle) == 1
    current = Path("server/app/main.py").read_text()
    start = current.index('@app.get("/ready"')
    main.write_text(s.replace(needle, current[start:current.index(needle, start)] + needle))
worker = server / "scripts/sync_worker.py"
s = worker.read_text()
if "record_worker_progress" not in s:
    marker = "                processed = tick(settings, stopped.is_set)"
    assert s.count(marker) == 1
    s = s.replace(marker, marker + '\n                if role == "worker":\n                    record_worker_progress()')
    s = s.replace("from app.core.database import", "from app.core.container_runtime import record_worker_progress\nfrom app.core.database import", 1)
    worker.write_text(s)
PY
docker buildx build --platform linux/amd64 --load --progress plain \
    --build-arg "ODM_REVISION=$commit-container-adapter" -t "$image" "$context"
