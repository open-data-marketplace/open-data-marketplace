#!/bin/sh
set -eu
# psql quotes password data on the server side without placing it on the process command line.
ODM_RUNTIME_PASSWORD=$(cat /run/secrets/runtime_password)
ODM_MIGRATION_PASSWORD=$(cat /run/secrets/migration_password)
export ODM_RUNTIME_PASSWORD ODM_MIGRATION_PASSWORD
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set ON_ERROR_STOP=1 <<'SQL'
\getenv runtime_password ODM_RUNTIME_PASSWORD
\getenv migration_password ODM_MIGRATION_PASSWORD
CREATE ROLE odm_migration LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'migration_password';
CREATE ROLE odm_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'runtime_password';
ALTER DATABASE marketplace OWNER TO odm_migration;
REVOKE CONNECT ON DATABASE marketplace FROM PUBLIC;
GRANT CONNECT ON DATABASE marketplace TO odm_runtime;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO odm_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE odm_migration IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO odm_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE odm_migration IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO odm_runtime;
SQL
