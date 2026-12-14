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
	PRIVACY_NOTICE_VERSION,
	find_referrer_id,
	is_valid_organization,
	notify_existing_owner,
	notify_pending_account,
)
from .security import current_actor, current_user, login_required, read_json_object

# Blueprint of the auth routes
bp = Blueprint("auth", __name__, url_prefix="/api/auth")

# Constants
LOGIN_TITLE = "We could not sign you in"
LOGIN_ERROR = "Check your email and password. If you just signed up, your account may still be under review."
SECONDS_PER_MINUTE = 60
MAX_EMAIL_LENGTH = 254
MAX_TOKEN_LENGTH = 100
INVALID_LINK = "This link is not valid anymore."
SIGN_UP_TITLE = "Check your email"
NOTICE_REQUIRED = "Accept the privacy notice to create an account."
SIGN_UP_MESSAGE = "We sent you an email with the next step. If you do not see it, look in your spam folder."


# Insert account and token in one transaction with deadlock retry
@retry_on_deadlock
def _create_account(values: tuple, details: dict) -> str:
	with transaction() as tx:
		account_id = tx.insert(
			"INSERT INTO accounts (name, email, password_hash, role, status, organization, country, referred_by) "
			"VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
			values,
		)
		audit.record(tx, "user_created", "success", None, account_id, details=details)

		# Keep the proof that the person accepted the notice and which version
		audit.record(
			tx, "privacy_accepted", "success", account_id, account_id, details={"version": PRIVACY_NOTICE_VERSION}
		)
		return email_tokens.issue(tx, account_id, verification.PURPOSE)


# Replace the stored hash in one transaction with deadlock retry
@retry_on_deadlock
def _replace_hash(account_id: int, password_hash: str) -> None:
	with transaction() as tx:
		tx.execute("UPDATE accounts SET password_hash = %s WHERE id = %s", (password_hash, account_id))


# Close the browser session and tell whether one existed
def _close_current_session() -> bool:
	token = session.get("sid")
	if token is None:
		return False
	sessions.end(token)
	session.clear()
	return True


# Record a new lock and warn the account owner
def _announce_lock(reservation, email: str, account_id: int | None) -> None:
	login_throttle.record_lock(reservation, email, account_id)
	if reservation.closed_level is not None:
		recovery.warn_of_lock(email, reservation.closed_seconds)


# Record a failed login for the account or the typed email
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


# Answer a locked email with the time left and a Retry-After header
def _locked_response(seconds: int):
	minutes = -(-seconds // SECONDS_PER_MINUTE)
	unit = "minute" if minutes == 1 else "minutes"
	response = jsonify(error=f"Your account is locked for now. Try again in {minutes} {unit}.")
	response.status_code = 429
	response.headers["Retry-After"] = str(seconds)
	return response


# Register a verified personal-data deletion request.
# The retention period starts after password verification.
@bp.post("/privacy/deletion-request")
@login_required
def request_personal_data_deletion():
    user = current_user()
    data = read_json_object()

    # Require explicit confirmation from the account owner.
    if data.get("confirm") is not True:
        abort(400, description="Explicit confirmation is required.")

    current_password = str(data.get("current_password", ""))
    if not current_password or len(current_password) > MAX_PASSWORD_LENGTH:
        abort(400, description="Enter your current password.")

    # The account must have a verified email address.
    account = query(
        """
        SELECT password_hash, email_verified_at
        FROM accounts
        WHERE id = %s
        """,
        (user["id"],),
        one=True,
    )

    if account is None or account["email_verified_at"] is None:
        abort(403, description="A verified email address is required.")

    # Apply the same attempt limit used by password changes.
    reservation = login_throttle.reserve_attempt(user["email"])
    if reservation.seconds_left is not None:
        return _locked_response(reservation.seconds_left)

    # Verify the current password before registering the request.
    if not verify_password(account["password_hash"], current_password):
        audit.record_alone(
            "privacy_deletion_requested",
            "failure",
            user["id"],
            user["id"],
            details={"reason": "incorrect_password"},
        )
        _announce_lock(reservation, user["email"], user["id"])
        abort(403, description="The current password is not correct.")

    login_throttle.clear(user["email"])

    try:
        with transaction() as tx:
            # Prevent a second pending request for the same account.
            pending = tx.query(
                """
                SELECT id, due_at
                FROM privacy_deletion_requests
                WHERE account_id = %s
                  AND processed_at IS NULL
                FOR UPDATE
                """,
                (user["id"],),
                one=True,
            )

            if pending:
                abort(409, description="A deletion request is already pending.")

            # Start the 12-month period after password verification.
            request_id = tx.insert(
                """
                INSERT INTO privacy_deletion_requests
                    (account_id, verified_at, due_at)
                VALUES
                    (%s, UTC_TIMESTAMP(6),
                     DATE_ADD(UTC_TIMESTAMP(6), INTERVAL 12 MONTH))
                """,
                (user["id"],),
            )

            request_data = tx.query(
                """
                SELECT requested_at, verified_at, due_at
                FROM privacy_deletion_requests
                WHERE id = %s
                """,
                (request_id,),
                one=True,
            )

            # Record the successful request in the same transaction.
            audit.record(
                tx,
                "privacy_deletion_requested",
                "success",
                user["id"],
                user["id"],
                details={
                    "request_id": request_id,
                    "retention_months": 12,
                    "due_at": str(request_data["due_at"]),
                },
            )

    except DuplicateError:
        abort(409, description="A deletion request is already pending.")

    return jsonify(
        message="Your personal-data deletion request has been registered.",
        request={
            "id": request_id,
            "requested_at": str(request_data["requested_at"]),
            "verified_at": str(request_data["verified_at"]),
            "due_at": str(request_data["due_at"]),
            "status": "pending",
        },
    ), 201


# Read the optional profile fields and check them
def _read_profile(data: dict) -> tuple:
	organization = str(data.get("organization", "")).strip()
	country = str(data.get("country", "")).strip()
	if organization and not is_valid_organization(organization):
		abort(400, description="The organization name must have 2 to 100 characters.")
	if country and not is_valid_country(country):
		abort(400, description="Choose a country from the list.")

	# An empty field is stored as NULL so the profile counts as incomplete
	return organization or None, country or None


# Return the id of the referrer or None when no code was sent
def _read_referrer_id(data: dict) -> int | None:
	code = str(data.get("referral_code", "")).strip()
	if not code:
		return None
	referrer_id = find_referrer_id(code)
	if referrer_id is None:
		abort(400, description="That referral code is not valid.")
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
		abort(400, description="Choose a valid account type.")

	# Only a clear yes counts and the page is not trusted to ask for it
	if data.get("accepted_terms") is not True:
		abort(400, description=NOTICE_REQUIRED)
	if not name or len(name) > MAX_NAME_LENGTH:
		abort(400, description=f"Enter a name of up to {MAX_NAME_LENGTH} characters.")
	try:
		email = normalize_email(str(data.get("email", "")))
	except InvalidEmailError as error:
		abort(400, description=str(error))
	if not is_acceptable_password(password):
		abort(400, description=PASSWORD_RULES)

	# Name and email words count as guesses for the password
	weakness = find_weakness(password, name, email)
	if weakness:
		abort(400, description=weakness)
	organization, country = _read_profile(data)
	referrer_id = _read_referrer_id(data)

	# The account needs approval only when its role requires it in case.json
	status = "pending" if roles[role]["requires_approval"] else "active"

	# Use one answer for new and existing emails
	answer = jsonify(title=SIGN_UP_TITLE, message=SIGN_UP_MESSAGE)

	# The unique email key stops duplicate sign ups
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
	return jsonify(message="Your email is verified.")


# Send a new link and give the same answer for any email
@bp.post("/resend-verification")
def resend_verification():
	data = read_json_object()
	try:
		email = normalize_email(str(data.get("email", "")))
	except InvalidEmailError as error:
		abort(400, description=str(error))
	verification.resend_link(email)
	return jsonify(message="If your address needs a link, we just sent a new one.")


# Check the credentials and start a session
@bp.post("/login")
def login():
	data = read_json_object()
	email = str(data.get("email", "")).strip().lower()
	password = str(data.get("password", ""))

	# A too long email cannot exist so it has no counter row
	if len(email) > MAX_EMAIL_LENGTH:
		_record_login_failure(None, email, "wrong_credentials")
		return jsonify(title=LOGIN_TITLE, error=LOGIN_ERROR), 401

	account = query(
		"SELECT id, name, email, role, status, password_hash FROM accounts WHERE email = %s",
		(email,),
		one=True,
	)

	# Count with the stored email so equal spellings share one counter
	counted_email = account["email"] if account else email

	# Count the attempt before checking the password
	reservation = login_throttle.reserve_attempt(counted_email)
	if reservation.seconds_left is not None:
		return _locked_response(reservation.seconds_left)

	# Refuse a too long password before the costly hash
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

	# Record a right password on an account that cannot sign in
	if not _may_sign_in(account):
		_record_login_failure(account, email, "not_allowed", reservation)

		# Email the owner only after the right password
		notify_pending_account(account["email"])
		return jsonify(title=LOGIN_TITLE, error=LOGIN_ERROR), 401

	# Replace the stored hash when it was made with older settings
	if needs_rehash(stored_hash):
		_replace_hash(account["id"], hash_password(password))

	# Clear failures and start a new server session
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

	# Close the server session so a copied cookie stops working
	if "sid" in session:
		sessions.end(session["sid"])
	session.clear()
	return jsonify(message="You are signed out.")


# Send a recovery link and give the same answer for any email
@bp.post("/forgot-password")
def forgot_password():
	data = read_json_object()
	try:
		email = normalize_email(str(data.get("email", "")))
	except InvalidEmailError as error:
		abort(400, description=str(error))
	recovery.request_reset(email)
	return jsonify(message="If that address has an account, we sent it an email with a link.")


# Set a new password from the recovery link without a session
@bp.post("/reset-password")
def reset_password():
	data = read_json_object()
	token = str(data.get("token", ""))
	new_password = str(data.get("new_password", ""))
	account = recovery.find_account(token) if token and len(token) <= MAX_TOKEN_LENGTH else None
	if account is None:
		abort(400, description=INVALID_LINK)

	# A refused password keeps the link usable for another try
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
		f"Hello {account['name']}. Your password was reset and all your sessions were closed. "
		"If it was not you, reset it again from the sign in page.",
	)
	recovery.warn_other_admins(account)
	return jsonify(message="Your password was changed. Sign in with the new one.")


# Record a failed password change and any new lock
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

	# Apply the sign up rules and the score of the role
	if not is_acceptable_password(new_password):
		abort(400, description=PASSWORD_RULES)
	weakness = find_weakness(new_password, user["name"], user["email"], min_score=required_score(user["role"]))
	if weakness:
		abort(400, description=weakness)

	# Share the sign in counter so a stolen session cannot guess
	reservation = login_throttle.reserve_attempt(user["email"])
	if reservation.seconds_left is not None:
		return _locked_response(reservation.seconds_left)
	stored_hash = query("SELECT password_hash FROM accounts WHERE id = %s", (user["id"],), one=True)["password_hash"]
	if len(current_password) > MAX_PASSWORD_LENGTH or not verify_password(stored_hash, current_password):
		_record_password_failure(user, reservation)
		abort(403, description="Your current password is not correct.")
	new_session = credentials.change_password(user["id"], stored_hash, hash_password(new_password))
	if new_session is None:
		abort(409, description="Your password changed while we were working on it. Please try again.")

	# Every other session is closed and this browser receives a new one
	login_throttle.clear(user["email"])
	session["sid"] = new_session
	mail.send_later(
		user["email"],
		"Your password was changed",
		f"Hello {user['name']}. Your password was changed and all your sessions were closed. "
		"If it was not you, reset it right away from the sign in page.",
	)
	recovery.warn_other_admins(user)
	return jsonify(message="Password changed. Your other sessions were signed out.")


# Return the account of the signed in user
@bp.get("/me")
@login_required
def me():
	return jsonify(user=current_user())
