#!/bin/bash
set -euo pipefail

# Only the disposable test cluster grants database creation to its application role.
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE slanberg_tests LOGIN CREATEDB NOSUPERUSER NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD 'test-role-only';
ALTER DATABASE slanberg_tests OWNER TO slanberg_tests;
SQL
