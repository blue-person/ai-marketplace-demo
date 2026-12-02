# Import libraries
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


# Replace the transaction and the modules that the flow calls, and record the calls in order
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


# App with the public address, so the link can be built
def _app():
	app = Flask("test")
	app.config["PUBLIC_URL"] = "https://site.test"
	return app


# The link keeps the token after the # so the browser does not send it to the server
def test_the_link_uses_a_fragment():
	with _app().app_context():
		assert recovery.link("abc") == "https://site.test/reset-password#abc"


# A verified account that signs in gets the link and the request is written in the audit log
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


# A good reset replaces the hash, cancels the other links, closes the sessions, clears the lock and writes the event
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


# Transaction of the lock notice that answers the lookup and the cooldown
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


# The owner of a verified account gets one email with the minutes and a link without a token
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


# No warning for an unknown, unverified or ineligible account and nothing is written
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


# An account that waits for approval gets the link too, because its email is verified and it may have forgotten the password
def test_a_pending_account_with_a_verified_email_gets_a_link(monkeypatch):
	calls = _use(monkeypatch, FakeTx({**ACCOUNT, "status": "pending", "email_verified_at": "2026-12-01"}))
	with _app().app_context():
		recovery.request_reset("ana@marketplace.test")
	assert calls[0] == ("audit", "password_reset_requested")
