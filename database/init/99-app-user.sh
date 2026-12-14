#!/bin/bash

# Run in a subshell so the options of the image do not leak out
(
    set -euo pipefail

    # Refuse values that would break the statements below
    if [[ ! "${DB_USER:-}" =~ ^[A-Za-z0-9_]+$ ]]; then
        echo "DB_USER must be set and use only letters, numbers and underscores" >&2
        exit 1
    fi
    if [[ -z "${DB_PASSWORD:-}" || "$DB_PASSWORD" == *"'"* || "$DB_PASSWORD" == *'\'* ]]; then
        echo "DB_PASSWORD must be set and must not contain quotes or backslashes" >&2
        exit 1
    fi

    # Append-only tables get no UPDATE so their rows cannot change
    mysql -uroot -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE" <<SQL
CREATE USER '${DB_USER}'@'%' IDENTIFIED BY '${DB_PASSWORD}';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.accounts TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.api_keys TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.agents TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.executions TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.scheduled_executions TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON ${MYSQL_DATABASE}.login_throttle TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.sessions TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.email_tokens TO '${DB_USER}'@'%';
GRANT SELECT, INSERT ON ${MYSQL_DATABASE}.transfers TO '${DB_USER}'@'%';
GRANT SELECT, INSERT ON ${MYSQL_DATABASE}.ledger_entries TO '${DB_USER}'@'%';
GRANT SELECT, INSERT ON ${MYSQL_DATABASE}.audit_events TO '${DB_USER}'@'%';
GRANT SELECT, INSERT, UPDATE ON ${MYSQL_DATABASE}.privacy_deletion_requests TO '${DB_USER}'@'%';
SQL
)
