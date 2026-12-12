# Import libraries
from functools import wraps
from flask import abort, g, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

# Import modules
from . import audit, sessions
from .api_keys import hash_api_key
from .db import query
from .rbac import LIST_ACCOUNTS, VIEW_SCHEDULES, AccountTarget, Actor, ScheduleTarget, require

# Constants
TARGET_COLUMNS = "id, role, status, organization, country"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
AJAX_HEADER = "X-Requested-With"


# Trust the address that the one proxy in front added and nothing before it
def trust_one_proxy(app) -> None:
	app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)


# Read the account from the database so changes apply at once
def _read_signed_in_user() -> dict | None:
	token = session.get("sid")
	if token is None:
		return None

	# Sessions that are idle or expired have no account
	account_id = sessions.touch(token)
	if account_id is None:
		return None
	user = query("SELECT id, name, email, role, status FROM accounts WHERE id = %s", (account_id,), one=True)

	# A deleted account or one that is not active loses its session
	if user is None or user["status"] != "active":
		return None
	return user


# Return the signed in user and read it once per request
def current_user() -> dict | None:
	if "user" not in g:
		g.user = _read_signed_in_user()
	return g.user


# Return the signed in user as the actor of a permission check
def current_actor() -> Actor:
	user = current_user()
	return Actor(user["id"], user["role"], user["status"])


# Return the JSON body as a dictionary or an empty one
def read_json_object() -> dict:
	body = request.get_json(silent=True)
	return body if isinstance(body, dict) else {}


# Reject requests that have no signed in user
def login_required(view):

	# Check the session before calling the view
	@wraps(view)
	def wrapper(*args, **kwargs):
		if current_user() is None:
			abort(401)
		return view(*args, **kwargs)

	return wrapper


# Return the bearer key from the Authorization header or None
def read_bearer_key(header: str) -> str | None:
	scheme, _, key = header.partition(" ")
	if scheme.lower() != "bearer" or not key.strip():
		return None
	return key.strip()


# Find the active account that owns the key by comparing the hashes
def _read_api_key_user() -> dict | None:
	key = read_bearer_key(request.headers.get("Authorization", ""))
	if key is None:
		return None
	user = query(
		"SELECT a.id, a.name, a.email, a.role, a.status FROM api_keys k "
		"JOIN accounts a ON a.id = k.account_id WHERE k.key_hash = %s",
		(hash_api_key(key),),
		one=True,
	)

	# Read the status on each request so suspension applies at once
	if user is None or user["status"] != "active":
		return None
	return user


# Return the actor of the request API key or None
def api_key_actor() -> Actor | None:
	if "api_user" not in g:
		g.api_user = _read_api_key_user()
	user = g.api_user
	return Actor(user["id"], user["role"], user["status"]) if user else None


# Reject requests that do not carry a valid API key
def api_key_required(view):

	# Check the key before calling the view
	@wraps(view)
	def wrapper(*args, **kwargs):
		if api_key_actor() is None:
			audit.record_alone("authn_api_key_fail", "failure", None)
			abort(401)
		return view(*args, **kwargs)

	return wrapper


# True when the request authenticates with a key in the Authorization header
def _has_key_header() -> bool:
	return "Authorization" in request.headers


# Refuse requests without the header a plain form cannot send
def _require_script_header() -> None:
	if not request.headers.get(AJAX_HEADER):
		abort(403, description=f"The {AJAX_HEADER} header is required.")


# Refuse changes that lack the header or a JSON body
def _require_ajax_request() -> None:
	_require_script_header()
	if request.mimetype != "application/json":
		abort(415, description="The request must be JSON.")


# Check CSRF on changes that do not use a bearer key
def reject_forged_request() -> None:
	if request.method in SAFE_METHODS or read_bearer_key(request.headers.get("Authorization", "")) is not None:
		return
	_require_ajax_request()


# Ask sessions for the header on reads that write
def script_header_required(view):

	# Bearer key requests use no cookie so skip the header
	@wraps(view)
	def wrapper(*args, **kwargs):
		if read_bearer_key(request.headers.get("Authorization", "")) is None:
			_require_script_header()
		return view(*args, **kwargs)

	return wrapper


# Accept the API key of the Authorization header or the session
def key_or_session_required(view):

	# Check who sends the request before calling the view
	@wraps(view)
	def wrapper(*args, **kwargs):
		if _has_key_header():
			if api_key_actor() is None:
				audit.record_alone("authn_api_key_fail", "failure", None)
				abort(401)
		elif current_user() is None:
			abort(401)
		return view(*args, **kwargs)

	return wrapper


# Return the actor of the key or the session
def key_or_session_actor() -> Actor:
	return api_key_actor() if _has_key_header() else current_actor()


# Return the account with that id or None
def find_target(account_id: int) -> AccountTarget | None:
	row = query(f"SELECT {TARGET_COLUMNS} FROM accounts WHERE id = %s", (account_id,), one=True)
	return AccountTarget(**row) if row else None


# Return the account with that email or None
def find_target_by_email(email: str) -> AccountTarget | None:
	row = query(f"SELECT {TARGET_COLUMNS} FROM accounts WHERE email = %s", (email,), one=True)
	return AccountTarget(**row) if row else None


# Load the target account and refuse the actor if not allowed
def authorized_target(actor: Actor, action: str, account_id: int) -> AccountTarget:
	target = find_target(account_id)

	# Actors who cannot list accounts get 403 for missing ids so ids cannot be probed
	if target is None:
		require(actor, LIST_ACCOUNTS)
		abort(404, description="The account was not found.")
	require(actor, action, target)
	return target


# Load the schedule and refuse the actor if not allowed
def authorized_schedule(actor: Actor, action: str, schedule_id: int) -> ScheduleTarget:
	row = query("SELECT id, account_id FROM scheduled_executions WHERE id = %s", (schedule_id,), one=True)

	# Non viewers get 403 for missing ids so ids cannot be probed
	if row is None:
		require(actor, VIEW_SCHEDULES)
		abort(404, description="The schedule was not found.")
	target = ScheduleTarget(**row)
	require(actor, action, target)
	return target
