# Import libraries
from flask import current_app

# Import modules
from . import audit, background, email_tokens, mail
from .db import retry_on_deadlock, transaction

# Constants
PURPOSE = "verify_email"
AFTER_VERIFYING = {
	"pending": "Then we will review your account and email you once it is approved.",
	"active": "Then you can sign in.",
}


# Put the token after the hash sign so browsers never send it
def link(token: str) -> str:
	return f"{current_app.config['PUBLIC_URL']}/verify#{token}"


# Build the subject and body of the link email
def _message(name: str, token: str, status: str) -> tuple:
	closing = AFTER_VERIFYING.get(status, "")
	body = (
		f"Hello {name},\n\n"
		"Thanks for signing up. Please confirm your email address by opening this link.\n\n"
		f"{link(token)}\n\n"
		f"The link works once and expires in 24 hours. {closing}\n\n"
		"If you did not sign up, you can ignore this email."
	)
	return "Verify your email", body


# Send the verification link in a thread
def send_link(name: str, email: str, token: str, status: str):
	return mail.send_later(email, *_message(name, token, status))


# Spend the token and mark the email verified in one transaction
@retry_on_deadlock
def verify_email(token: str) -> bool:
	with transaction() as tx:
		account_id = email_tokens.consume(tx, token, PURPOSE)
		if account_id is None:
			return False

		# A second valid link changes nothing
		changed = tx.execute(
			"UPDATE accounts SET email_verified_at = NOW() WHERE id = %s AND email_verified_at IS NULL",
			(account_id,),
		)
		if changed:
			audit.record(tx, "email_verified", "success", account_id, account_id)
		return True


# Create a token only for an unverified account
@retry_on_deadlock
def _new_token(email: str) -> tuple | None:
	with transaction() as tx:
		account = tx.query(
			"SELECT id, name, status, email_verified_at FROM accounts WHERE email = %s FOR UPDATE", (email,), one=True
		)
		if account is None or account["email_verified_at"] is not None:
			return None
		token = email_tokens.issue(tx, account["id"], PURPOSE)
		return (account["name"], token, account["status"]) if token else None


# Send the new link after the commit when a token was issued
def _send_new_link(email: str) -> None:
	created = _new_token(email)
	if created is not None:
		name, token, status = created
		mail.send(email, *_message(name, token, status))


# Run the request in a thread for a uniform response
def resend_link(email: str) -> None:
	background.run_later(_send_new_link, email)
