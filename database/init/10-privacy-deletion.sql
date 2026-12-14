
-- Verified personal-data deletion requests.
-- A request becomes eligible only after due_at and before processing.

CREATE TABLE IF NOT EXISTS privacy_deletion_requests (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    account_id BIGINT UNSIGNED NOT NULL,
    requested_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    verified_at TIMESTAMP(6) NOT NULL,
    due_at TIMESTAMP(6) NOT NULL,
    processed_at TIMESTAMP(6) NULL,

    -- Only one unprocessed request per account.
    active_account_id BIGINT UNSIGNED
        GENERATED ALWAYS AS (
            CASE
                WHEN processed_at IS NULL THEN account_id
                ELSE NULL
            END
        ) STORED,

    CONSTRAINT fk_privacy_deletion_account
        FOREIGN KEY (account_id) REFERENCES accounts(id),

    CONSTRAINT uq_privacy_deletion_active_account
        UNIQUE (active_account_id),

    CONSTRAINT ck_privacy_deletion_dates
        CHECK (due_at >= verified_at),

    INDEX ix_privacy_deletion_due (due_at, processed_at),
    INDEX ix_privacy_deletion_account (account_id, id)
) ENGINE=InnoDB
  DEFAULT CHARSET=utf8mb4
  COLLATE=utf8mb4_0900_ai_ci;
