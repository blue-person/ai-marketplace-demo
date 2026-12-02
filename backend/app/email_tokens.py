# Import libraries
import hashlib
import secrets

# Import modules
from .db import query

# Constants
TOKEN_BYTES = 32
LIFETIME_SECONDS = {
	"verify_email": 24 * 60 * 60,
	"reset_password": 10 * 60,
	"registration_notice": 60 * 60,
	"lock_notice": 60 * 60,
	"pending_notice": 60 * 60,
}
COOLDOWN_SECONDS = {
	"verify_email": 60,
	"reset_password": 60,
	"registration_notice": 60 * 60,
	"lock_notice": 60 * 60,
	"pending_notice": 60 * 60,
}


# Hash the token so a leaked table cannot be used
def _hash(token: str) -> str:
	return hashlib.sha256(token.encode("utf-8")).hexdigest()


# Create a token or return None during the cooldown
def issue(tx, account_id: int, purpose: str) -> str | None:
	lifetime = LIFETIME_SECONDS[purpose]

	# Both reads lock so requests run one at a time
	tx.query("SELECT id FROM accounts WHERE id = %s FOR UPDATE", (account_id,))
	recent = tx.query(
		"SELECT 1 AS found FROM email_tokens "
		"WHERE account_id = %s AND purpose = %s AND created_at > NOW(3) - INTERVAL %s SECOND LIMIT 1 FOR UPDATE",
		(account_id, purpose, COOLDOWN_SECONDS[purpose]),
		one=True,
	)
	if recent:
		return None
	token = secrets.token_urlsafe(TOKEN_BYTES)
	tx.insert(
		"INSERT INTO email_tokens (token_hash, account_id, purpose, expires_at) "
		"VALUES (%s, %s, %s, NOW(3) + INTERVAL %s SECOND)",
		(_hash(token), account_id, purpose, lifetime),
	)
	return token


# Reserve the right to send a notice without a link
def claim_notice(tx, account_id: int, purpose: str) -> bool:
	return issue(tx, account_id, purpose) is not None


# Spend a valid token once and return its account id or None
def consume(tx, token: str, purpose: str) -> int | None:
	token_hash = _hash(token)

	# One statement checks and marks the token so two uses cannot both succeed
	changed = tx.execute(
		"UPDATE email_tokens SET used_at = NOW(3) "
		"WHERE token_hash = %s AND purpose = %s AND used_at IS NULL AND expires_at > NOW(3)",
		(token_hash, purpose),
	)
	if not changed:
		return None
	return tx.query("SELECT account_id FROM email_tokens WHERE token_hash = %s", (token_hash,), one=True)["account_id"]


# Return the account of a valid token without spending it
def peek(token: str, purpose: str) -> int | None:
	row = query(
		"SELECT account_id FROM email_tokens "
		"WHERE token_hash = %s AND purpose = %s AND used_at IS NULL AND expires_at > NOW(3)",
		(_hash(token), purpose),
		one=True,
	)
	return row["account_id"] if row else None


# Cancel the unused links of an account and count them
def revoke_pending(tx, account_id: int, purpose: str) -> int:
	return tx.execute(
		"UPDATE email_tokens SET used_at = NOW(3) WHERE account_id = %s AND purpose = %s AND used_at IS NULL",
		(account_id, purpose),
	)
