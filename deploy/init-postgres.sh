#!/bin/sh
set -eu

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set=ON_ERROR_STOP=1 <<'SQL'
\getenv app_password POSTGRES_APP_PASSWORD
CREATE ROLE verse_showdown LOGIN PASSWORD :'app_password';
ALTER DATABASE verse_showdown OWNER TO verse_showdown;
REVOKE CONNECT ON DATABASE verse_showdown FROM PUBLIC;
SQL
