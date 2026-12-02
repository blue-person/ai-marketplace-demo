# Import libraries
from contextlib import contextmanager
from flask import Flask

# Import modules
from app import registration
from app.registration import is_profile_complete, is_valid_organization


# A profile with a valid organization and a real country is complete
def test_profile_with_organization_and_country_is_complete():
	assert is_profile_complete({"organization": "Acme Labs", "country": "CO"}) is True


# Without an organization the profile is incomplete
def test_profile_without_organization_is_incomplete():
	assert is_profile_complete({"organization": None, "country": "CO"}) is False


# Without a country the profile is incomplete
def test_profile_without_country_is_incomplete():
	assert is_profile_complete({"organization": "Acme Labs", "country": None}) is False


# A country that does not exist does not complete the profile
def test_profile_with_an_unknown_country_is_incomplete():
	assert is_profile_complete({"organization": "Acme Labs", "country": "ZZ"}) is False


# Spaces alone are not an organization
def test_profile_with_a_blank_organization_is_incomplete():
	assert is_profile_complete({"organization": "   ", "country": "CO"}) is False


# An organization of one character is too short and two characters are enough
def test_organization_needs_at_least_two_characters():
	assert is_valid_organization("A") is False
	assert is_valid_organization("AB") is True


# An organization of 100 characters fits the column and 101 does not
def test_organization_accepts_at_most_one_hundred_characters():
	assert is_valid_organization("x" * 100) is True
	assert is_valid_organization("x" * 101) is False


# Transaction that answers the account lookup and the cooldown
class NoticeTx:
	def __init__(self, account, recent=None):
		self.account = account
		self.recent = recent

	def query(self, sql, params=(), one=False):
		if "FROM email_tokens" in sql:
			return self.recent
		return self.account

	def insert(self, sql, params=()):
		return 1


# Use the fake transaction and record the audit events and the emails
def _use_notice(monkeypatch, tx):
	events, sent = [], []

	@contextmanager
	def fake_transaction():
		yield tx

	monkeypatch.setattr(registration, "transaction", fake_transaction)
	monkeypatch.setattr(registration.audit, "record", lambda *args, **kwargs: events.append(args[1]))
	monkeypatch.setattr(registration.mail, "send_later", lambda *args: sent.append(args))
	return events, sent


# App with the public address and the contact of the owner, so the text of the notice can be built
def _app():
	app = Flask("test")
	app.config.update(PUBLIC_URL="https://site.test", SECURITY_CONTACT_EMAIL="security@site.test")
	return app


# The owner gets one notice and the attempt is written in the audit log
def test_the_owner_of_an_address_gets_a_notice(monkeypatch):
	events, sent = _use_notice(monkeypatch, NoticeTx({"id": 7, "name": "Ana"}))
	with _app().app_context():
		registration.notify_existing_owner("ana@marketplace.test")
	assert events == ["registration_duplicate"]
	assert sent[0][:2] == ("ana@marketplace.test", "You already have an account")


# The notice says that the account exists, links the page of the recovery and tells whom to report to
def test_the_notice_text_is_clear_and_has_the_two_ways_out(monkeypatch):
	_, sent = _use_notice(monkeypatch, NoticeTx({"id": 7, "name": "Ana"}))
	with _app().app_context():
		registration.notify_existing_owner("ana@marketplace.test")
	body = sent[0][2]
	assert body.startswith("Hello Ana,")
	assert "you already have one" in body and "Nothing has changed in your account" in body
	assert "https://site.test/forgot-password" in body and "#" not in body and "?" not in body
	assert "report it to us at security@site.test" in body


# During the cooldown no email goes out but the attempt is still written
def test_no_notice_during_the_cooldown(monkeypatch):
	events, sent = _use_notice(monkeypatch, NoticeTx({"id": 7, "name": "Ana"}, recent={"found": 1}))
	with _app().app_context():
		registration.notify_existing_owner("ana@marketplace.test")
	assert events == ["registration_duplicate"] and sent == []


# An address without an account gets nothing and writes nothing
def test_no_notice_without_an_account(monkeypatch):
	events, sent = _use_notice(monkeypatch, NoticeTx(None))
	registration.notify_existing_owner("nobody@marketplace.test")
	assert events == [] and sent == []


# Transaction for the approval that answers the lock of the rows and the update of the status
class ApprovalTx:
	def __init__(self, status="pending", updated=1):
		self.status = status
		self.updated = updated
		self.executed = []

	def query(self, sql, params=(), one=False):
		return [{"id": 7, "name": "Ana", "email": "ana@marketplace.test", "status": self.status}]

	def execute(self, sql, params=()):
		self.executed.append(sql)
		return self.updated

	def insert(self, sql, params=()):
		return 1


# Run the approval of account 7 with the fake transaction and collect the audit events and the emails
def _approve_with(monkeypatch, tx):
	events, sent = [], []

	@contextmanager
	def fake_transaction():
		yield tx

	monkeypatch.setattr(registration, "transaction", fake_transaction)
	monkeypatch.setattr(registration, "query", lambda sql, params=(), one=False: {"referred_by": None})
	monkeypatch.setattr(registration.audit, "record", lambda *args, **kwargs: events.append(args[1]))
	monkeypatch.setattr(registration.mail, "send", lambda *args: sent.append(args) or True)
	return registration.approve_account(7, 1), events, sent


# The update that approves checks the email in the same statement
def test_the_approval_checks_the_email_in_the_update(monkeypatch):
	tx = ApprovalTx()
	outcome, events, sent = _approve_with(monkeypatch, tx)
	assert outcome == registration.APPROVED
	assert "email_verified_at IS NOT NULL" in tx.executed[0]
	assert events[0] == "registration_approved" and len(sent) == 1


# A pending account whose email is not verified is refused and nothing else happens
def test_an_unverified_account_is_not_approved(monkeypatch):
	tx = ApprovalTx(updated=0)
	outcome, events, sent = _approve_with(monkeypatch, tx)
	assert outcome == registration.EMAIL_NOT_VERIFIED
	assert events == [] and sent == [] and len(tx.executed) == 1


# An account that is not pending is refused with its own answer
def test_an_account_that_is_not_pending_is_not_approved(monkeypatch):
	outcome, events, sent = _approve_with(monkeypatch, ApprovalTx(status="active", updated=0))
	assert outcome == registration.NOT_PENDING
	assert events == [] and sent == []


# Every refusal has a message for the routes
def test_every_refusal_has_a_message():
	assert set(registration.APPROVAL_REFUSALS) == {registration.NOT_PENDING, registration.EMAIL_NOT_VERIFIED}


# The list for the robot has only the accounts with a verified email
def test_the_robot_list_has_only_verified_accounts(monkeypatch):
	seen = []
	monkeypatch.setattr(registration, "query", lambda sql, params=(), one=False: seen.append(sql) or [])
	registration.pending_profiles()
	assert "email_verified_at IS NOT NULL" in seen[0] and "status = 'pending'" in seen[0]


# The list of the panel says for each account whether the email is verified
def test_the_panel_list_tells_whether_the_email_is_verified(monkeypatch):
	rows = [
		{"id": 1, "organization": "Acme", "country": "CO", "email_verified": 1},
		{"id": 2, "organization": None, "country": None, "email_verified": 0},
	]
	monkeypatch.setattr(registration, "query", lambda sql, params=(), one=False: rows)
	listed = registration.pending_registrations()
	assert [row["email_verified"] for row in listed] == [True, False]
	assert all(isinstance(row["email_verified"], bool) for row in listed)


# A pending account gets the notice once an hour and the attempt is written in the audit log
def _pending_use(monkeypatch, account, allowed=True):
	events, sent = _use_notice(monkeypatch, NoticeTx(account))
	monkeypatch.setattr(registration.email_tokens, "claim_notice", lambda _tx, account_id, purpose: allowed)
	monkeypatch.setattr(registration.mail, "send", lambda *args: sent.append(args))
	monkeypatch.setattr(registration.background, "run_later", lambda function, *args: function(*args))
	return events, sent


# The email of a pending account with a verified email says that only the approval is left
def test_the_pending_notice_of_a_verified_account(monkeypatch):
	events, sent = _pending_use(
		monkeypatch, {"id": 7, "name": "Ana", "status": "pending", "email_verified_at": "2026-12-01"}
	)
	with _app().app_context():
		registration.notify_pending_account("ana@marketplace.test")
	assert events == ["pending_notice_sent"]
	assert sent[0][:2] == ("ana@marketplace.test", "Your account is still pending")
	body = sent[0][2]
	assert "only thing left is the approval" in body and "take longer to review" in body
	assert "robot" not in body.lower() and "verify" not in body.lower().replace("verified", "")


# The email of a pending account with an unverified email asks for the verification first
def test_the_pending_notice_of_an_unverified_account(monkeypatch):
	_, sent = _pending_use(monkeypatch, {"id": 7, "name": "Ana", "status": "pending", "email_verified_at": None})
	with _app().app_context():
		registration.notify_pending_account("ana@marketplace.test")
	assert "not verified yet" in sent[0][2] and "https://site.test/verify" in sent[0][2]


# Nothing is sent for an account that is not pending, that does not exist or that was told within the hour
def test_no_pending_notice_when_it_does_not_apply(monkeypatch):
	for account, allowed in (
		(None, True),
		({"id": 7, "name": "Ana", "status": "active", "email_verified_at": "x"}, True),
		({"id": 7, "name": "Ana", "status": "suspended", "email_verified_at": "x"}, True),
		({"id": 7, "name": "Ana", "status": "pending", "email_verified_at": "x"}, False),
	):
		events, sent = _pending_use(monkeypatch, account, allowed)
		with _app().app_context():
			registration.notify_pending_account("ana@marketplace.test")
		assert sent == [], account
		assert events == [] or not allowed
