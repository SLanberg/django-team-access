#!/bin/bash
set -euo pipefail

# The application owns only its database; cluster administration stays separate.
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 \
    --set=app_password="$APP_DATABASE_PASSWORD" --set=app_database="$POSTGRES_DB" <<'SQL'
CREATE ROLE slanberg LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'app_password';
ALTER DATABASE :"app_database" OWNER TO slanberg;
REVOKE ALL ON DATABASE :"app_database" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO slanberg;
SQL
