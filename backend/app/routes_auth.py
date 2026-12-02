# Import libraries
from flask import Blueprint, abort, current_app, jsonify, session

# Import modules
from . import audit, credentials, email_tokens, login_throttle, mail, recovery, sessions, verification
from .countries import is_valid_country
from .db import DuplicateError, query, retry_on_deadlock, transaction
from .email_address import InvalidEmailError, normalize_email
from .passwords import (
	MAX_PASSWORD_LENGTH,
	PASSWORD_RULES,
	find_weakness,
	hash_password,
	is_acceptable_password,
	needs_rehash,
	required_score,
	verify_password,
)
from .rbac import CHANGE_PASSWORD, SIGN_IN, Actor, can, require
from .registration import (
	MAX_NAME_LENGTH,
	find_referrer_id,
	is_valid_organization,
	notify_existing_owner,
	notify_pending_account,
)
from .security import current_actor, current_user, login_required, read_json_object

# Blueprint of the auth routes
bp = Blueprint("auth", __name__, url_prefix="/api/auth")

# Constants
LOGIN_TITLE = "We could not sign you in."
LOGIN_ERROR = (
	"Please check that you entered your credentials correctly, "
	"or check your email in case your account is still under review by our team."
)
SECONDS_PER_MINUTE = 60
MAX_EMAIL_LENGTH = 254
MAX_TOKEN_LENGTH = 100
INVALID_LINK = "The link is not valid or has expired."
SIGN_UP_TITLE = "Check your email"
SIGN_UP_MESSAGE = (
	"We received your request and we sent you an email so you can continue. "
	"If you do not see it, check the spam folder."
)


# Insert the account and its verification token in one transaction and repeat it after a deadlock
@retry_on_deadlock
def _create_account(values: tuple, details: dict) -> str:
	with transaction() as tx:
		account_id = tx.insert(
			"INSERT INTO accounts (name, email, password_hash, role, status, organization, country, referred_by) "
			"VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
			values,
		)
		audit.record(tx, "user_created", "success", None, account_id, details=details)
		return email_tokens.issue(tx, account_id, verification.PURPOSE)


# Replace the stored hash in one transaction and repeat it after a deadlock
@retry_on_deadlock
def _replace_hash(account_id: int, password_hash: str) -> None:
	with transaction() as tx:
		tx.execute("UPDATE accounts SET password_hash = %s WHERE id = %s", (password_hash, account_id))


# Close the session that this browser holds, if any, in the server and in the cookie, and say whether there was one
def _close_current_session() -> bool:
	token = session.get("sid")
	if token is None:
		return False
	sessions.end(token)
	session.clear()
	return True


# Record the lock that a failed attempt closed and warn the owner of the account
def _announce_lock(reservation, email: str, account_id: int | None) -> None:
	login_throttle.record_lock(reservation, email, account_id)
	if reservation.closed_level is not None:
		recovery.warn_of_lock(email, reservation.closed_seconds)


# Record a failed login with the account when it exists and with the typed email when it does not
def _record_login_failure(account: dict | None, email: str, reason: str, reservation=None) -> None:
	audit.record_alone(
		"authn_login_fail",
		"failure",
		None,
		account["id"] if account else None,
		None if account else email[:MAX_EMAIL_LENGTH],
		{"reason": reason},
	)

	# The lock that this failed attempt closed is recorded after it
	if reservation is not None:
		_announce_lock(reservation, email, account["id"] if account else None)


# Answer for an email that is locked with the time that is left and the header that browsers and clients read
def _locked_response(seconds: int):
	minutes = -(-seconds // SECONDS_PER_MINUTE)
	unit = "minute" if minutes == 1 else "minutes"
	response = jsonify(error=f"The account is locked. Try again in {minutes} {unit}.")
	response.status_code = 429
	response.headers["Retry-After"] = str(seconds)
	return response


# Read the optional profile fields and refuse the ones that are not valid
def _read_profile(data: dict) -> tuple:
	organization = str(data.get("organization", "")).strip()
	country = str(data.get("country", "")).strip()
	if organization and not is_valid_organization(organization):
		abort(400, description="The organization must have between 2 and 100 characters.")
	if country and not is_valid_country(country):
		abort(400, description="The country is not valid.")

	# An empty field is stored as NULL so the profile counts as incomplete
	return organization or None, country or None


# Return the id of the referrer or None when no code was sent
def _read_referrer_id(data: dict) -> int | None:
	code = str(data.get("referral_code", "")).strip()
	if not code:
		return None
	referrer_id = find_referrer_id(code)
	if referrer_id is None:
		abort(400, description="The referral code is not valid.")
	return referrer_id


# True when the account is active and its role may sign in
def _may_sign_in(account: dict) -> bool:
	return can(Actor(account["id"], account["role"], account["status"]), SIGN_IN)


# Create an account and send a registration email
@bp.post("/register")
def register():
	data = read_json_object()
	name = str(data.get("name", "")).strip()
	password = str(data.get("password", ""))
	role = str(data.get("role", ""))
	roles = current_app.config["CASE"]["roles"]

	# Only the roles that the case opens to the public can be requested
	if not roles.get(role, {}).get("public_registration"):
		abort(400, description="The account type is not valid.")
	if not name or len(name) > MAX_NAME_LENGTH:
		abort(400, description=f"The name must have between 1 and {MAX_NAME_LENGTH} characters.")
	try:
		email = normalize_email(str(data.get("email", "")))
	except InvalidEmailError as error:
		abort(400, description=str(error))
	if not is_acceptable_password(password):
		abort(400, description=PASSWORD_RULES)

	# The words of the name and the email count as guesses, and the length was checked first
	weakness = find_weakness(password, name, email)
	if weakness:
		abort(400, description=weakness)
	organization, country = _read_profile(data)
	referrer_id = _read_referrer_id(data)

	# The account needs approval only when its role requires it in case.json
	status = "pending" if roles[role]["requires_approval"] else "active"

	# The answer says only what happens next, so it is the same for an email that is new and one that is not
	answer = jsonify(title=SIGN_UP_TITLE, message=SIGN_UP_MESSAGE)

	# The unique key on the email decides which of two simultaneous sign ups wins and the others get the same answer
	try:
		token = _create_account(
			(name, email, hash_password(password), role, status, organization, country, referrer_id),
			{"role": role, "status": status, "referred_by": referrer_id},
		)
	except DuplicateError:
		notify_existing_owner(email)
	else:
		verification.send_link(name, email, token, status)
	return answer, 201


# Accept the link of the verification email and mark the address as verified
@bp.post("/verify-email")
def verify_email():
	data = read_json_object()
	token = str(data.get("token", ""))
	if not token or len(token) > MAX_TOKEN_LENGTH or not verification.verify_email(token):
		abort(400, description=INVALID_LINK)
	return jsonify(message="Your email was verified.")


# Send a new verification link and answer the same whether or not the account exists
@bp.post("/resend-verification")
def resend_verification():
	data = read_json_object()
	try:
		email = normalize_email(str(data.get("email", "")))
	except InvalidEmailError as error:
		abort(400, description=str(error))
	verification.resend_link(email)
	return jsonify(message="If the address needs a link, a new one was sent.")


# Check the credentials and start a session
@bp.post("/login")
def login():
	data = read_json_object()
	email = str(data.get("email", "")).strip().lower()
	password = str(data.get("password", ""))

	# An email longer than the column cannot belong to an account, so it gets no row in the counter
	if len(email) > MAX_EMAIL_LENGTH:
		_record_login_failure(None, email, "wrong_credentials")
		return jsonify(title=LOGIN_TITLE, error=LOGIN_ERROR), 401

	# Search the account by email
	account = query(
		"SELECT id, name, email, role, status, password_hash FROM accounts WHERE email = %s",
		(email,),
		one=True,
	)

	# The counter uses the email stored in the account, so spellings that MySQL treats as equal share it
	counted_email = account["email"] if account else email

	# The attempt is counted before the password is checked, so simultaneous attempts cannot pass the limit
	reservation = login_throttle.reserve_attempt(counted_email)
	if reservation.seconds_left is not None:
		return _locked_response(reservation.seconds_left)

	# A password longer than the maximum cannot be valid, so it is refused before the costly hash
	if len(password) > MAX_PASSWORD_LENGTH:
		_record_login_failure(account, email, "wrong_credentials", reservation)
		return jsonify(title=LOGIN_TITLE, error=LOGIN_ERROR), 401

	# Check the password even when the account does not exist
	stored_hash = account["password_hash"] if account else None
	password_matches = verify_password(stored_hash, password)

	# Every failed login gets the same answer
	if not account or not password_matches:
		_record_login_failure(account, email, "wrong_credentials", reservation)
		return jsonify(title=LOGIN_TITLE, error=LOGIN_ERROR), 401

	# The audit log tells an administrator that the password was right and the account cannot sign in
	if not _may_sign_in(account):
		_record_login_failure(account, email, "not_allowed", reservation)

		# Only the person who knows the password gets the email, so nobody else can fill the inbox of the owner
		notify_pending_account(account["email"])
		return jsonify(title=LOGIN_TITLE, error=LOGIN_ERROR), 401

	# Replace the stored hash when it was made with older settings
	if needs_rehash(stored_hash):
		_replace_hash(account["id"], hash_password(password))

	# A good login forgets the failures and the cookie keeps only the random token of a new server session
	login_throttle.clear(counted_email)
	_close_current_session()
	session.clear()
	session.permanent = True
	session["sid"] = sessions.start(account["id"])
	audit.record_alone("authn_login_success", "success", account["id"], account["id"])

	# Send only the fields the interface needs
	return jsonify(
		user={"id": account["id"], "name": account["name"], "email": account["email"], "role": account["role"]}
	)


# End the session of the current user
@bp.post("/logout")
def logout():
	user = current_user()
	if user is not None:
		audit.record_alone("authn_logout", "success", user["id"], user["id"])

	# The session is closed in the server, so a copy of the cookie stops working
	if "sid" in session:
		sessions.end(session["sid"])
	session.clear()
	return jsonify(message="Signed out.")


# Send a recovery link and answer the same whether or not the account exists
@bp.post("/forgot-password")
def forgot_password():
	data = read_json_object()
	try:
		email = normalize_email(str(data.get("email", "")))
	except InvalidEmailError as error:
		abort(400, description=str(error))
	recovery.request_reset(email)
	return jsonify(message="If the address belongs to an account, an email with a link was sent.")


# Choose a new password with the link of the recovery email and start no session
@bp.post("/reset-password")
def reset_password():
	data = read_json_object()
	token = str(data.get("token", ""))
	new_password = str(data.get("new_password", ""))
	account = recovery.find_account(token) if token and len(token) <= MAX_TOKEN_LENGTH else None
	if account is None:
		abort(400, description=INVALID_LINK)

	# A password that is refused leaves the link alive, so the person can try again
	if not is_acceptable_password(new_password):
		abort(400, description=PASSWORD_RULES)
	weakness = find_weakness(new_password, account["name"], account["email"], min_score=required_score(account["role"]))
	if weakness:
		abort(400, description=weakness)
	account = recovery.reset_password(token, hash_password(new_password))
	if account is None:
		abort(400, description=INVALID_LINK)
	mail.send_later(
		account["email"],
		"Your password was reset",
		f"Hello {account['name']}. The password of your account was reset with the link of an email and every session "
		"was closed. If it was not you, reset it again from the sign in page.",
	)

	# A session of another account in this browser would keep showing that account, so it ends too
	signed_out = _close_current_session()
	message = "Your password was reset. Sign in with the new one."
	if signed_out:
		message = "Your password was reset. We also signed you out of the account that was open in this browser."
	return jsonify(message=message, signed_out=signed_out)


# Record a failed attempt to change the password and the lock that it closed
def _record_password_failure(user: dict, reservation) -> None:
	audit.record_alone(
		"password_change_fail", "failure", user["id"], user["id"], None, {"reason": "wrong_current_password"}
	)
	_announce_lock(reservation, user["email"], user["id"])


# Change the password of the signed in user after checking the current one
@bp.post("/change-password")
@login_required
def change_password():
	require(current_actor(), CHANGE_PASSWORD)
	user = current_user()
	data = read_json_object()
	current_password = str(data.get("current_password", ""))
	new_password = str(data.get("new_password", ""))

	# The new password follows the rules of the sign up, with a higher score for an administrator
	if not is_acceptable_password(new_password):
		abort(400, description=PASSWORD_RULES)
	weakness = find_weakness(new_password, user["name"], user["email"], min_score=required_score(user["role"]))
	if weakness:
		abort(400, description=weakness)

	# The attempt shares the counter of the sign in, so a stolen session cannot guess the current password
	reservation = login_throttle.reserve_attempt(user["email"])
	if reservation.seconds_left is not None:
		return _locked_response(reservation.seconds_left)
	stored_hash = query("SELECT password_hash FROM accounts WHERE id = %s", (user["id"],), one=True)["password_hash"]
	if len(current_password) > MAX_PASSWORD_LENGTH or not verify_password(stored_hash, current_password):
		_record_password_failure(user, reservation)
		abort(403, description="The current password is not correct.")
	new_session = credentials.change_password(user["id"], stored_hash, hash_password(new_password))
	if new_session is None:
		abort(409, description="The password changed while this request was running. Try again.")

	# Every other session is closed and this browser receives a new one
	login_throttle.clear(user["email"])
	session["sid"] = new_session
	mail.send_later(
		user["email"],
		"Your password was changed",
		f"Hello {user['name']}. The password of your account was changed and every session was closed. "
		"If it was not you, ask for a new password from the sign in page right away.",
	)
	return jsonify(message="Your password was changed. The other sessions were closed.")


# Return the account of the signed in user
@bp.get("/me")
@login_required
def me():
	return jsonify(user=current_user())
