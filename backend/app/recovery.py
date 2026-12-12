# Import libraries
from datetime import UTC, datetime
from flask import current_app

# Import modules
from . import audit, background, email_tokens, login_throttle, mail, sessions
from .db import query, retry_on_deadlock, transaction
from .rbac import SIGN_IN, Actor, can

# Constants
PURPOSE = "reset_password"
LOCK_PURPOSE = "lock_notice"
RECOVERABLE_STATUSES = ("pending", "active")
SECONDS_PER_MINUTE = 60
ACCOUNT_COLUMNS = "id, name, email, role, status"


# Put the token after the hash sign so browsers never send it
def link(token: str) -> str:
	return f"{current_app.config['PUBLIC_URL']}/reset-password#{token}"


# True when the account may sign in and is pending or active
def _may_recover(account: dict) -> bool:
	return account["status"] in RECOVERABLE_STATUSES and can(Actor(account["id"], account["role"], "active"), SIGN_IN)


# Create a token only for a verified account that may sign in
@retry_on_deadlock
def _new_token(email: str) -> tuple | None:
	with transaction() as tx:
		account = tx.query(
			f"SELECT {ACCOUNT_COLUMNS}, email_verified_at FROM accounts WHERE email = %s FOR UPDATE", (email,), one=True
		)
		if account is None or account["email_verified_at"] is None or not _may_recover(account):
			return None
		token = email_tokens.issue(tx, account["id"], PURPOSE)
		if token is None:
			return None
		audit.record(tx, "password_reset_requested", "success", account["id"], account["id"])
		return account["name"], token


# Send the link after the commit when a token was issued
def _send_link(email: str) -> None:
	created = _new_token(email)
	if created is not None:
		name, token = created
		mail.send(
			email,
			"Reset your password",
			f"Hello {name},\n\nOpen this link to choose a new password. It works once and expires in 10 minutes.\n\n"
			f"{link(token)}\n\nIf you did not ask for it, ignore this email and your password will stay the same.",
		)


# Run the request in a thread for a uniform response
def request_reset(email: str) -> None:
	background.run_later(_send_link, email)


# Return the account of a valid link without spending it
def find_account(token: str) -> dict | None:
	account_id = email_tokens.peek(token, PURPOSE)
	if account_id is None:
		return None
	account = query(f"SELECT {ACCOUNT_COLUMNS} FROM accounts WHERE id = %s", (account_id,), one=True)
	return account if account and _may_recover(account) else None


# Spend the link and replace the password in one transaction
@retry_on_deadlock
def reset_password(token: str, new_hash: str) -> dict | None:
	with transaction() as tx:
		account_id = email_tokens.consume(tx, token, PURPOSE)
		if account_id is None:
			return None
		account = tx.query(f"SELECT {ACCOUNT_COLUMNS} FROM accounts WHERE id = %s FOR UPDATE", (account_id,), one=True)
		if not _may_recover(account):
			return None
		tx.execute("UPDATE accounts SET password_hash = %s WHERE id = %s", (new_hash, account_id))

		# Other links sessions and the email lock end with the old password
		email_tokens.revoke_pending(tx, account_id, PURPOSE)
		sessions.end_all(tx, account_id)
		login_throttle.clear_in(tx, account["email"])
		audit.record(tx, "password_reset", "success", account_id, account_id)
		return account


# Email the other active administrators about the reset
def _send_admin_warnings(account: dict) -> None:
	others = query(
		"SELECT name, email FROM accounts WHERE role = 'admin' AND status = 'active' AND id <> %s ORDER BY id",
		(account["id"],),
	)
	moment = datetime.now(UTC).strftime("%Y-%m-%d at %H:%M UTC")
	for other in others:
		mail.send(
			other["email"],
			"Administrator password changed",
			f"Hello {other['name']},\n\n"
			f"You are receiving this message because the administrator {account['name']} changed their password "
			f"on {moment}.\n\n"
			"If this was expected, you can ignore this message. If it was not, contact the team in charge "
			"and check the audit log for that date and time.",
		)


# Warn the other administrators in a thread when an administrator password was reset
def warn_other_admins(account: dict) -> None:
	if account["role"] == "admin":
		background.run_later(_send_admin_warnings, account)


# Reserve one lock notice per hour for a verified account
@retry_on_deadlock
def _claim_lock_notice(email: str, seconds: int) -> str | None:
	with transaction() as tx:
		account = tx.query(
			f"SELECT {ACCOUNT_COLUMNS}, email_verified_at FROM accounts WHERE email = %s FOR UPDATE", (email,), one=True
		)
		if account is None or account["email_verified_at"] is None or not _may_recover(account):
			return None
		if not email_tokens.claim_notice(tx, account["id"], LOCK_PURPOSE):
			return None
		audit.record(tx, "lock_notice_sent", "success", None, account["id"], details={"seconds": seconds})
		return account["name"]


# Tell the owner about the lock without a token in the email
def _send_lock_notice(email: str, seconds: int) -> None:
	name = _claim_lock_notice(email, seconds)
	if name is not None:
		minutes = -(-seconds // SECONDS_PER_MINUTE)
		mail.send(
			email,
			"Your account was locked",
			f"Hello {name}. Your account was locked for {minutes} minutes after too many failed sign in attempts. "
			"If it was you, you can wait or reset your password. "
			f"If it was not you, reset your password now at {current_app.config['PUBLIC_URL']}/forgot-password",
		)


# Warn the owner in a thread so sign in takes the same time
def warn_of_lock(email: str, seconds: int) -> None:
	background.run_later(_send_lock_notice, email, seconds)
