# Import libraries
from flask import current_app

# Import modules
from . import audit, background, email_tokens, mail
from .db import retry_on_deadlock, transaction

# Constants
PURPOSE = "verify_email"


# Build the address of the page that reads the token, which travels after the # so browsers never send it to a server
def link(token: str) -> str:
	return f"{current_app.config['PUBLIC_URL']}/verify#{token}"


# Build the subject and the text of the email that carries the link
def _message(name: str, token: str, note: str) -> tuple:
	body = f"Hello {name}. {note}Open this link to verify your email. It works once and lasts one day.\n\n{link(token)}"
	return "Verify your email", body


# Send the link that proves the owner controls the address, in a thread
def send_link(name: str, email: str, token: str, note: str = ""):
	return mail.send_later(email, *_message(name, token, note))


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
			"SELECT id, name, email_verified_at FROM accounts WHERE email = %s FOR UPDATE", (email,), one=True
		)
		if account is None or account["email_verified_at"] is not None:
			return None
		token = email_tokens.issue(tx, account["id"], PURPOSE)
		return (account["name"], token) if token else None


# Create the token and send the link after the commit when the account needs one and the cooldown allows it
def _send_new_link(email: str) -> None:
	created = _new_token(email)
	if created is not None:
		name, token = created
		mail.send(email, *_message(name, token, ""))


# Do the whole request in a thread, so the answer takes the same time for every email and shows no account
def resend_link(email: str) -> None:
	background.run_later(_send_new_link, email)
