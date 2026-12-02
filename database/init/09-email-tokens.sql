-- Proof of email ownership and one-time links sent by email

-- Empty until the owner opens the verification link
ALTER TABLE accounts ADD COLUMN email_verified_at TIMESTAMP NULL;

-- Only token hashes are stored and notice rows keep the cooldown
CREATE TABLE email_tokens (
    token_hash  CHAR(64)        NOT NULL PRIMARY KEY,
    account_id  BIGINT UNSIGNED NOT NULL,
    purpose     ENUM('verify_email', 'reset_password', 'registration_notice', 'lock_notice', 'pending_notice') NOT NULL,
    created_at  TIMESTAMP(3)    NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    expires_at  TIMESTAMP(3)    NOT NULL,
    -- Set by the one statement that accepts the token so reuse finds it taken
    used_at     TIMESTAMP(3)    NULL,
    CONSTRAINT fk_email_tokens_account FOREIGN KEY (account_id) REFERENCES accounts (id),
    CONSTRAINT ck_email_tokens_expiry CHECK (expires_at > created_at),
    -- Serves the cooldown lookup by account and purpose
    INDEX ix_email_tokens_account (account_id, purpose, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
