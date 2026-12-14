-- Accounts of every role with their login data and status
CREATE TABLE IF NOT EXISTS accounts (
    id             BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    name           VARCHAR(120)  NOT NULL,
    email          VARCHAR(254)  NOT NULL,
    password_hash  VARCHAR(255)  NOT NULL,
    -- Valid roles come from the case file
    role           VARCHAR(30)   NOT NULL,
    status         ENUM('pending', 'active', 'rejected', 'suspended') NOT NULL DEFAULT 'pending',
    created_at     TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    deactivated_at TIMESTAMP     NULL DEFAULT NULL,
    CONSTRAINT uq_accounts_email UNIQUE (email),
    INDEX ix_accounts_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;