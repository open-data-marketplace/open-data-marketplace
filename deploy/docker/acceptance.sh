#!/usr/bin/env bash
# Install an already-built release into an isolated Compose project and exercise its public boundary.
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
image=${1:?Usage: acceptance.sh IMAGE NEW_OUTPUT_DIR [smoke|drills]}
output=${2:?Specify a new output directory}
mode=${3:-drills}
[[ "$mode" == smoke || "$mode" == drills ]]
mkdir "$output"
output=$(cd -- "$output" && pwd)
project=odm-accept-$(openssl rand -hex 5)
secret_dir="$output/private"
original_project=''
source_project=''
source_db=''
mkdir "$secret_dir"
export ODM_IMAGE="$image" ODM_SECRETS_DIR="$secret_dir"
export ODM_HOSTNAME=marketplace.test ODM_BIND_IP=127.0.0.1
export ODM_HTTP_PORT=${ODM_TEST_HTTP_PORT:-18080} ODM_HTTPS_PORT=${ODM_TEST_HTTPS_PORT:-18443}
export ODM_PUBLIC_AUTHORITY="$ODM_HOSTNAME:$ODM_HTTPS_PORT"
export ODM_EDGE_SUBNET=${ODM_TEST_EDGE_SUBNET:-172.30.99.0/28}
export ODM_PROXY_IP=${ODM_TEST_PROXY_IP:-172.30.99.2}
export ODM_EDGE_POOL=${ODM_TEST_EDGE_POOL:-172.30.99.8/29}
export ODM_SCAN_LEASE_SECONDS=60
export SOURCE_EGRESS_ALLOWLIST='["source-db:5432"]'
export ODM_WORKER_MAX_IDLE_SECONDS=${ODM_TEST_WORKER_MAX_IDLE_SECONDS:-180}

compose() { docker compose --project-name "$project" -f "$here/compose.yaml" "$@"; }
finish() {
    local status=$?
    compose ps -a > "$output/compose-ps.txt" 2>&1 || true
    compose logs --no-color > "$output/compose.log" 2>&1 || true
    # Tear down the independent source before removing networks it may still be attached to.
    if [[ -n "$source_project" ]]; then
        source_compose down -v --remove-orphans >> "$output/teardown.log" 2>&1 || true
    fi
    compose down -v --remove-orphans >> "$output/teardown.log" 2>&1 || true
    if [[ -n "$original_project" && "$project" != "$original_project" ]]; then
        project=$original_project
        compose down -v --remove-orphans >> "$output/teardown.log" 2>&1 || true
    fi
    printf '%s\n' "$status" > "$output/exit-status"
    # Synthetic secrets and cookies are working state and do not enter evidence.
    find "$secret_dir" -type f -delete
    rmdir "$secret_dir"
    exit "$status"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'printf "Acceptance failed at line %s (status %s).\n" "$LINENO" "$?" >&2' ERR
exec > >(tee "$output/acceptance.log") 2>&1

# Test creates a fresh CA and separate DNS certificates for ingress and PostgreSQL.
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=ODM isolated acceptance CA' \
    -addext 'basicConstraints=critical,CA:TRUE' -keyout "$secret_dir/ca.key" -out "$secret_dir/db-ca.crt" 2>"$secret_dir/openssl.log"
for subject in proxy db; do
    dns='DNS:db,DNS:source-db'
    [[ "$subject" != proxy ]] || dns="DNS:$ODM_HOSTNAME"
    certificate_name=$subject
    [[ "$subject" != proxy ]] || certificate_name=$ODM_HOSTNAME
    openssl req -new -newkey rsa:2048 -nodes -subj "/CN=$certificate_name" -keyout "$secret_dir/$subject.key" \
        -out "$secret_dir/$subject.csr" 2>>"$secret_dir/openssl.log"
    printf 'subjectAltName=%s\nextendedKeyUsage=serverAuth\n' "$dns" > "$secret_dir/$subject.ext"
    openssl x509 -req -days 1 -in "$secret_dir/$subject.csr" -CA "$secret_dir/db-ca.crt" \
        -CAkey "$secret_dir/ca.key" -CAcreateserial -extfile "$secret_dir/$subject.ext" \
        -out "$secret_dir/$subject.crt" 2>>"$secret_dir/openssl.log"
done
for role in bootstrap migration runtime; do
    openssl rand -hex 24 > "$secret_dir/$role-password"
done
openssl rand -base64 32 | tr '/+' '_-' > "$secret_dir/encryption-key"
chmod 0444 "$secret_dir/"{db-ca.crt,db.crt,db.key,proxy.crt,proxy.key,bootstrap-password,migration-password,runtime-password,encryption-key}

docker image inspect "$image" --format '{{.Id}} {{.Os}}/{{.Architecture}} {{.Size}} {{.Config.User}}' > "$output/image.txt"
docker version --format '{{.Server.Version}} {{.Server.Os}}/{{.Server.Arch}}' > "$output/docker.txt"
docker compose version >> "$output/docker.txt"
compose config --quiet
compose up -d --no-build --wait --wait-timeout 120 db
# Prove the normal API role fails closed before migration, with no proxy attached.
probe="$project-schema-probe"
compose run -d --no-deps --name "$probe" api >/dev/null
timeout_at=$((SECONDS + 45))
while [[ $(docker inspect --format '{{.State.Running}}' "$probe") == true ]]; do
    (( SECONDS < timeout_at )) || { echo 'Unversioned API did not exit'; exit 1; }
    sleep 1
done
[[ $(docker inspect --format '{{.State.ExitCode}}' "$probe") != 0 ]]
docker logs "$probe" > "$output/unversioned-api.log" 2>&1
grep -q 'MigrationCompatibilityError' "$output/unversioned-api.log"
grep -q 'server.startup_failed' "$output/unversioned-api.log"
docker rm "$probe" >/dev/null
echo 'PASS unversioned database prevented API startup'
compose up -d --no-build --wait --wait-timeout 240
origin=https://$ODM_PUBLIC_AUTHORITY
edge() {
    curl --silent --show-error --max-time 12 --noproxy '*' \
        --cacert "$secret_dir/db-ca.crt" --resolve "$ODM_HOSTNAME:$ODM_HTTPS_PORT:127.0.0.1" "$@"
}
status() { edge -o /dev/null -w '%{http_code}' "$@"; }
expect_status() {
    local expected=$1 actual
    shift
    actual=$(status "$@")
    if [[ "$actual" != "$expected" ]]; then
        printf 'Expected HTTP %s, got %s\n' "$expected" "$actual" >&2
        return 1
    fi
}

compose exec -T proxy nginx -v 2>"$output/proxy-version.txt"
compose exec -T proxy nginx -t -c /etc/odm/nginx.conf >"$output/proxy-config-check.txt" 2>&1
compose exec -T db postgres --version > "$output/postgres-version.txt"
compose exec -T api /usr/local/bin/odm health api
compose exec -T worker /usr/local/bin/odm health worker
compose exec -T worker /usr/local/bin/odm health queue > "$output/queue-health.json"
edge --fail "$origin/" > "$output/index.html"
grep -q '/static/' "$output/index.html"
for path in /health /ready /docs /redoc /openapi.json /api/health /api/ready /api/docs /api/openapi.json; do
    expect_status 404 "$origin$path"
done
expect_status 421 -H 'Host: untrusted.test' "$origin/"
redirect=$(curl --silent --show-error --max-time 8 --noproxy '*' \
    --resolve "$ODM_HOSTNAME:$ODM_HTTP_PORT:127.0.0.1" \
    -o /dev/null -w '%{http_code} %{redirect_url}' "http://$ODM_HOSTNAME:$ODM_HTTP_PORT/")
[[ "$redirect" == "308 $origin/" ]]
if curl --silent --noproxy '*' --max-time 8 --cacert "$secret_dir/db-ca.crt" \
    "https://127.0.0.1:$ODM_HTTPS_PORT/" >/dev/null; then
    echo "Unexpected certificate success for a hostname outside the certificate" >&2
    exit 1
fi
for service in api worker db; do
    id=$(compose ps -q "$service")
    [[ $(docker inspect --format '{{len .HostConfig.PortBindings}}' "$id") == 0 ]]
done
edge -D "$output/https-headers.txt" -o /dev/null "$origin/"
grep -qi '^X-Request-ID:' "$output/https-headers.txt"
edge -D "$output/https-private-route-headers.txt" -o /dev/null "$origin/api/ready"
for headers in "$output/https-headers.txt" "$output/https-private-route-headers.txt"; do
    grep -qi '^Strict-Transport-Security: max-age=31536000' "$headers"
    [[ $(grep -ic '^X-Content-Type-Options:' "$headers") == 1 ]]
    grep -qi '^X-Content-Type-Options: nosniff' "$headers"
    [[ $(grep -ic '^Referrer-Policy:' "$headers") == 1 ]]
    grep -qi '^Referrer-Policy: strict-origin-when-cross-origin' "$headers"
done
echo 'PASS fresh install, readiness, worker freshness, verified TLS, HTTPS headers, redirect, host rejection and private routes'

if [[ "$mode" == smoke ]]; then exit 0; fi

# The extended fixture keeps credentials in the protected working directory.
admin_password=Fixture9!$(openssl rand -hex 20)
printf '%s\n' "$admin_password" | compose run --rm -T --no-deps api admin --password-stdin odm-operator operator@example.test
printf '{"username":"odm-operator","password":"%s"}' "$admin_password" > "$secret_dir/login.json"
edge --fail -c "$secret_dir/cookies" -D "$secret_dir/login.headers" \
    -H 'Content-Type: application/json' --data-binary "@$secret_dir/login.json" "$origin/api/auth/login" >/dev/null
grep -i '^set-cookie:' "$secret_dir/login.headers" | grep -qi 'secure'
grep -i '^set-cookie:' "$secret_dir/login.headers" | grep -qi 'httponly'
grep -i '^set-cookie:' "$secret_dir/login.headers" | grep -qi 'samesite=lax'
echo 'PASS first administrator and HTTPS session cookie flags'

json_value() { python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
api() {
    edge --fail-with-body -b "$secret_dir/cookies" -H "Origin: $origin" \
        -H 'Content-Type: application/json' "$@"
}
db_operator() { compose exec -T --user postgres db "$@"; }
wait_for() {
    local timeout=$1 started=$SECONDS
    shift
    until "$@"; do
        if (( SECONDS - started >= timeout )); then
            echo "Timed out waiting for $1 after ${timeout}s" >&2
            return 1
        fi
        sleep 1
    done
}
login() {
    edge --fail -c "$secret_dir/cookies" -H 'Content-Type: application/json' \
        --data-binary "@$secret_dir/login.json" "$origin/api/auth/login" >/dev/null
}

actor=$(api "$origin/api/auth/me" | json_value id)
domain=$(api --data-binary "{\"name\":\"Acceptance domain\",\"description\":\"Synthetic\",\"functional_owner_id\":$actor}" "$origin/api/domains" | json_value id)
glossary=$(api --data-binary "{\"name\":\"Acceptance vocabulary\",\"description\":\"Synthetic\",\"domain_id\":$domain,\"glossary_owner_id\":$actor}" "$origin/api/glossaries" | json_value id)
term_json() { printf '{"name":"%s","definition":"Synthetic deployment fixture","glossary_id":%s,"business_term_owner_id":%s%s}' "$1" "$glossary" "$actor" "${2:-}"; }
parent=$(api --data-binary "$(term_json 'Acceptance customer')" "$origin/api/business-terms" | json_value id)
child=$(api --data-binary "$(term_json 'Acceptance account' ",\"parent_id\":$parent")" "$origin/api/business-terms" | json_value id)
[[ $(api "$origin/api/business-terms/$child" | json_value parent_id) == "$parent" ]]
semantics=$(api "$origin/api/admin/semantic-services")
printf '%s' "$semantics" | python3 -c 'import json,sys; s=json.load(sys.stdin); assert not s["indexing"]["live"] and "disabled" in s["indexing"]["detail"]'
echo 'PASS authenticated catalogue write, term relationship and optional indexing diagnostics'

if [[ "${ODM_TEST_BROWSER:-0}" == 1 ]]; then
    modules=${ODM_TEST_NODE_MODULES:-"$here/../../client/node_modules"}
    docker run --rm --network "$project"_edge \
        --mount "type=bind,src=$modules,dst=/browser/node_modules,readonly" \
        --mount "type=bind,src=$here/browser-acceptance.mjs,dst=/browser/test.mjs,readonly" \
        --mount "type=bind,src=$secret_dir/login.json,dst=/fixture/login.json,readonly" \
        --mount "type=bind,src=$secret_dir/db-ca.crt,dst=/usr/local/share/ca-certificates/odm-fixture.crt,readonly" \
        --env "ODM_TEST_ORIGIN=$origin" --env "ODM_TEST_GLOSSARY=$glossary" --env "ODM_TEST_PARENT=$parent" \
        "${ODM_TEST_BROWSER_IMAGE:-odm-local:acceptance-browser}" \
        sh -ec 'mkdir -p "$HOME/.pki/nssdb"; certutil -N --empty-password -d "sql:$HOME/.pki/nssdb"; certutil -A -d "sql:$HOME/.pki/nssdb" -n "ODM Fixture CA" -t "C,," -i /usr/local/share/ca-certificates/odm-fixture.crt; node /browser/test.mjs' > "$output/browser.json"
    browser_term=$(json_value term_id < "$output/browser.json")
    login
    [[ $(api "$origin/api/business-terms/$browser_term" | json_value parent_id) == "$parent" ]]
    echo 'PASS Playwright login, static assets, deep links, write and logout through verified TLS'
else
    echo 'NOT RUN Playwright browser scenario (set ODM_TEST_BROWSER=1 with the locked Playwright install)'
fi


# Keep the upstream database outside the catalogue backup so its provider object identities survive a restore.
source_compose() { docker compose --project-name "$source_project" -f "$here/compose.yaml" "$@"; }
source_operator() { source_compose exec -T --user postgres db "$@"; }
source_project=$project-source
source_compose up -d --no-build --wait --wait-timeout 120 db
source_db=$(source_compose ps -q db)
docker network connect --alias source-db "${project}_outbound" "$source_db"
source_operator psql --dbname marketplace --set ON_ERROR_STOP=1 <<'SQL' > "$output/source-fixture.txt"
CREATE SCHEMA odm_fixture AUTHORIZATION odm_migration;
SET ROLE odm_migration;
CREATE TABLE odm_fixture.customers(id int PRIMARY KEY, label text);
CREATE TABLE odm_fixture.orders(id int PRIMARY KEY, customer_id int REFERENCES odm_fixture.customers);
GRANT USAGE ON SCHEMA odm_fixture TO odm_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA odm_fixture TO odm_runtime;
ALTER DEFAULT PRIVILEGES IN SCHEMA odm_fixture GRANT SELECT ON TABLES TO odm_runtime;
SQL
db_operator psql --dbname marketplace -At --set ON_ERROR_STOP=1 <<'SQL' > "$output/runtime-role.txt"
SELECT NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole
   AND NOT has_schema_privilege('odm_runtime','public','CREATE')
   AND has_table_privilege('odm_runtime','public.alembic_version','SELECT')
   AND NOT has_table_privilege('odm_runtime','public.alembic_version','UPDATE')
FROM pg_roles WHERE rolname='odm_runtime';
SQL
grep -qx t "$output/runtime-role.txt"
source=$(api --data-binary "{\"code\":\"acceptance_pg\",\"name\":\"Acceptance PostgreSQL\",\"source_type\":\"postgresql\",\"data_domain_id\":$domain}" "$origin/api/source-systems" | json_value id)
printf '{"connector_type":"postgresql","host":"source-db","port":5432,"database_name":"marketplace","username":"odm_runtime","password":"%s","ssl_mode":"verify-full","is_enabled":true,"connection_options_json":{"schemas":["odm_fixture"]}}' \
    "$(cat "$secret_dir/runtime-password")" > "$secret_dir/connector.json"
api -X PUT --data-binary "@$secret_dir/connector.json" "$origin/api/source-systems/$source/connection" >/dev/null

submit_scan() {
    api -D "$output/scan-request-$1.headers" -H "Idempotency-Key: acceptance-$1" \
        --data-binary '{"schemas":["odm_fixture"]}' "$origin/api/source-systems/$source/sync" | json_value id
}
scan_status() { api "$origin/api/source-systems/$source/sync-runs/$1"; }
await_scan() {
    local run=$1 expected=$2 file=$3 started=$SECONDS state
    while (( SECONDS - started < 150 )); do
        if scan_status "$run" > "$file"; then
            state=$(json_value status < "$file")
            if [[ "$state" == "$expected" ]]; then return 0; fi
            if [[ "$state" == failed || "$state" == cancelled || "$state" == succeeded || "$state" == partially_succeeded ]]; then
                echo "Scan ended in $state, expected $expected" >&2
                return 1
            fi
        fi
        sleep 1
    done
    echo "Scan did not reach $expected within 150 seconds" >&2
    return 1
}

run_id=$(submit_scan initial)
await_scan "$run_id" succeeded "$output/scan-initial.json"
[[ $(json_value tables_discovered < "$output/scan-initial.json") == 2 ]]
[[ $(json_value columns_discovered < "$output/scan-initial.json") == 4 ]]
request_id=$(awk 'tolower($1)=="x-request-id:" {gsub(/\r/, "", $2); print $2}' "$output/scan-request-initial.headers")
[[ -n "$request_id" ]]
compose logs --no-color api | grep -F "$request_id" > "$output/scan-api-correlation.txt"
compose logs --no-color worker | grep -E "\"run_id\"[[:space:]]*:[[:space:]]*$run_id[,}]" > "$output/scan-worker-correlation.txt"
echo 'PASS real queued PostgreSQL scan with two tables and four columns'

# Exercise a scoped External Application credential on a retained API.
application=$(api --data-binary "{\"name\":\"Acceptance scope reader\",\"description\":\"Synthetic\",\"domain_id\":$domain,\"scan_permissions\":[\"catalog_scan_scope_read\"]}" "$origin/api/admin/external-applications" | json_value id)
token=$(api --data-binary '{"expires_at":null}' "$origin/api/admin/external-applications/$application/tokens" | json_value token)
printf 'Authorization: Bearer %s\n' "$token" > "$secret_dir/application.header"
expect_status 200 -H "@$secret_dir/application.header" "$origin/api/application/scan-scope?limit=1"

# Normal bodies reach the application. An over-limit request is refused by the edge.
expect_status 422 -b "$secret_dir/cookies" -H "Origin: $origin" -H 'Content-Type: application/json' \
    --data-binary '{"description":null}' "$origin/api/domains"
python3 - "$secret_dir" <<'PY'
from pathlib import Path
import sys

directory = Path(sys.argv[1])
for name, size in (
    ("oversize-auth.json", 64 * 1024 + 1),
    ("oversize-general.json", 32 * 1024 * 1024 + 1),
):
    with (directory / name).open("wb") as file:
        file.truncate(size)
PY
expect_status 413 -H 'Expect: 100-continue' -H 'Content-Type: application/json' \
    --data-binary "@$secret_dir/oversize-auth.json" "$origin/api/auth/login"
expect_status 413 -H 'Expect: 100-continue' -H 'Content-Type: application/json' \
    --data-binary "@$secret_dir/oversize-general.json" "$origin/api/domains"
expect_status 413 --http1.1 -H 'Transfer-Encoding: chunked' -H 'Content-Type: application/json' \
    -H "Origin: $origin" -b "$secret_dir/cookies" \
    --data-binary "@$secret_dir/oversize-general.json" "$origin/api/domains"
expect_status 403 -b "$secret_dir/cookies" -H 'Origin: https://untrusted.test' \
    -H 'X-Forwarded-Proto: https' -H 'X-Forwarded-Host: untrusted.test' \
    -H 'Content-Type: application/json' --data-binary '{}' "$origin/api/domains"
# Different sign-in routes and claimed peers still share the connection's edge budget.
auth_admission_status() {
    local address=$1
    shift
    status -D "$secret_dir/admission.headers" -H "X-Forwarded-For: $address" "$@"
}
for attempt in {1..18}; do
    address=192.0.2.$attempt
    case $((attempt % 3)) in
        0) code=$(auth_admission_status "$address" "$origin/api/auth/oidc/login") ;;
        1) code=$(auth_admission_status "$address" -H 'Content-Type: application/json' --data-binary '{}' "$origin/auth/login") ;;
        2) code=$(auth_admission_status "$address" -H 'Content-Type: application/json' --data-binary '{}' "$origin/api/auth/register") ;;
    esac
    retry=$(awk 'tolower($1)=="retry-after:" {gsub(/\r/, "", $2); print $2}' "$secret_dir/admission.headers")
    printf '%s %s\n' "$code" "$retry"
done > "$output/edge-rate-status.txt"
grep -qx '429 1' "$output/edge-rate-status.txt"
compose logs --no-color proxy | grep '"admission":"REJECTED"' > "$output/edge-rate-denials.txt"
sleep 3
status -H 'Content-Type: application/json' --data-binary '{}' "$origin/api/auth/login" > "$output/rate-after-drain.txt"
# The application has a separate, longer login window. Check the proxy's decision independently.
compose logs --no-color proxy | grep '"admission":' | tail -1 > "$output/edge-after-drain.txt"
grep -q '"admission":"PASSED"' "$output/edge-after-drain.txt"
echo 'PASS edge request admission for declared and chunked bodies, trusted peer limits, origin protection and recovery'

internal_http() {
    compose exec -T api python -c '
import sys, urllib.request, urllib.error
try:
    with urllib.request.urlopen("http://127.0.0.1:8000/" + sys.argv[1], timeout=6) as result:
        print(result.status)
except urllib.error.HTTPError as error:
    print(error.code)
' "$1"
}
not_ready() { [[ $(internal_http ready) == 503 ]]; }
worker_not_ready() { ! compose exec -T worker /usr/local/bin/odm health worker; }
worker_ready() { compose exec -T worker /usr/local/bin/odm health worker; }
api_ready() { compose exec -T api /usr/local/bin/odm health api; }

api_container=$(compose ps -q api)
api_start=$(docker inspect --format '{{.State.StartedAt}}' "$api_container")
outage=$SECONDS
compose stop db
wait_for 25 not_ready
[[ $(internal_http health) == 200 ]]
wait_for 25 worker_not_ready
edge_failure=$(status -b "$secret_dir/cookies" "$origin/api/auth/me")
[[ "$edge_failure" == 500 || "$edge_failure" == 503 ]]
printf 'outage_detection_seconds=%s\n' "$((SECONDS - outage))" >> "$output/timings.txt"
recover=$SECONDS
compose start db
wait_for 45 api_ready
wait_for 45 worker_ready
[[ $(docker inspect --format '{{.State.StartedAt}}' "$api_container") == "$api_start" ]]
api --data-binary "$(term_json 'Post-outage record')" "$origin/api/business-terms" >/dev/null
resume_id=$(submit_scan post-outage)
await_scan "$resume_id" succeeded "$output/scan-after-outage.json"
[[ $(json_value assets_created < "$output/scan-after-outage.json") == 0 ]]
printf 'database_recovery_and_job_seconds=%s\n' "$((SECONDS - recover))" >> "$output/timings.txt"
echo 'PASS database outage preserved liveness and recovered readiness, writes and scanning'

graceful_worker=$(compose ps -q worker)
compose stop worker
[[ $(docker inspect --format '{{.State.ExitCode}}' "$graceful_worker") == 0 ]]
[[ $(internal_http ready) == 200 ]]
[[ $(api "$origin/api/business-terms/$child" | json_value parent_id) == "$parent" ]]
if worker_ready; then
    echo 'Stopped worker unexpectedly accepted a health probe' >&2
    exit 1
fi
queued=$(submit_scan worker-stopped)
[[ $(scan_status "$queued" | json_value status) == queued ]]
compose up -d --no-deps --no-build worker
await_scan "$queued" succeeded "$output/scan-after-worker-stop.json"
echo 'PASS worker loss leaves catalogue available and a replacement consumes queued work'

# Ensure enough real provider work to interrupt after ownership has been observed.
source_operator psql --dbname marketplace --set ON_ERROR_STOP=1 <<'SQL' >> "$output/source-fixture.txt"
SET ROLE odm_migration;
DO $body$
BEGIN
    FOR n IN 1..16 LOOP
        EXECUTE format('CREATE TABLE odm_fixture.work_%s(id int PRIMARY KEY, payload text)', n);
    END LOOP;
END
$body$;
SQL
inflight=$(submit_scan worker-interrupted)
await_scan "$inflight" running "$output/scan-in-flight.json"
interrupted=$SECONDS
compose exec -T worker python -c '
import os, signal
from pathlib import Path
for proc in Path("/proc").iterdir():
    if not proc.name.isdecimal():
        continue
    try:
        args = (proc / "cmdline").read_bytes().split(b"\0")
    except OSError:
        continue
    if b"scripts.sync_worker" in args:
        os.kill(int(proc.name), signal.SIGSTOP)
        break
else:
    raise SystemExit("scan worker process absent")
'
sleep 6
if compose exec -T -e ODM_WORKER_MAX_IDLE_SECONDS=5 worker /usr/local/bin/odm health worker; then
    echo 'Stalled worker accepted a freshness probe' >&2
    exit 1
fi
[[ $(internal_http ready) == 200 ]]
[[ $(scan_status "$inflight" | json_value status) == running ]]
compose kill -s KILL worker
compose up -d --no-deps --no-build worker
await_scan "$inflight" failed "$output/scan-interrupted.json"
[[ $(json_value error_code < "$output/scan-interrupted.json") == stale_worker ]]
retry=$(submit_scan worker-retry)
await_scan "$retry" succeeded "$output/scan-worker-retry.json"
[[ $(json_value tables_discovered < "$output/scan-worker-retry.json") == 18 ]]
db_operator psql --dbname marketplace -At --set ON_ERROR_STOP=1 \
    -c "SELECT count(*) = count(DISTINCT external_qualified_name) FROM asset WHERE source_system_id=$source AND external_qualified_name IS NOT NULL" > "$output/worker-no-duplicates.txt"
grep -qx t "$output/worker-no-duplicates.txt"
printf 'worker_expiry_retry_seconds=%s\n' "$((SECONDS - interrupted))" >> "$output/timings.txt"
echo 'PASS stalled worker detection, stale lease recovery, retry and duplicate prevention'


# Recreate process containers, then restart all services against retained volumes.
compose up -d --no-deps --no-build --force-recreate api worker
wait_for 45 api_ready
wait_for 45 worker_ready
wait_for 75 login
[[ $(api "$origin/api/business-terms/$child" | json_value parent_id) == "$parent" ]]
compose stop
compose up -d --no-build --wait --wait-timeout 240
wait_for 75 login
[[ $(api "$origin/api/auth/me" | json_value id) == "$actor" ]]
[[ $(api "$origin/api/business-terms/$child" | json_value parent_id) == "$parent" ]]
[[ $(scan_status "$run_id" | json_value status) == succeeded ]]
echo 'PASS identities, term hierarchy and scan history survived recreation and restart'

backup="$secret_dir/catalogue.dump"
# Record catalogue and provider identities before backup so the restore can prove continuity.
catalogue_asset_ids() {
    db_operator psql --dbname marketplace --csv --tuples-only --set ON_ERROR_STOP=1 \
        -c "SELECT id, external_id, external_qualified_name, status FROM asset WHERE source_system_id=$source ORDER BY id"
}
catalogue_asset_ids > "$output/assets-before-restore.txt"
test -s "$output/assets-before-restore.txt"
# Confirm the runbook also carries the authoritative file volume into the restore.
compose exec -T api sh -c 'printf "%s\n" "synthetic ODM evidence" > /var/lib/odm/evidence/acceptance-fixture'
compose exec -T api tar -C /var/lib/odm/evidence -cf - . > "$secret_dir/evidence.tar"
db_operator pg_dump --dbname marketplace --format=custom --no-owner --no-acl > "$backup"
printf 'backup_bytes=%s\n' "$(wc -c < "$backup" | tr -d ' ')" >> "$output/timings.txt"
# All names are test-owned. Stop the original database before the independent restore.
compose stop
original_project=$project
# Remove only containers and networks at this point. Keep the original named volumes until teardown.
compose logs --no-color > "$output/original-compose.log"
docker network disconnect "${project}_outbound" "$source_db"
compose down
project=$original_project-restore
compose up -d --no-build --wait --wait-timeout 120 db
restoring=$SECONDS
db_operator pg_restore --dbname marketplace --role odm_migration --no-owner --no-acl --exit-on-error < "$backup"
compose run --rm --no-deps -T --entrypoint tar api -C /var/lib/odm/evidence -xf - < "$secret_dir/evidence.tar"
compose up -d --no-build --wait --wait-timeout 240
docker network connect --alias source-db "${project}_outbound" "$source_db"
[[ $(compose exec -T api cat /var/lib/odm/evidence/acceptance-fixture) == 'synthetic ODM evidence' ]]
wait_for 75 login
[[ $(api "$origin/api/auth/me" | json_value id) == "$actor" ]]
[[ $(api "$origin/api/business-terms/$child" | json_value parent_id) == "$parent" ]]
[[ $(scan_status "$run_id" | json_value status) == succeeded ]]
catalogue_asset_ids > "$output/assets-after-restore.txt"
diff -u "$output/assets-before-restore.txt" "$output/assets-after-restore.txt"
api --data-binary "$(term_json 'Restored installation record')" "$origin/api/business-terms" >/dev/null

# The separate Source database retains its object identities through catalogue restore.
expected_assets=$(json_value assets_discovered < "$output/scan-worker-retry.json")
for scan_key in restored restored-repeat; do
    scan_output="$output/scan-after-$scan_key.json"
    restored_scan=$(submit_scan "$scan_key")
    await_scan "$restored_scan" succeeded "$scan_output"
    if [[ $(json_value inventory_complete < "$scan_output") != True ||
          $(json_value assets_discovered < "$scan_output") != "$expected_assets" ||
          $(json_value tables_discovered < "$scan_output") != 18 ||
          $(json_value assets_created < "$scan_output") != 0 ||
          $(json_value assets_marked_missing < "$scan_output") != 0 ]]; then
        echo "Expected a complete scan of all $expected_assets fixture assets without identity changes" >&2
        exit 1
    fi
    catalogue_asset_ids > "$output/assets-after-$scan_key-scan.txt"
    diff -u "$output/assets-before-restore.txt" "$output/assets-after-$scan_key-scan.txt"
done
printf 'restore_read_write_and_job_seconds=%s\n' "$((SECONDS - restoring))" >> "$output/timings.txt"
echo 'PASS restore into new volumes with original database stopped'

if [[ -n "${ODM_TEST_BASELINE_IMAGE:-}" ]]; then
    # Verify both running services use the image selected for each release transition.
    record_running_images() {
        local phase=$1 expected actual service
        expected=$(docker image inspect "$ODM_IMAGE" --format '{{.Id}}')
        for service in api worker; do
            actual=$(docker inspect "$(compose ps -q "$service")" --format '{{.Image}}')
            printf '%s %s %s\n' "$phase" "$service" "$actual" >> "$output/release-transition-images.txt"
            [[ "$actual" == "$expected" ]] || return 1
        done
    }
    candidate=$ODM_IMAGE
    docker image inspect "$ODM_TEST_BASELINE_IMAGE" --format '{{.Id}}' > "$output/baseline-image.txt"
    [[ $(cat "$output/baseline-image.txt") != $(docker image inspect "$candidate" --format '{{.Id}}') ]]
    export ODM_IMAGE=$ODM_TEST_BASELINE_IMAGE
    compose up -d --no-deps --no-build --force-recreate api worker
    wait_for 45 api_ready
    wait_for 45 worker_ready
    wait_for 75 login
    record_running_images baseline
    baseline_term=$(api --data-binary "$(term_json 'Baseline release record')" "$origin/api/business-terms" | json_value id)
    db_operator psql --dbname marketplace -At --set ON_ERROR_STOP=1 \
        -c 'SELECT version_num FROM alembic_version ORDER BY version_num' > "$output/baseline-schema.txt"
    upgraded=$SECONDS
    compose stop api worker
    export ODM_IMAGE=$candidate
    compose run --no-deps --rm -T migrate
    db_operator psql --dbname marketplace -At --set ON_ERROR_STOP=1 \
        -c 'SELECT version_num FROM alembic_version ORDER BY version_num' > "$output/candidate-schema.txt"
    compose up -d --no-deps --no-build api worker
    wait_for 45 api_ready
    wait_for 45 worker_ready
    wait_for 75 login
    record_running_images upgraded
    api "$origin/api/business-terms/$baseline_term" >/dev/null
    upgraded_term=$(api --data-binary "$(term_json 'Candidate release record')" "$origin/api/business-terms" | json_value id)
    printf 'upgrade_seconds=%s\n' "$((SECONDS - upgraded))" >> "$output/timings.txt"
    if ! cmp -s "$output/baseline-schema.txt" "$output/candidate-schema.txt"; then
        echo 'Image-only rollback requires a matching schema revision' >&2
        exit 1
    fi
    rollback=$SECONDS
    export ODM_IMAGE=$ODM_TEST_BASELINE_IMAGE
    compose up -d --no-deps --no-build --force-recreate api worker
    wait_for 45 api_ready
    wait_for 45 worker_ready
    wait_for 75 login
    record_running_images rolled-back
    api "$origin/api/business-terms/$upgraded_term" >/dev/null
    api --data-binary "$(term_json 'Rolled-back installation record')" "$origin/api/business-terms" >/dev/null
    rollback_scan=$(submit_scan rollback)
    await_scan "$rollback_scan" succeeded "$output/scan-after-rollback.json"
    [[ $(json_value assets_created < "$output/scan-after-rollback.json") == 0 ]]
    printf 'rollback_read_write_and_job_seconds=%s\n' "$((SECONDS - rollback))" >> "$output/timings.txt"
    echo 'PASS baseline-to-candidate upgrade and same-schema image rollback'
else
    echo 'NOT RUN upgrade and rollback (set ODM_TEST_BASELINE_IMAGE to a distinct validated baseline image)'
fi


api -X POST "$origin/api/auth/logout" >/dev/null
expect_status 401 -b "$secret_dir/cookies" "$origin/api/auth/me"
echo 'PASS logout invalidates the previously issued session'
