# Import libraries
import secrets
from decimal import Decimal
from flask import current_app

# Import modules
from . import audit, background, email_tokens, mail
from .api_keys import NewApiKey, new_api_key
from .countries import is_valid_country
from .db import query, retry_on_deadlock, transaction

# Constants
REFERRAL_BONUS = Decimal("5.00")
MAX_REFERRAL_BONUSES = 5
MAX_NAME_LENGTH = 120
MIN_ORGANIZATION_LENGTH = 2
MAX_ORGANIZATION_LENGTH = 100
REFERRAL_CODE_BYTES = 8
NOTICE_PURPOSE = "registration_notice"
PENDING_PURPOSE = "pending_notice"
APPROVED = "approved"
NOT_PENDING = "not_pending"
EMAIL_NOT_VERIFIED = "email_not_verified"
APPROVAL_REFUSALS = {
	NOT_PENDING: "The registration is not pending.",
	EMAIL_NOT_VERIFIED: "The email of the account is not verified.",
}
REJECTION_REASONS = {
	"incomplete_profile": "Incomplete profile",
	"duplicate_account": "Duplicate account",
	"unverifiable_information": "Unverifiable information",
	"other": "Other",
}


# True when the organization has a length that the profile accepts
def is_valid_organization(text: str) -> bool:
	return MIN_ORGANIZATION_LENGTH <= len(text.strip()) <= MAX_ORGANIZATION_LENGTH


# A profile is complete when the organization and the country are filled and valid
def is_profile_complete(account: dict) -> bool:
	organization = account.get("organization") or ""
	country = account.get("country") or ""
	return is_valid_organization(organization) and is_valid_country(country)


# Return the id of the active account that owns the referral code or None
def find_referrer_id(code: str) -> int | None:
	row = query("SELECT id FROM accounts WHERE referral_code = %s AND status = 'active'", (code,), one=True)
	return row["id"] if row else None


# List the pending accounts with the referrer, the result of the profile check and whether the email is verified
def pending_registrations() -> list[dict]:
	rows = query(
		"SELECT a.id, a.name, a.email, a.role, a.organization, a.country, a.created_at, "
		"a.email_verified_at IS NOT NULL AS email_verified, r.email AS referrer_email "
		"FROM accounts a LEFT JOIN accounts r ON r.id = a.referred_by "
		"WHERE a.status = 'pending' ORDER BY a.id"
	)
	for row in rows:
		row["profile_complete"] = is_profile_complete(row)
		row["email_verified"] = bool(row["email_verified"])
	return rows


# List the pending accounts with a verified email and only the profile fields the robot reads
def pending_profiles() -> list[dict]:
	return query(
		"SELECT id, organization, country FROM accounts "
		"WHERE status = 'pending' AND email_verified_at IS NOT NULL ORDER BY id"
	)


# Lock the accounts in the order of their ids so two transactions cannot deadlock
def _lock_accounts(tx, account_ids: list[int]) -> dict:
	ids = sorted(set(account_ids))

	# Only the placeholders are joined and the ids travel as parameters
	placeholders = ", ".join(["%s"] * len(ids))
	rows = tx.query(
		f"SELECT id, name, email, status, email_verified_at FROM accounts WHERE id IN ({placeholders}) ORDER BY id FOR UPDATE",
		tuple(ids),
	)
	return {row["id"]: row for row in rows}


# Save the hash of the key and replace the previous one so only one key stays valid
def _store_api_key(tx, account_id: int, api_key: NewApiKey) -> None:
	tx.execute(
		"INSERT INTO api_keys (account_id, key_hash, key_prefix) VALUES (%s, %s, %s) AS new "
		"ON DUPLICATE KEY UPDATE key_hash = new.key_hash, key_prefix = new.key_prefix, created_at = CURRENT_TIMESTAMP",
		(account_id, api_key.key_hash, api_key.prefix),
	)


# Pay the bonus to an active referrer that has not reached the limit
def _pay_referral_bonus(tx, referrer: dict, referred_id: int, reviewer_id: int | None) -> None:
	if referrer["status"] != "active":
		return

	# The referrer row is locked, so this count already includes every committed bonus
	paid = tx.query(
		"SELECT COUNT(*) AS total FROM ledger_entries WHERE account_id = %s AND entry_type = 'referral_bonus'",
		(referrer["id"],),
		one=True,
	)["total"]
	if paid >= MAX_REFERRAL_BONUSES:
		return
	tx.execute("UPDATE accounts SET balance = balance + %s WHERE id = %s", (REFERRAL_BONUS, referrer["id"]))
	tx.insert(
		"INSERT INTO ledger_entries (account_id, amount, entry_type, referred_account_id) "
		"VALUES (%s, %s, 'referral_bonus', %s)",
		(referrer["id"], REFERRAL_BONUS, referred_id),
	)
	audit.record(
		tx,
		"referral_bonus_paid",
		"success",
		reviewer_id,
		referrer["id"],
		details={"amount": REFERRAL_BONUS, "referred_id": referred_id},
	)


# A repeated code breaks the unique key and the approval is rolled back
def _new_referral_code() -> str:
	return secrets.token_urlsafe(REFERRAL_CODE_BYTES)


# Activate the account, create its key and pay the bonus in one transaction
@retry_on_deadlock
def _approve(account_id: int, referrer_id: int | None, reviewer_id: int | None):
	with transaction() as tx:
		ids = [account_id] if referrer_id is None else [account_id, referrer_id]
		locked = _lock_accounts(tx, ids)

		# The conditions on the status and the email make a second approval or an unverified email change nothing
		approved = tx.execute(
			"UPDATE accounts SET status = 'active', referral_code = %s "
			"WHERE id = %s AND status = 'pending' AND email_verified_at IS NOT NULL",
			(_new_referral_code(), account_id),
		)
		if not approved:
			return NOT_PENDING if locked[account_id]["status"] != "pending" else EMAIL_NOT_VERIFIED
		audit.record(tx, "registration_approved", "success", reviewer_id, account_id)
		api_key = new_api_key()
		_store_api_key(tx, account_id, api_key)
		if referrer_id is not None:
			_pay_referral_bonus(tx, locked[referrer_id], account_id, reviewer_id)
		return locked[account_id], api_key


# Approve a pending account with a verified email, send its key after the commit and return what happened
def approve_account(account_id: int, reviewer_id: int | None) -> str:
	row = query("SELECT referred_by FROM accounts WHERE id = %s", (account_id,), one=True)
	if row is None:
		return NOT_PENDING
	result = _approve(account_id, row["referred_by"], reviewer_id)
	if isinstance(result, str):
		return result
	account, api_key = result

	# The account stays approved even when the email cannot be sent
	mail.send(
		account["email"],
		"Your account was approved",
		f"Hello {account['name']}. Your account is now active.\n\n"
		f"Your API key is {api_key.key}\n"
		"It is shown only once, and you can create a new one from your dashboard.",
	)
	return APPROVED


# Mark a pending account as rejected in one transaction
@retry_on_deadlock
def _reject(account_id: int, reviewer_id: int, reason: str):
	with transaction() as tx:
		rejected = tx.execute(
			"UPDATE accounts SET status = 'rejected' WHERE id = %s AND status = 'pending'",
			(account_id,),
		)
		if not rejected:
			return None
		audit.record(tx, "registration_rejected", "success", reviewer_id, account_id, details={"reason": reason})
		return tx.query("SELECT name, email FROM accounts WHERE id = %s", (account_id,), one=True)


# Reject a pending account and send a generic email after the commit
def reject_account(account_id: int, reviewer_id: int, reason: str) -> bool:
	account = _reject(account_id, reviewer_id, reason)
	if account is None:
		return False
	mail.send(
		account["email"],
		"Your registration was not approved",
		f"Hello {account['name']}. Your registration request was not approved.",
	)
	return True


# Replace the key of an active account and return the new one or None
@retry_on_deadlock
def regenerate_api_key(account_id: int) -> NewApiKey | None:
	with transaction() as tx:
		locked = _lock_accounts(tx, [account_id])
		if locked.get(account_id, {}).get("status") != "active":
			return None
		api_key = new_api_key()
		_store_api_key(tx, account_id, api_key)
		audit.record(tx, "api_key_renewed", "success", account_id, account_id, details={"prefix": api_key.prefix})
		return api_key


# Write the attempt in the audit log and return the name of the owner when the cooldown allows a notice
@retry_on_deadlock
def _claim_notice(email: str) -> str | None:
	with transaction() as tx:
		account = tx.query("SELECT id, name FROM accounts WHERE email = %s", (email,), one=True)
		if account is None:
			return None
		audit.record(tx, "registration_duplicate", "failure", None, account["id"])
		return account["name"] if email_tokens.claim_notice(tx, account["id"], NOTICE_PURPOSE) else None


# Build the text for the owner, which is the only place that can say that the account exists
def _owner_message(name: str) -> str:
	return (
		f"Hello {name},\n\n"
		"You are receiving this email because someone tried to create an account with this address, "
		"but our system shows that you already have one. Nothing has changed in your account.\n\n"
		"If it was you, you can reset your password with this link:\n\n"
		f"{current_app.config['PUBLIC_URL']}/forgot-password\n\n"
		"If it was not you, you can ignore this email. Please also report it to us at "
		f"{current_app.config['SECURITY_CONTACT_EMAIL']}."
	)


# Tell the owner of an address that someone tried to sign up with it, at most once an hour
def notify_existing_owner(email: str) -> None:
	name = _claim_notice(email)
	if name is not None:
		mail.send_later(email, "You already have an account", _owner_message(name))


# Reserve the notice for an account that is still pending, once an hour, and return its name and whether its email is verified
@retry_on_deadlock
def _claim_pending_notice(email: str) -> tuple | None:
	with transaction() as tx:
		account = tx.query(
			"SELECT id, name, status, email_verified_at FROM accounts WHERE email = %s FOR UPDATE", (email,), one=True
		)
		if account is None or account["status"] != "pending":
			return None
		if not email_tokens.claim_notice(tx, account["id"], PENDING_PURPOSE):
			return None
		audit.record(tx, "pending_notice_sent", "success", account["id"], account["id"])
		return account["name"], account["email_verified_at"] is not None


# Build the text for a person whose account is not active yet, which depends on the verification of the email
def _pending_message(name: str, verified: bool) -> str:
	if verified:
		step = "Your email is verified, so the only thing left is the approval of your account."
	else:
		step = (
			"Your email is not verified yet. Please open the link of the verification email that we sent you, "
			f"or ask for a new one at {current_app.config['PUBLIC_URL']}/verify."
		)
	return (
		f"Hello {name},\n\n"
		"We noticed that you tried to sign in, but your account is still pending and cannot be used yet.\n\n"
		f"{step} Requests without an organization and a country take longer to review.\n\n"
		"We will send you an email as soon as your account is approved. After that you can sign in with the same password."
	)


# Reserve the notice and send it, in a thread so the answer of the sign in stays the same
def _send_pending_notice(email: str) -> None:
	claimed = _claim_pending_notice(email)
	if claimed is not None:
		name, verified = claimed
		mail.send(email, "Your account is still pending", _pending_message(name, verified))


# Tell a person with the right password that the account is still pending, at most once an hour
def notify_pending_account(email: str) -> None:
	background.run_later(_send_pending_notice, email)
