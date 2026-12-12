# Import libraries
import logging
from flask import Blueprint, abort, current_app, jsonify, request

# Import modules
from . import audit, external_api
from .countries import country_choices
from .db import query, retry_on_deadlock, transaction
from .passwords import PASSWORD_RULES
from .rbac import MANAGE_API_KEY, RENAME_ACCOUNT, VIEW_ACCOUNT
from .registration import MAX_NAME_LENGTH, PRIVACY_NOTICE_VERSION, regenerate_api_key
from .security import authorized_target, current_actor, current_user, login_required, read_json_object

# Log singleton
log = logging.getLogger(__name__)

# Blueprint of the general routes
bp = Blueprint("general", __name__, url_prefix="/api")

# Constants
PUBLIC_ACCOUNT_COLUMNS = "id, name, email, role, status, organization, country, created_at"
OWNER_ACCOUNT_COLUMNS = PUBLIC_ACCOUNT_COLUMNS + ", referral_code"
AVAILABLE_MESSAGE = "The AI service is available."
UNAVAILABLE_MESSAGE = "The AI service is not available."
STATUS_TIMEOUT_SECONDS = 3


# Check that the database is reachable
@bp.get("/health")
def health():
	query("SELECT 1 AS ok", one=True)
	return jsonify(status="ok")


# Return the public settings of the active case
@bp.get("/config")
def public_config():
	case = current_app.config["CASE"]

	# Send only the roles open to public sign up
	registration_roles = [
		{"key": key, "label": role["label"]} for key, role in case["roles"].items() if role["public_registration"]
	]
	return jsonify(
		case=case["key"],
		name=case["name"],
		registration_roles=registration_roles,
		countries=country_choices(),
		password_rules=PASSWORD_RULES,
		privacy_notice_version=PRIVACY_NOTICE_VERSION,
		privacy_contact=current_app.config["SECURITY_CONTACT_EMAIL"],
	)


# Search active accounts by name for a signed in user
@bp.get("/directory")
@login_required
def directory():
	term = request.args.get("q", "")

	# Send the pattern as one parameter and skip robot and system accounts
	results = query(
		"SELECT id, name, role FROM accounts WHERE status = 'active' AND role NOT IN ('bot', 'dispatcher', 'system') AND name LIKE %s ORDER BY name",
		(f"%{term}%",),
	)
	return jsonify(results=results)


# Read the owner profile with the referral code and key prefix
def _owner_account(account_id: int) -> dict:
	account = query(f"SELECT {OWNER_ACCOUNT_COLUMNS} FROM accounts WHERE id = %s", (account_id,), one=True)
	key = query("SELECT key_prefix FROM api_keys WHERE account_id = %s", (account_id,), one=True)
	account["api_key_prefix"] = key["key_prefix"] if key else None
	return account


# Return one account to its owner or an administrator
@bp.get("/accounts/<int:account_id>")
@login_required
def get_account(account_id):
	actor = current_actor()
	authorized_target(actor, VIEW_ACCOUNT, account_id)
	if account_id == actor.id:
		return jsonify(account=_owner_account(account_id))

	# Admins see the public columns of other accounts only
	account = query(f"SELECT {PUBLIC_ACCOUNT_COLUMNS} FROM accounts WHERE id = %s", (account_id,), one=True)
	return jsonify(account=account)


# Rename in one transaction with a lock and deadlock retry
@retry_on_deadlock
def _rename_account(account_id: int, name: str) -> None:
	with transaction() as tx:
		old = tx.query("SELECT name FROM accounts WHERE id = %s FOR UPDATE", (account_id,), one=True)
		tx.execute("UPDATE accounts SET name = %s WHERE id = %s", (name, account_id))
		audit.record(
			tx, "account_renamed", "success", account_id, account_id, details={"from": old["name"], "to": name}
		)


# Update the name of the signed in account and nothing else
@bp.put("/accounts/<int:account_id>")
@login_required
def update_account(account_id):
	authorized_target(current_actor(), RENAME_ACCOUNT, account_id)
	data = read_json_object()
	name = str(data.get("name", "")).strip()
	if not name or len(name) > MAX_NAME_LENGTH:
		abort(400, description=f"The name must have between 1 and {MAX_NAME_LENGTH} characters.")
	_rename_account(account_id, name)
	return jsonify(account=_owner_account(account_id))


# Replace the API key and return the new one once
@bp.post("/accounts/<int:account_id>/api-key")
@login_required
def create_api_key(account_id):
	authorized_target(current_actor(), MANAGE_API_KEY, account_id)
	api_key = regenerate_api_key(account_id)
	if api_key is None:
		abort(403, description="Only active accounts have an API key.")
	return jsonify(api_key=api_key.key, api_key_prefix=api_key.prefix), 201


# Return the problem text or None when the API answers
def _external_api_problem() -> str | None:
	try:
		if current_app.config["CASE"]["key"] == "healthsync":
			response = external_api.get(
				external_api.url("dataPoints"),
				params={"schema": "heart-rate", "user": current_user()["id"], "days": 1},
				timeout=STATUS_TIMEOUT_SECONDS,
			)
			return None if response.ok else f"HTTP {response.status_code}"

		# Asking for the list of models generates no text
		external_api.list_models(timeout=STATUS_TIMEOUT_SECONDS)
	except external_api.ExternalApiError as error:
		return str(error)
	return None


# Report if the API answers without showing details
@bp.get("/external-api/status")
@login_required
def external_api_status():
	problem = _external_api_problem()

	# Keep the reason in the log of the server
	if problem:
		log.warning("The external API is not available. %s", problem)
	message = UNAVAILABLE_MESSAGE if problem else AVAILABLE_MESSAGE
	return jsonify(available=problem is None, message=message)
