# Import libraries
from contextlib import contextmanager
import pytest
from flask import Flask

# Import modules
from app import routes_auth, verification


# Transaction that answers the account lookup and records the writes
class FakeTx:
	def __init__(self, account=None, changed=1):
		self.account = account
		self.changed = changed
		self.executed = []

	def query(self, sql, params=(), one=False):
		return self.account

	def execute(self, sql, params=()):
		self.executed.append((sql, params))
		return self.changed


# Replace the transaction, the token functions, the audit log and the email
def _use(monkeypatch, tx, consumed=7, issued="tok"):
	events, sent = [], []

	@contextmanager
	def fake_transaction():
		yield tx

	monkeypatch.setattr(verification, "transaction", fake_transaction)
	monkeypatch.setattr(verification.email_tokens, "consume", lambda _tx, token, purpose: consumed)
	monkeypatch.setattr(verification.email_tokens, "issue", lambda _tx, account_id, purpose: issued)
	monkeypatch.setattr(verification.audit, "record", lambda *args, **kwargs: events.append(args[1]))
	monkeypatch.setattr(verification.mail, "send_later", lambda *args: sent.append(args))
	monkeypatch.setattr(verification.mail, "send", lambda *args: sent.append(args))
	monkeypatch.setattr(verification.background, "run_later", lambda function, *args: function(*args))
	return events, sent


# App with the auth routes and the public address
def _client():
	app = Flask("test")
	app.secret_key = "test"
	app.config["PUBLIC_URL"] = "https://site.test"
	app.register_blueprint(routes_auth.bp)
	return app


# The link keeps the token after the # so the browser does not send it to the server
def test_the_link_uses_the_public_address_and_a_fragment():
	with _client().app_context():
		assert verification.link("abc") == "https://site.test/verify#abc"


# A valid link marks the email and writes the event
def test_a_valid_link_verifies_the_email(monkeypatch):
	tx = FakeTx()
	events, _ = _use(monkeypatch, tx)
	assert verification.verify_email("abc") is True
	assert "email_verified_at = NOW()" in tx.executed[0][0]
	assert "email_verified_at IS NULL" in tx.executed[0][0]
	assert events == ["email_verified"]


# A link that is not accepted changes nothing
def test_an_invalid_link_changes_nothing(monkeypatch):
	tx = FakeTx()
	events, _ = _use(monkeypatch, tx, consumed=None)
	assert verification.verify_email("abc") is False
	assert tx.executed == [] and events == []


# An account that is already verified keeps its date and writes no second event
def test_a_second_link_of_a_verified_account_writes_no_event(monkeypatch):
	events, _ = _use(monkeypatch, FakeTx(changed=0))
	assert verification.verify_email("abc") is True
	assert events == []


# A new link goes only to an account that exists and is not verified
@pytest.mark.parametrize(
	"account, issued, sends",
	[
		(None, "tok", 0),
		({"id": 7, "name": "Ana", "status": "pending", "email_verified_at": "2026-12-01"}, "tok", 0),
		({"id": 7, "name": "Ana", "status": "pending", "email_verified_at": None}, None, 0),
		({"id": 7, "name": "Ana", "status": "pending", "email_verified_at": None}, "tok", 1),
	],
)
def test_resend_sends_only_when_the_account_needs_a_link(monkeypatch, account, issued, sends):
	_, sent = _use(monkeypatch, FakeTx(account=account), issued=issued)
	with _client().app_context():
		verification.resend_link("ana@marketplace.test")
	assert len(sent) == sends


# The email carries the link and says how long it works
def test_the_email_has_the_link(monkeypatch):
	_, sent = _use(monkeypatch, FakeTx())
	with _client().app_context():
		verification.send_link("Ana", "ana@marketplace.test", "abc", "pending")
	assert "https://site.test/verify#abc" in sent[0][2]
	assert sent[0][0] == "ana@marketplace.test"


# The route refuses a missing, a long or a rejected token with the same answer
@pytest.mark.parametrize("body", [{}, {"token": "x" * 101}, {"token": "abc"}])
def test_the_verify_route_refuses_a_bad_token(monkeypatch, body):
	monkeypatch.setattr(routes_auth.verification, "verify_email", lambda token: False)
	response = _client().test_client().post("/api/auth/verify-email", json=body)
	assert response.status_code == 400
	assert "The link is not valid or has expired." in response.get_data(as_text=True)


# The route accepts a valid token
def test_the_verify_route_accepts_a_good_token(monkeypatch):
	monkeypatch.setattr(routes_auth.verification, "verify_email", lambda token: token == "abc")
	assert _client().test_client().post("/api/auth/verify-email", json={"token": "abc"}).status_code == 200


# The resend route gives the same answer for an account that exists and one that does not
def test_the_resend_route_answers_the_same_for_every_email(monkeypatch):
	monkeypatch.setattr(routes_auth.verification, "resend_link", lambda email: None)
	client = _client().test_client()
	first = client.post("/api/auth/resend-verification", json={"email": "a@marketplace.test"})
	second = client.post("/api/auth/resend-verification", json={"email": "b@marketplace.test"})
	assert first.status_code == second.status_code == 200
	assert first.get_json() == second.get_json()


# A token longer than any real one is refused before the database is asked
def test_the_verify_route_refuses_a_long_token_without_asking_the_database(monkeypatch):
	asked = []
	monkeypatch.setattr(routes_auth.verification, "verify_email", lambda token: asked.append(token) or True)
	response = _client().test_client().post("/api/auth/verify-email", json={"token": "x" * 101})
	assert response.status_code == 400
	assert asked == []


# The request for a new link only hands the work to the background
def test_resend_hands_everything_to_the_background(monkeypatch):
	seen = []
	monkeypatch.setattr(verification.background, "run_later", lambda function, *args: seen.append((function, args)))
	monkeypatch.setattr(verification, "_new_token", lambda email: seen.append("database"))
	verification.resend_link("ana@marketplace.test")
	assert seen == [(verification._send_new_link, ("ana@marketplace.test",))]


# The email tells what happens after the check, which depends on the status of the account
@pytest.mark.parametrize(
	"status, sentence",
	[
		("pending", "your account will be reviewed and we will email you when it is approved"),
		("active", "you can sign in"),
	],
)
def test_the_email_says_what_comes_after_the_check(monkeypatch, status, sentence):
	_, sent = _use(monkeypatch, FakeTx())
	with _client().app_context():
		verification.send_link("Ana", "ana@marketplace.test", "abc", status)
	body = sent[0][2]
	assert body.startswith("Hello Ana,") and sentence in body
	assert "expires in 24 hours" in body and "you did not sign up, you can ignore this email" in body


# The link of a sign up goes out through the background and never inside the request
def test_send_link_uses_the_background(monkeypatch):
	_, sent = _use(monkeypatch, FakeTx())
	monkeypatch.setattr(
		verification.mail, "send", lambda *args: (_ for _ in ()).throw(AssertionError("sent in the request"))
	)
	with _client().app_context():
		verification.send_link("Ana", "ana@marketplace.test", "abc", "pending")
	assert len(sent) == 1
