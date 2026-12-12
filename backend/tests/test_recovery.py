# Import libraries
import re
from contextlib import contextmanager
from flask import Flask

# Import modules
from app import recovery

# Constants
ACCOUNT = {"id": 7, "name": "Ana", "email": "ana@marketplace.test", "role": "developer", "status": "active"}


# Transaction that answers the lookup of the account and records the writes
class FakeTx:
	def __init__(self, account=ACCOUNT):
		self.account = account
		self.executed = []

	def query(self, sql, params=(), one=False):
		return self.account

	def execute(self, sql, params=()):
		self.executed.append(sql)
		return 1


# Replace the transaction and the modules and record the calls
def _use(monkeypatch, tx, issued="tok", consumed=7):
	calls = []

	@contextmanager
	def fake_transaction():
		yield tx

	monkeypatch.setattr(recovery, "transaction", fake_transaction)
	monkeypatch.setattr(recovery.email_tokens, "issue", lambda _tx, account_id, purpose: issued)
	monkeypatch.setattr(recovery.email_tokens, "consume", lambda _tx, token, purpose: consumed)
	monkeypatch.setattr(
		recovery.email_tokens, "revoke_pending", lambda _tx, account_id, purpose: calls.append("revoke")
	)
	monkeypatch.setattr(recovery.sessions, "end_all", lambda _tx, account_id: calls.append("sessions"))
	monkeypatch.setattr(recovery.login_throttle, "clear_in", lambda _tx, email: calls.append(("clear", email)))
	monkeypatch.setattr(recovery.audit, "record", lambda *args, **kwargs: calls.append(("audit", args[1])))
	monkeypatch.setattr(recovery.mail, "send", lambda *args: calls.append(("mail", args[0], args[1], args[2])))
	monkeypatch.setattr(recovery.background, "run_later", lambda function, *args: function(*args))
	return calls


# App with a public address for building the link
def _app():
	app = Flask("test")
	app.config["PUBLIC_URL"] = "https://site.test"
	return app


# The token goes in the fragment so the server never gets it
def test_the_link_uses_a_fragment():
	with _app().app_context():
		assert recovery.link("abc") == "https://site.test/reset-password#abc"


# A verified account gets a link and an audit event
def test_a_verified_account_gets_a_link(monkeypatch):
	calls = _use(monkeypatch, FakeTx({**ACCOUNT, "email_verified_at": "2026-12-01"}))
	with _app().app_context():
		recovery.request_reset("ana@marketplace.test")
	assert calls[0] == ("audit", "password_reset_requested")
	assert calls[1][:3] == ("mail", "ana@marketplace.test", "Reset your password")
	assert "https://site.test/reset-password#tok" in calls[1][3]


# Every other email gets no link and writes nothing
def test_no_link_for_an_unknown_unverified_or_ineligible_account(monkeypatch):
	verified = {**ACCOUNT, "email_verified_at": "2026-12-01"}
	for account in (
		None,
		{**verified, "email_verified_at": None},
		{**verified, "status": "suspended"},
		{**verified, "status": "rejected"},
		{**verified, "role": "bot"},
	):
		calls = _use(monkeypatch, FakeTx(account))
		with _app().app_context():
			recovery.request_reset("ana@marketplace.test")
		assert calls == [], account


# A recent request stops the new link and writes nothing
def test_the_cooldown_stops_the_link(monkeypatch):
	calls = _use(monkeypatch, FakeTx({**ACCOUNT, "email_verified_at": "2026-12-01"}), issued=None)
	with _app().app_context():
		recovery.request_reset("ana@marketplace.test")
	assert calls == []


# A link that is valid shows its account without spending it
def test_find_account_does_not_spend_the_link(monkeypatch):
	monkeypatch.setattr(recovery.email_tokens, "peek", lambda token, purpose: 7)
	monkeypatch.setattr(recovery, "query", lambda sql, params=(), one=False: ACCOUNT)
	assert recovery.find_account("tok") == ACCOUNT


# A link that is not valid or whose account cannot sign in shows nothing
def test_find_account_refuses_an_invalid_link_and_an_ineligible_account(monkeypatch):
	monkeypatch.setattr(recovery.email_tokens, "peek", lambda token, purpose: None)
	assert recovery.find_account("tok") is None
	monkeypatch.setattr(recovery.email_tokens, "peek", lambda token, purpose: 7)
	monkeypatch.setattr(recovery, "query", lambda sql, params=(), one=False: {**ACCOUNT, "status": "suspended"})
	assert recovery.find_account("tok") is None
	monkeypatch.setattr(recovery, "query", lambda sql, params=(), one=False: None)
	assert recovery.find_account("tok") is None


# A good reset runs every change in one transaction
def test_a_reset_does_everything_in_one_transaction(monkeypatch):
	tx = FakeTx()
	calls = _use(monkeypatch, tx)
	assert recovery.reset_password("tok", "new-hash") == ACCOUNT
	assert "password_hash = %s" in tx.executed[0]
	assert calls == ["revoke", "sessions", ("clear", "ana@marketplace.test"), ("audit", "password_reset")]


# A link that cannot be spent changes nothing
def test_a_spent_link_changes_nothing(monkeypatch):
	tx = FakeTx()
	calls = _use(monkeypatch, tx, consumed=None)
	assert recovery.reset_password("tok", "new-hash") is None
	assert tx.executed == [] and calls == []


# An account that cannot sign in any more keeps its password
def test_an_ineligible_account_keeps_its_password(monkeypatch):
	tx = FakeTx({**ACCOUNT, "status": "suspended"})
	calls = _use(monkeypatch, tx)
	assert recovery.reset_password("tok", "new-hash") is None
	assert tx.executed == [] and calls == []


# The request only hands the work to the background and answers at once
def test_request_reset_hands_everything_to_the_background(monkeypatch):
	seen = []
	monkeypatch.setattr(recovery.background, "run_later", lambda function, *args: seen.append((function, args)))
	monkeypatch.setattr(recovery, "_new_token", lambda email: seen.append("database"))
	recovery.request_reset("ana@marketplace.test")
	assert seen == [(recovery._send_link, ("ana@marketplace.test",))]


# Use the fake transaction for the lock notice tests
def _lock_use(monkeypatch, account, allowed=True):
	calls = _use(monkeypatch, FakeTx(account))
	monkeypatch.setattr(
		recovery.email_tokens,
		"claim_notice",
		lambda _tx, account_id, purpose: calls.append(("claim", purpose)) or allowed,
	)
	monkeypatch.setattr(
		recovery.audit, "record", lambda *args, **kwargs: calls.append(("audit", args[1], kwargs.get("details")))
	)
	return calls


# The owner gets one warning with the minutes and no token
def test_the_owner_is_warned_of_the_lock(monkeypatch):
	calls = _lock_use(monkeypatch, {**ACCOUNT, "email_verified_at": "2026-12-01"})
	with _app().app_context():
		recovery._send_lock_notice("ana@marketplace.test", 1800)
	assert calls[0] == ("claim", "lock_notice")
	assert calls[1] == ("audit", "lock_notice_sent", {"seconds": 1800})
	_kind, to, subject, body = calls[2]
	assert (to, subject) == ("ana@marketplace.test", "Your account was locked")
	assert "locked for 30 minutes" in body and "https://site.test/forgot-password" in body and "#" not in body


# The minutes are rounded up
def test_the_minutes_of_the_warning_are_rounded_up(monkeypatch):
	calls = _lock_use(monkeypatch, {**ACCOUNT, "email_verified_at": "2026-12-01"})
	with _app().app_context():
		recovery._send_lock_notice("ana@marketplace.test", 86400)
	assert "locked for 1440 minutes" in calls[2][3]
	calls = _lock_use(monkeypatch, {**ACCOUNT, "email_verified_at": "2026-12-01"})
	with _app().app_context():
		recovery._send_lock_notice("ana@marketplace.test", 1801)
	assert "locked for 31 minutes" in calls[2][3]


# Unknown or ineligible accounts get no warning and no record
def test_no_warning_for_an_account_that_cannot_use_it(monkeypatch):
	verified = {**ACCOUNT, "email_verified_at": "2026-12-01"}
	for account in (
		None,
		{**verified, "email_verified_at": None},
		{**verified, "status": "suspended"},
		{**verified, "role": "bot"},
	):
		calls = _lock_use(monkeypatch, account)
		with _app().app_context():
			recovery._send_lock_notice("ana@marketplace.test", 1800)
		assert calls == [], account


# The cooldown of an hour stops the warning and writes nothing
def test_the_cooldown_stops_the_warning(monkeypatch):
	calls = _lock_use(monkeypatch, {**ACCOUNT, "email_verified_at": "2026-12-01"}, allowed=False)
	with _app().app_context():
		recovery._send_lock_notice("ana@marketplace.test", 1800)
	assert calls == [("claim", "lock_notice")]


# The warning is handed to the background so the sign in answers at once
def test_warn_of_lock_hands_everything_to_the_background(monkeypatch):
	seen = []
	monkeypatch.setattr(recovery.background, "run_later", lambda function, *args: seen.append((function, args)))
	recovery.warn_of_lock("ana@marketplace.test", 1800)
	assert seen == [(recovery._send_lock_notice, ("ana@marketplace.test", 1800))]


# A pending account with a verified email can reset too
def test_a_pending_account_with_a_verified_email_gets_a_link(monkeypatch):
	calls = _use(monkeypatch, FakeTx({**ACCOUNT, "status": "pending", "email_verified_at": "2026-12-01"}))
	with _app().app_context():
		recovery.request_reset("ana@marketplace.test")
	assert calls[0] == ("audit", "password_reset_requested")


# Accounts of the administrators used by the warning tests
ADMIN = {"id": 1, "name": "John", "email": "john@marketplace.test", "role": "admin", "status": "active"}
OTHER_ADMINS = [
	{"name": "Jane", "email": "jane@marketplace.test"},
	{"name": "Joe", "email": "joe@marketplace.test"},
]


# Replace the lookup and the email and record both
def _use_admin_warnings(monkeypatch, others):
	calls = []
	monkeypatch.setattr(recovery, "query", lambda sql, params=(), one=False: calls.append((sql, params)) or others)
	monkeypatch.setattr(recovery.mail, "send", lambda *args: calls.append(("mail", args[0], args[1], args[2])))
	monkeypatch.setattr(recovery.background, "run_later", lambda function, *args: function(*args))
	return calls


# Every other active administrator gets one warning and the account itself gets none
def test_the_other_admins_are_warned_of_an_admin_reset(monkeypatch):
	calls = _use_admin_warnings(monkeypatch, OTHER_ADMINS)
	recovery.warn_other_admins(ADMIN)
	sql, params = calls[0]
	assert "role = 'admin'" in sql and "status = 'active'" in sql and "id <> %s" in sql
	assert params == (1,)
	mails = [call for call in calls if call[0] == "mail"]
	assert [mail[1] for mail in mails] == ["jane@marketplace.test", "joe@marketplace.test"]
	assert {mail[2] for mail in mails} == {"Administrator password changed"}
	assert "John" in mails[0][3] and "Jane" in mails[0][3]


# The warning gives the date and the time so the audit log can be checked
def test_the_warning_gives_the_date_and_time(monkeypatch):
	calls = _use_admin_warnings(monkeypatch, OTHER_ADMINS)
	recovery.warn_other_admins(ADMIN)
	body = next(call[3] for call in calls if call[0] == "mail")
	assert re.search(r"on \d{4}-\d{2}-\d{2} at \d{2}:\d{2} UTC\.", body)


# The warning names the administrator and not the email
def test_the_warning_does_not_show_the_email_of_the_reset_admin(monkeypatch):
	calls = _use_admin_warnings(monkeypatch, OTHER_ADMINS)
	recovery.warn_other_admins(ADMIN)
	assert all("john@marketplace.test" not in call[3] for call in calls if call[0] == "mail")


# A reset of any other role warns nobody and does not even look for administrators
def test_a_reset_of_another_role_warns_nobody(monkeypatch):
	calls = _use_admin_warnings(monkeypatch, OTHER_ADMINS)
	recovery.warn_other_admins({**ADMIN, "role": "developer"})
	assert calls == []


# Without another active administrator no email is sent
def test_without_other_admins_no_email_is_sent(monkeypatch):
	calls = _use_admin_warnings(monkeypatch, [])
	recovery.warn_other_admins(ADMIN)
	assert [call for call in calls if call[0] == "mail"] == []


# The warning is handed to the background so the reset answers at once
def test_warn_other_admins_hands_everything_to_the_background(monkeypatch):
	seen = []
	monkeypatch.setattr(recovery.background, "run_later", lambda function, *args: seen.append((function, args)))
	recovery.warn_other_admins(ADMIN)
	assert seen == [(recovery._send_admin_warnings, (ADMIN,))]
