-- Proof that the owner controls the email, and the one-time links sent to it

-- NULL until the owner opens the link of the verification email
ALTER TABLE accounts ADD COLUMN email_verified_at TIMESTAMP NULL;

-- Only the hash of each token is stored, like the sessions and the API keys
-- The notice purposes hold a row that nobody receives, so the cooldown of an email that sends no link is kept in one place
CREATE TABLE email_tokens (
    token_hash  CHAR(64)        NOT NULL PRIMARY KEY,
    account_id  BIGINT UNSIGNED NOT NULL,
    purpose     ENUM('verify_email', 'reset_password', 'registration_notice', 'lock_notice', 'pending_notice') NOT NULL,
    created_at  TIMESTAMP(3)    NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    expires_at  TIMESTAMP(3)    NOT NULL,
    -- Set by the one statement that accepts the token, so a second use finds it already taken
    used_at     TIMESTAMP(3)    NULL,
    CONSTRAINT fk_email_tokens_account FOREIGN KEY (account_id) REFERENCES accounts (id),
    CONSTRAINT ck_email_tokens_expiry CHECK (expires_at > created_at),
    -- Serves the cooldown, which looks for the newest token of an account and a purpose
    INDEX ix_email_tokens_account (account_id, purpose, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
