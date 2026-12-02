# Import modules
from . import audit, email_tokens, sessions
from .db import retry_on_deadlock, transaction


# Replace the hash if unchanged and return a new session or None
@retry_on_deadlock
def change_password(account_id: int, checked_hash: str, new_hash: str) -> str | None:

	# The condition on the old hash makes two simultaneous changes end with one winner
	with transaction() as tx:
		changed = tx.execute(
			"UPDATE accounts SET password_hash = %s WHERE id = %s AND password_hash = %s",
			(new_hash, account_id, checked_hash),
		)
		if not changed:
			return None

		# Cancel unused reset links and end sessions in the same commit
		email_tokens.revoke_pending(tx, account_id, "reset_password")
		audit.record(tx, "password_changed", "success", account_id, account_id)
		return sessions.replace_all(tx, account_id)
