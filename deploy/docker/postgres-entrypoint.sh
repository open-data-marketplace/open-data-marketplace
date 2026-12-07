#!/bin/sh
set -eu

# The upstream entrypoint drops to postgres. libpq requires owner-only key permissions.
install -o postgres -g postgres -m 0600 /run/secrets/db_key /tmp/odm-db.key
install -o postgres -g postgres -m 0644 /run/secrets/db_cert /tmp/odm-db.crt
install -m 0644 /opt/odm-init-source.sh /docker-entrypoint-initdb.d/10-odm.sh
exec docker-entrypoint.sh postgres -c hba_file=/opt/odm-pg_hba.conf -c ssl=on -c ssl_cert_file=/tmp/odm-db.crt -c ssl_key_file=/tmp/odm-db.key
