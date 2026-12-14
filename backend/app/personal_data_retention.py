"""Controlled anonymization of personal account data.

An account is eligible only when it has an explicit, expired
personal-data deletion request. Suspension alone is not sufficient.

Financial records, account identifiers and audit event identifiers
are preserved. Foreign-key relationships remain valid.

Audit events remain immutable and are handled exclusively by the
audit retention process.
"""

from .db import query, retry_on_deadlock, transaction


ANONYMIZED_TEXT = "[Contenido anonimizado]"
ANONYMIZED_FAILURE = "anonymized"


def preview_expired_requests() -> int:
    """Count deletion requests whose retention period has expired."""
    row = query(
        """
        SELECT COUNT(*) AS total
        FROM privacy_deletion_requests
        WHERE due_at <= UTC_TIMESTAMP()
          AND processed_at IS NULL
        """,
        one=True,
    )
    return int(row["total"])


@retry_on_deadlock
def anonymize_account(account_id: int) -> bool:
    """Anonymize an eligible account in a single transaction."""

    with transaction() as tx:
        request = tx.query(
            """
            SELECT id
            FROM privacy_deletion_requests
            WHERE account_id = %s
              AND due_at <= UTC_TIMESTAMP()
              AND processed_at IS NULL
            ORDER BY due_at, id
            LIMIT 1
            FOR UPDATE
            """,
            (account_id,),
            one=True,
        )

        if not request:
            return False

        account = tx.query(
            """
            SELECT id
            FROM accounts
            WHERE id = %s
              AND role <> 'system'
            FOR UPDATE
            """,
            (account_id,),
            one=True,
        )

        if not account:
            return False

        # Revoke active server-side sessions.
        tx.execute(
            """
            UPDATE sessions
            SET revoked_at = COALESCE(revoked_at, UTC_TIMESTAMP(6))
            WHERE account_id = %s
              AND revoked_at IS NULL
            """,
            (account_id,),
        )

        # Invalidate outstanding email verification and recovery tokens.
        tx.execute(
            """
            UPDATE email_tokens
            SET used_at = COALESCE(used_at, UTC_TIMESTAMP(3))
            WHERE account_id = %s
              AND used_at IS NULL
            """,
            (account_id,),
        )

        # Revoke API keys without deleting their account relationship.
        tx.execute(
            """
            UPDATE api_keys
            SET key_hash = SHA2(CONCAT('revoked-api-key:', account_id), 256),
                key_prefix = 'REVOKED'
            WHERE account_id = %s
            """,
            (account_id,),
        )

        # Cancel the account's schedules and anonymize their prompts.
        # Preserve schedule IDs and historical execution references.
        tx.execute(
            """
            UPDATE scheduled_executions
            SET prompt = %s,
                status = CASE
                    WHEN status IN ('active', 'paused') THEN 'cancelled'
                    ELSE status
                END,
                pause_reason = NULL
            WHERE account_id = %s
            """,
            (ANONYMIZED_TEXT, account_id),
        )

        # Anonymize prompts and responses belonging to the account.
        # Keep values compatible with the execution CHECK constraints.
        tx.execute(
            """
            UPDATE executions
            SET prompt = %s,
                response = CASE
                    WHEN status = 'completed' THEN %s
                    ELSE response
                END,
                failure_reason = CASE
                    WHEN status = 'failed' THEN %s
                    ELSE failure_reason
                END
            WHERE account_id = %s
            """,
            (
                ANONYMIZED_TEXT,
                ANONYMIZED_TEXT,
                ANONYMIZED_FAILURE,
                account_id,
            ),
        )

        # Audit events are immutable.
        # Their retention and deletion remain the responsibility
        # of the dedicated audit retention process.

        # Replace identifying account fields while preserving the account ID,
        # role, balance and references used by financial records.
        changed = tx.execute(
            """
            UPDATE accounts
            SET name = %s,
                email = %s,
                password_hash = %s,
                status = 'suspended',
                organization = NULL,
                country = NULL,
                referral_code = NULL,
                referred_by = NULL,
                email_verified_at = NULL,
                deactivated_at = COALESCE(
                    deactivated_at,
                    UTC_TIMESTAMP()
                ),
                updated_at = UTC_TIMESTAMP()
            WHERE id = %s
              AND role <> 'system'
            """,
            (
                f"Cuenta anonimizada {account_id}",
                f"anon-{account_id}@example.invalid",
                f"!ANONYMIZED-{account_id}!",
                account_id,
            ),
        )

        if changed != 1:
            raise RuntimeError(
                f"No se pudo anonimizar la cuenta {account_id}"
            )

        # Mark the request as processed only after all changes succeed.
        processed = tx.execute(
            """
            UPDATE privacy_deletion_requests
            SET processed_at = UTC_TIMESTAMP()
            WHERE id = %s
              AND processed_at IS NULL
            """,
            (request["id"],),
        )

        if processed != 1:
            raise RuntimeError(
                f"No se pudo cerrar la solicitud {request['id']}"
            )

        return True

