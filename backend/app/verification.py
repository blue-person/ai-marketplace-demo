# Import libraries
from flask import current_app

# Import modules
from . import audit, background, email_tokens, mail
from .db import retry_on_deadlock, transaction

# Constants
PURPOSE = "verify_email"
AFTER_VERIFYING = {
	"pending": "After that, your account will be reviewed and we will email you when it is approved.",
	"active": "After that, you can sign in.",
}


# Build the address of the page that reads the token, which travels after the # so browsers never send it to a server
def link(token: str) -> str:
	return f"{current_app.config['PUBLIC_URL']}/verify#{token}"


# Build the subject and the text of the email that carries the link
def _message(name: str, token: str, status: str) -> tuple:
	closing = AFTER_VERIFYING.get(status, "")
	body = (
		f"Hello {name},\n\n"
		"Thank you for signing up. Please verify your email address by opening this link:\n\n"
		f"{link(token)}\n\n"
		f"The link works once and expires in 24 hours. {closing}\n\n"
		"If you did not sign up, you can ignore this email."
	)
	return "Verify your email", body


# Send the link that proves the owner controls the address, in a thread
def send_link(name: str, email: str, token: str, status: str):
	return mail.send_later(email, *_message(name, token, status))


# Mark the email as verified in the same transaction that spends the token and return False when the link is not valid
@retry_on_deadlock
def verify_email(token: str) -> bool:
	with transaction() as tx:
		account_id = email_tokens.consume(tx, token, PURPOSE)
		if account_id is None:
			return False

		# A second valid link of an account that is already verified changes nothing
		changed = tx.execute(
			"UPDATE accounts SET email_verified_at = NOW() WHERE id = %s AND email_verified_at IS NULL",
			(account_id,),
		)
		if changed:
			audit.record(tx, "email_verified", "success", account_id, account_id)
		return True


# Create a token for an account that exists and is not verified and return None for any other email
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


# Create the token and send the link after the commit when the account needs one and the cooldown allows it
def _send_new_link(email: str) -> None:
	created = _new_token(email)
	if created is not None:
		name, token, status = created
		mail.send(email, *_message(name, token, status))


# Do the whole request in a thread, so the answer takes the same time for every email and shows no account
def resend_link(email: str) -> None:
	background.run_later(_send_new_link, email)
