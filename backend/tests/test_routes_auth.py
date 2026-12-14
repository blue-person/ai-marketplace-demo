# Import libraries
from contextlib import contextmanager
import pytest
from flask import Flask

# Import modules
from app import routes_auth as auth
from app import security
from app.login_throttle import Reservation
from app.rbac import Actor
from app.registration import PRIVACY_NOTICE_VERSION
from app.routes_auth import bp


# App with the auth routes only and no database
def _client():
	app = Flask("test")
	app.secret_key = "test"
	app.register_blueprint(bp)
	return app.test_client()


# A form body is refused before the role in it is read
def test_the_register_route_does_not_read_a_form():
	client = _client()
	client.application.config["CASE"] = {"roles": {"company": {"public_registration": True}}}
	response = client.post("/api/auth/register", data={"role": "company"})
	assert response.status_code == 400
	assert "account type" in response.get_data(as_text=True)


# Post a valid sign up request with the given changes
def _register(**changes):
	client = _client()
	client.application.config["CASE"] = {"roles": {"company": {"public_registration": True, "requires_approval": True}}}
	body = {
		"name": "Test Person",
		"email": "test.person@marketplace.test",
		"password": "Violin7Harbor!Quartz42",
		"role": "company",
		"accepted_terms": True,
	}
	return client.post("/api/auth/register", json={**body, **changes})


# A predictable password is refused with a reason before saving
def test_the_register_route_refuses_a_guessable_password():
	response = _register(password="Qwerty123456789!")
	assert response.status_code == 400
	assert "too easy to guess" in response.get_data(as_text=True)


# A password made of the name is refused as easy to guess
def test_the_register_route_refuses_a_password_made_of_the_name():
	response = _register(name="Quokka Smith", password="Quokka2026!Quokka2026!")
	assert response.status_code == 400
	assert "too easy to guess" in response.get_data(as_text=True)


# A password made of the email words is refused as easy to guess
def test_the_register_route_refuses_a_password_made_of_the_email():
	response = _register(email="quokka.smith@marketplace.test", password="Quokka2026!Quokka2026!")
	assert response.status_code == 400
	assert "too easy to guess" in response.get_data(as_text=True)


# A password over the maximum length gets the rules before the estimator
def test_the_register_route_checks_the_length_before_the_estimator():
	response = _register(password="Violin7Harbor!Quartz42" * 4)
	assert response.status_code == 400
	assert auth.PASSWORD_RULES in response.get_data(as_text=True)


# A GET request cannot sign the user out
def test_logout_refuses_a_get_request():
	assert _client().get("/api/auth/logout").status_code == 405


# The interface signs out with a POST
def test_logout_accepts_a_post_request():
	assert _client().post("/api/auth/logout").status_code == 200


# Constants
LOGIN_ANSWER = {
	"title": "We could not sign you in",
	"error": "Check your email and password. If you just signed up, your account may still be under review.",
}
STORED_EMAIL = "dev1@marketplace.test"
ACCOUNT = {
	"id": 5,
	"name": "Dev",
	"email": STORED_EMAIL,
	"role": "developer",
	"status": "active",
	"password_hash": "stored-hash",
}


# Fake the database and the counters and return the calls and client
def _login_client(monkeypatch, account=ACCOUNT, seconds_left=None, password_ok=True, lock=None):
	lock = lock or {}
	calls = []
	monkeypatch.setattr(auth, "query", lambda sql, params=(), one=False: account)
	monkeypatch.setattr(
		auth.login_throttle,
		"reserve_attempt",
		lambda email: calls.append(("reserve", email, None)) or Reservation(seconds_left=seconds_left, **lock),
	)
	monkeypatch.setattr(auth.login_throttle, "clear", lambda email: calls.append(("clear", email)))
	monkeypatch.setattr(
		auth, "verify_password", lambda stored, password: calls.append(("verify", stored)) or password_ok
	)
	monkeypatch.setattr(auth, "needs_rehash", lambda stored: False)
	monkeypatch.setattr(auth.sessions, "start", lambda account_id: calls.append(("start", account_id)) or "tok")
	monkeypatch.setattr(auth.audit, "record_alone", lambda *args, **kwargs: calls.append(("audit", args[0])))
	monkeypatch.setattr(auth.recovery, "warn_of_lock", lambda email, seconds: calls.append(("warn", email, seconds)))
	monkeypatch.setattr(auth, "notify_pending_account", lambda email: calls.append(("pending", email)))
	return calls, _client()


# Body of a login request
def _credentials(email=STORED_EMAIL, password="x"):
	return {"email": email, "password": password}


# A locked email gets a 429 and the password is never checked
def test_a_locked_email_gets_a_429_and_the_password_is_not_checked(monkeypatch):
	calls, client = _login_client(monkeypatch, seconds_left=1500)
	response = client.post("/api/auth/login", json=_credentials())
	assert response.status_code == 429
	assert response.headers["Retry-After"] == "1500"
	assert response.get_json() == {"error": "Your account is locked for now. Try again in 25 minutes."}
	assert [name for name, *_ in calls] == ["reserve"]


# The minutes are rounded up and one minute is singular
@pytest.mark.parametrize(
	"seconds, text", [(1, "1 minute."), (60, "1 minute."), (61, "2 minutes."), (7200, "120 minutes.")]
)
def test_the_minutes_are_rounded_up(monkeypatch, seconds, text):
	_, client = _login_client(monkeypatch, seconds_left=seconds)
	assert client.post("/api/auth/login", json=_credentials()).get_json()["error"].endswith(text)


# An unknown email gets the same lock answer as a known one
def test_an_email_without_account_gets_the_same_lock_answer(monkeypatch):
	_, client = _login_client(monkeypatch, account=None, seconds_left=900)
	response = client.post("/api/auth/login", json=_credentials("nobody@x.test"))
	assert response.status_code == 429
	assert response.get_json() == {"error": "Your account is locked for now. Try again in 15 minutes."}


# The attempt is counted before the password is checked
def test_the_attempt_is_counted_before_the_password_is_checked(monkeypatch):
	calls, client = _login_client(monkeypatch)
	client.post("/api/auth/login", json=_credentials())
	names = [name for name, *_ in calls]
	assert names.index("reserve") < names.index("verify")


# The counter uses the stored email and not the typed spelling
def test_the_counter_uses_the_stored_email(monkeypatch):
	calls, client = _login_client(monkeypatch)
	client.post("/api/auth/login", json=_credentials("dév1@marketplace.test"))
	assert calls[0] == ("reserve", STORED_EMAIL, None)
	assert ("clear", STORED_EMAIL) in calls


# An unknown email is counted with the typed text
def test_an_email_without_account_is_counted_with_the_typed_text(monkeypatch):
	calls, client = _login_client(monkeypatch, account=None)
	client.post("/api/auth/login", json=_credentials("Nobody@x.test"))
	assert calls[0] == ("reserve", "nobody@x.test", None)


# A wrong password gets the generic 401 and the counter is not cleared
def test_a_wrong_password_gets_the_generic_answer_and_keeps_the_count(monkeypatch):
	calls, client = _login_client(monkeypatch, password_ok=False)
	response = client.post("/api/auth/login", json=_credentials())
	assert response.status_code == 401
	assert response.get_json() == LOGIN_ANSWER
	assert "clear" not in [name for name, *_ in calls]
	assert "start" not in [name for name, *_ in calls]


# A good password clears the counter and starts a server session
def test_a_good_login_clears_the_counter_and_starts_a_server_session(monkeypatch):
	calls, client = _login_client(monkeypatch)
	response = client.post("/api/auth/login", json=_credentials())
	assert response.status_code == 200
	assert ("clear", STORED_EMAIL) in calls
	assert ("start", 5) in calls
	with client.session_transaction() as stored:
		assert stored["sid"] == "tok"
		assert "account_id" not in stored


# An account that cannot sign in keeps its count and starts nothing
def test_a_good_password_of_a_pending_account_keeps_the_count(monkeypatch):
	calls, client = _login_client(monkeypatch, account={**ACCOUNT, "status": "pending"})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	assert "clear" not in [name for name, *_ in calls]
	assert "start" not in [name for name, *_ in calls]


# A long password counts as a failure and is never verified
def test_a_password_that_is_too_long_counts_as_a_failure(monkeypatch):
	calls, client = _login_client(monkeypatch)
	assert client.post("/api/auth/login", json=_credentials(password="x" * 65)).status_code == 401
	assert [name for name, *_ in calls][:1] == ["reserve"]
	assert "verify" not in [name for name, *_ in calls]


# An email longer than the column gets no row in the counter
def test_an_email_that_is_too_long_gets_no_row_in_the_counter(monkeypatch):
	calls, client = _login_client(monkeypatch)
	assert client.post("/api/auth/login", json=_credentials("a" * 255)).status_code == 401
	assert "reserve" not in [name for name, *_ in calls]


# The logout closes the session in the server
def test_the_logout_closes_the_session_in_the_server(monkeypatch):
	ended = []
	monkeypatch.setattr(auth, "current_user", lambda: {"id": 5})
	monkeypatch.setattr(auth.audit, "record_alone", lambda *args, **kwargs: None)
	monkeypatch.setattr(auth.sessions, "end", ended.append)
	client = _client()
	with client.session_transaction() as stored:
		stored["sid"] = "tok"
	assert client.post("/api/auth/logout").status_code == 200
	assert ended == ["tok"]


# The lock event is written after the failed attempt
def test_a_failed_tenth_attempt_writes_the_event_of_the_lock(monkeypatch):
	calls, client = _login_client(monkeypatch, password_ok=False, lock={"closed_level": 1, "closed_seconds": 1800})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	events = [name for kind, name in (c for c in calls if c[0] == "audit")]
	assert events == ["authn_login_fail", "authn_account_locked"]


# A good tenth attempt writes no lock event
def test_a_good_tenth_attempt_writes_no_event_of_a_lock(monkeypatch):
	calls, client = _login_client(monkeypatch, lock={"closed_level": 1, "closed_seconds": 1800})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 200
	assert "authn_account_locked" not in [name for kind, name in (c for c in calls if c[0] == "audit")]


# Fake the sign up database and record the emails sent
def _fake_signup(monkeypatch, duplicate):
	calls = {"links": [], "notices": []}

	# Pretend the insert fails when the email is taken
	def create(values, details):
		if duplicate:
			raise auth.DuplicateError
		return "tok"

	monkeypatch.setattr(auth, "_create_account", create)
	monkeypatch.setattr(auth.verification, "send_link", lambda *args: calls["links"].append(args))
	monkeypatch.setattr(auth, "notify_existing_owner", lambda email: calls["notices"].append(email))
	return calls


# A new and a known email get the same answer
def test_the_sign_up_answers_the_same_for_a_new_and_a_registered_email(monkeypatch):
	new_calls = _fake_signup(monkeypatch, duplicate=False)
	new = _register()
	known_calls = _fake_signup(monkeypatch, duplicate=True)
	known = _register()
	assert new.status_code == known.status_code == 201
	assert new.get_data() == known.get_data()
	assert len(new_calls["links"]) == 1 and new_calls["notices"] == []
	assert known_calls["links"] == [] and known_calls["notices"] == ["test.person@marketplace.test"]


# Constants
USER = {"id": 5, "name": "Dev", "email": STORED_EMAIL, "role": "developer", "status": "active"}
NEW_PASSWORD = "Violin7Harbor!Quartz42"


# Fake the account and its writes and return the calls with a client
def _change_client(monkeypatch, user=USER, seconds_left=None, password_ok=True, new_session="new-token", lock=None):
	calls = []
	monkeypatch.setattr(security, "current_user", lambda: user)
	monkeypatch.setattr(auth, "current_user", lambda: user)
	monkeypatch.setattr(auth, "current_actor", lambda: Actor(user["id"], user["role"], user["status"]))
	monkeypatch.setattr(auth, "query", lambda sql, params=(), one=False: {"password_hash": "stored-hash"})
	monkeypatch.setattr(
		auth.login_throttle,
		"reserve_attempt",
		lambda email: calls.append(("reserve", email)) or Reservation(seconds_left=seconds_left, **(lock or {})),
	)
	monkeypatch.setattr(auth.login_throttle, "clear", lambda email: calls.append(("clear", email)))
	monkeypatch.setattr(auth.login_throttle, "record_lock", lambda *args: calls.append(("record_lock",)))
	monkeypatch.setattr(auth.recovery, "warn_of_lock", lambda email, seconds: calls.append(("warn", email, seconds)))
	monkeypatch.setattr(
		auth, "verify_password", lambda stored, password: calls.append(("verify", stored, password)) or password_ok
	)
	monkeypatch.setattr(auth, "hash_password", lambda password: f"hash-of-{password}")
	monkeypatch.setattr(
		auth.credentials,
		"change_password",
		lambda account_id, old, new: calls.append(("change", account_id, old, new)) or new_session,
	)
	monkeypatch.setattr(auth.audit, "record_alone", lambda *args, **kwargs: calls.append(("audit", args[0])))
	monkeypatch.setattr(auth.mail, "send_later", lambda *args: calls.append(("mail", args[0], args[1])))
	return calls, _client()


# Body of a request to change the password
def _change(client, current="Old-password-1!", new=NEW_PASSWORD):
	return client.post("/api/auth/change-password", json={"current_password": current, "new_password": new})


# A good change replaces the hash and the session and sends a notice
def test_a_good_change_replaces_the_hash_and_the_session(monkeypatch):
	calls, client = _change_client(monkeypatch)
	response = _change(client)
	assert response.status_code == 200
	assert ("change", 5, "stored-hash", f"hash-of-{NEW_PASSWORD}") in calls
	assert ("clear", STORED_EMAIL) in calls
	assert ("mail", STORED_EMAIL, "Your password was changed") in calls
	with client.session_transaction() as stored:
		assert stored["sid"] == "new-token"


# A change from inside an admin account also warns the other admins
def test_a_good_change_warns_the_other_admins(monkeypatch):
	calls, client = _change_client(monkeypatch, user={**USER, "role": "admin"})
	monkeypatch.setattr(auth.recovery, "warn_other_admins", lambda found: calls.append(("warn_admins", found["id"])))
	assert _change(client).status_code == 200
	assert ("warn_admins", USER["id"]) in calls


# The attempt is counted before the current password is checked
def test_the_attempt_is_counted_before_the_current_password_is_checked(monkeypatch):
	calls, client = _change_client(monkeypatch)
	_change(client)
	names = [name for name, *_ in calls]
	assert names.index("reserve") < names.index("verify") < names.index("change")


# A locked account gets a 429 and nothing is changed
def test_a_locked_account_cannot_change_the_password(monkeypatch):
	calls, client = _change_client(monkeypatch, seconds_left=900)
	response = _change(client)
	assert response.status_code == 429
	assert response.headers["Retry-After"] == "900"
	assert [name for name, *_ in calls] == ["reserve"]


# A wrong current password gets a 403 so the session stays open
def test_a_wrong_current_password_is_refused_and_recorded(monkeypatch):
	calls, client = _change_client(monkeypatch, password_ok=False, lock={"closed_level": 1, "closed_seconds": 1800})
	response = _change(client)
	assert response.status_code == 403
	assert "current password is not correct" in response.get_data(as_text=True)
	names = [name for name, *_ in calls]
	assert "audit" in names and "record_lock" in names
	assert "change" not in names and "clear" not in names and "mail" not in names


# A long current password counts as a failure
def test_a_current_password_that_is_too_long_counts_as_a_failure(monkeypatch):
	calls, client = _change_client(monkeypatch)
	assert _change(client, current="x" * 65).status_code == 403
	names = [name for name, *_ in calls]
	assert "reserve" in names and "verify" not in names and "change" not in names


# A weak new password is refused before the counter moves
@pytest.mark.parametrize("new", ["short", "alllowercasepassword!!", "Qwerty123456789!"])
def test_a_weak_new_password_is_refused_before_the_counter(monkeypatch, new):
	calls, client = _change_client(monkeypatch)
	assert _change(client, new=new).status_code == 400
	assert calls == []


# The words of the account count as guesses for the new password
def test_the_new_password_cannot_be_made_of_the_name(monkeypatch):
	calls, client = _change_client(monkeypatch, user={**USER, "name": "Quokka Smith"})
	assert _change(client, new="Quokka2026!Quokka2026!").status_code == 400
	assert calls == []


# An administrator needs a higher score than the other roles
@pytest.mark.parametrize("role, score", [("admin", 4), ("developer", 3), ("company", 3)])
def test_the_score_depends_on_the_role(monkeypatch, role, score):
	seen = []
	monkeypatch.setattr(auth, "find_weakness", lambda password, *texts, min_score: seen.append(min_score) or "weak")
	_, client = _change_client(monkeypatch, user={**USER, "role": role})
	assert _change(client).status_code == 400
	assert seen == [score]


# The robot has no password to change
def test_the_robot_cannot_change_a_password(monkeypatch):
	monkeypatch.setattr(auth.audit, "record_alone", lambda *args, **kwargs: None)
	monkeypatch.setattr("app.rbac.audit.record_alone", lambda *args, **kwargs: None)
	_, client = _change_client(monkeypatch, user={**USER, "role": "bot"})
	assert _change(client).status_code == 403


# A change that loses the race gets a 409
def test_a_lost_race_gets_a_409_and_changes_nothing_else(monkeypatch):
	calls, client = _change_client(monkeypatch, new_session=None)
	assert _change(client).status_code == 409
	names = [name for name, *_ in calls]
	assert "clear" not in names and "mail" not in names


# Account of the recovery links
RESET_ACCOUNT = {"id": 5, "name": "Dev", "email": STORED_EMAIL, "role": "developer", "status": "active"}


# Fake the recovery module and the email and return the calls and client
def _recovery_client(monkeypatch, account=RESET_ACCOUNT, reset_result="same"):
	calls = []
	monkeypatch.setattr(auth.recovery, "request_reset", lambda email: calls.append(("request", email)))
	monkeypatch.setattr(auth.recovery, "find_account", lambda token: calls.append(("find", token)) or account)
	monkeypatch.setattr(
		auth.recovery,
		"reset_password",
		lambda token, new_hash: (
			calls.append(("reset", token, new_hash)) or (account if reset_result == "same" else None)
		),
	)
	monkeypatch.setattr(auth, "hash_password", lambda password: f"hash-of-{password}")
	monkeypatch.setattr(auth.mail, "send_later", lambda *args: calls.append(("mail", args[0], args[1])))
	monkeypatch.setattr(auth.recovery, "warn_other_admins", lambda found: calls.append(("warn", found["id"])))
	monkeypatch.setattr(auth.sessions, "end", lambda token: calls.append(("end", token)))
	return calls, _client()


# The request for a link gives one answer for every email
def test_the_forgot_route_answers_the_same_for_every_email(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	first = client.post("/api/auth/forgot-password", json={"email": "a@marketplace.test"})
	second = client.post("/api/auth/forgot-password", json={"email": "nobody@marketplace.test"})
	assert first.status_code == second.status_code == 200
	assert first.get_json() == second.get_json()
	assert [name for name, *_ in calls] == ["request", "request"]


# A text that is not an email gets a 400 and no request
def test_the_forgot_route_refuses_a_text_that_is_not_an_email(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	assert client.post("/api/auth/forgot-password", json={"email": "not an email"}).status_code == 400
	assert calls == []


# A reset sends a notice and starts no session
def test_a_reset_replaces_the_password_and_starts_no_session(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	response = client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD})
	assert response.status_code == 200
	assert ("reset", "tok", f"hash-of-{NEW_PASSWORD}") in calls
	assert ("mail", STORED_EMAIL, "Your password was reset") in calls
	with client.session_transaction() as stored:
		assert "sid" not in stored


# The other admins are told only after the password was replaced
def test_a_reset_warns_the_other_admins_after_the_change(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD})
	names = [name for name, *_ in calls]
	assert ("warn", 5) in calls
	assert names.index("reset") < names.index("warn")


# A link that does not reset anything warns nobody
def test_a_failed_reset_warns_nobody(monkeypatch):
	calls, client = _recovery_client(monkeypatch, reset_result="none")
	response = client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD})
	assert response.status_code == 400
	assert "warn" not in [name for name, *_ in calls]


# Missing or long or unknown links get the same 400 and no password check
@pytest.mark.parametrize("token", ["", "x" * 101, "unknown"])
def test_an_invalid_link_is_refused(monkeypatch, token):
	calls, client = _recovery_client(monkeypatch, account=None)
	response = client.post("/api/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD})
	assert response.status_code == 400
	assert "This link is not valid anymore." in response.get_data(as_text=True)
	assert "reset" not in [name for name, *_ in calls]


# A password that is refused does not spend the link
@pytest.mark.parametrize("new", ["short", "Qwerty123456789!", "correct horse battery staple"])
def test_a_refused_password_leaves_the_link_alive(monkeypatch, new):
	calls, client = _recovery_client(monkeypatch)
	assert client.post("/api/auth/reset-password", json={"token": "tok", "new_password": new}).status_code == 400
	assert "reset" not in [name for name, *_ in calls]


# The account words and the admin score apply to a reset
def test_the_rules_of_the_account_apply(monkeypatch):
	seen = []
	monkeypatch.setattr(
		auth, "find_weakness", lambda password, *texts, min_score: seen.append((texts, min_score)) or "weak"
	)
	_, client = _recovery_client(monkeypatch, account={**RESET_ACCOUNT, "role": "admin"})
	assert (
		client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD}).status_code == 400
	)
	assert seen == [(("Dev", STORED_EMAIL), 4)]


# A link spent by a parallel request is refused without a notice
def test_a_link_spent_in_the_meantime_is_refused(monkeypatch):
	calls, client = _recovery_client(monkeypatch, reset_result="spent")
	assert (
		client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD}).status_code == 400
	)
	assert "mail" not in [name for name, *_ in calls]


# A long token is refused before the database is read
def test_a_long_token_does_not_reach_the_database(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	assert (
		client.post("/api/auth/reset-password", json={"token": "x" * 101, "new_password": NEW_PASSWORD}).status_code
		== 400
	)
	assert calls == []


# The attempt that closes a lock warns the owner
def test_the_attempt_that_closes_the_lock_warns_the_owner(monkeypatch):
	calls, client = _login_client(monkeypatch, password_ok=False, lock={"closed_level": 2, "closed_seconds": 3600})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	assert ("warn", STORED_EMAIL, 3600) in calls


# An unknown email also reaches the warning in the background
def test_an_email_without_an_account_reaches_the_warning_too(monkeypatch):
	calls, client = _login_client(monkeypatch, account=None, lock={"closed_level": 1, "closed_seconds": 1800})
	response = client.post("/api/auth/login", json=_credentials("nobody@marketplace.test"))
	assert response.status_code == 401
	assert ("warn", "nobody@marketplace.test", 1800) in calls


# No warning unless an attempt closes a lock
def test_no_warning_unless_the_attempt_closes_a_lock(monkeypatch):
	calls, client = _login_client(monkeypatch, password_ok=False)
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	assert "warn" not in [name for name, *_ in calls]
	calls, client = _login_client(monkeypatch, seconds_left=900)
	assert client.post("/api/auth/login", json=_credentials()).status_code == 429
	assert "warn" not in [name for name, *_ in calls]
	calls, client = _login_client(monkeypatch, lock={"closed_level": 1, "closed_seconds": 1800})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 200
	assert "warn" not in [name for name, *_ in calls]


# A wrong current password that closes the lock warns the owner too
def test_a_password_change_that_closes_the_lock_warns_the_owner(monkeypatch):
	calls, client = _change_client(monkeypatch, password_ok=False, lock={"closed_level": 1, "closed_seconds": 1800})
	assert _change(client).status_code == 403
	assert ("warn", STORED_EMAIL, 1800) in calls


# The sign up answer reveals nothing about the account
def test_the_sign_up_answer_has_a_title_and_claims_nothing_about_the_account(monkeypatch):
	_fake_signup(monkeypatch, duplicate=False)
	body = _register().get_json()
	assert body == {
		"title": "Check your email",
		"message": "We sent you an email with the next step. If you do not see it, look in your spam folder.",
	}
	assert "created" not in body["message"].lower() and "account" not in body["message"].lower()


# The new account gets the verification email with its status
def test_the_verification_email_of_a_new_account_gets_its_status(monkeypatch):
	calls = _fake_signup(monkeypatch, duplicate=False)
	_register()
	assert calls["links"][0][3] == "pending"


# A pending account with the right password gets the email
def test_a_pending_account_with_the_right_password_gets_the_email(monkeypatch):
	calls, client = _login_client(monkeypatch, account={**ACCOUNT, "status": "pending"})
	response = client.post("/api/auth/login", json=_credentials())
	assert response.status_code == 401
	assert response.get_json() == LOGIN_ANSWER
	assert ("pending", STORED_EMAIL) in calls


# Wrong passwords and active accounts send no pending email
def test_no_pending_email_without_the_right_password_or_for_an_active_account(monkeypatch):
	calls, client = _login_client(monkeypatch, account={**ACCOUNT, "status": "pending"}, password_ok=False)
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	assert "pending" not in [name for name, *_ in calls]
	calls, client = _login_client(monkeypatch, account=None)
	assert client.post("/api/auth/login", json=_credentials("nobody@marketplace.test")).status_code == 401
	assert "pending" not in [name for name, *_ in calls]
	calls, client = _login_client(monkeypatch)
	assert client.post("/api/auth/login", json=_credentials()).status_code == 200
	assert "pending" not in [name for name, *_ in calls]


# Every sign in failure gives the same answer
def test_every_failure_of_the_sign_in_says_the_same(monkeypatch):
	answers = set()
	for account, password_ok in (
		(ACCOUNT, False),
		(None, False),
		({**ACCOUNT, "status": "pending"}, True),
		({**ACCOUNT, "status": "suspended"}, True),
	):
		_, client = _login_client(monkeypatch, account=account, password_ok=password_ok)
		response = client.post("/api/auth/login", json=_credentials())
		assert response.status_code == 401
		answers.add(response.get_data())
	assert len(answers) == 1
	assert "could not sign you in" in answers.pop().decode()


# A sign in ends the session the browser held before
def test_a_sign_in_closes_the_session_of_before(monkeypatch):
	calls, client = _login_client(monkeypatch)
	monkeypatch.setattr(auth.sessions, "end", lambda token: calls.append(("end", token)))
	with client.session_transaction() as stored:
		stored["sid"] = "session-of-before"
	assert client.post("/api/auth/login", json=_credentials()).status_code == 200
	assert ("end", "session-of-before") in calls
	with client.session_transaction() as stored:
		assert stored["sid"] == "tok"


# Only a clear yes to the notice creates an account
@pytest.mark.parametrize("answer", [False, None, "true", 1, "yes", [], {}])
def test_the_register_route_needs_a_clear_acceptance_of_the_notice(monkeypatch, answer):
	calls = _fake_signup(monkeypatch, duplicate=False)
	response = _register(accepted_terms=answer)
	assert response.status_code == 400
	assert "privacy notice" in response.get_data(as_text=True)
	assert calls["links"] == []


# A request without the field is refused as well
def test_the_register_route_refuses_a_request_without_the_field(monkeypatch):
	calls = _fake_signup(monkeypatch, duplicate=False)
	client = _client()
	client.application.config["CASE"] = {"roles": {"company": {"public_registration": True, "requires_approval": True}}}
	body = {"name": "Test Person", "email": "test.person@marketplace.test", "password": "Violin7Harbor!Quartz42"}
	response = client.post("/api/auth/register", json={**body, "role": "company"})
	assert response.status_code == 400
	assert calls["links"] == []


# The acceptance is saved with the version of the notice in the same transaction as the account
def test_the_account_and_the_acceptance_are_written_in_one_transaction(monkeypatch):
	calls = []

	# Transaction that gives the id of the new account
	class Tx:
		def insert(self, sql, params=()):
			calls.append(("insert", sql.split()[2]))
			return 9

	@contextmanager
	def fake_transaction():
		calls.append(("begin",))
		yield Tx()
		calls.append(("commit",))

	monkeypatch.setattr(auth, "transaction", fake_transaction)
	monkeypatch.setattr(
		auth.audit, "record", lambda tx, *args, **kwargs: calls.append(("audit", args[0], args[2:4], kwargs))
	)
	monkeypatch.setattr(auth.email_tokens, "issue", lambda tx, account_id, purpose: calls.append(("token",)) or "tok")
	values = ("Test", "t@marketplace.test", "hash", "company", "pending", None, None, None)
	assert auth._create_account(values, {"role": "company"}) == "tok"
	assert ("audit", "privacy_accepted", (9, 9), {"details": {"version": PRIVACY_NOTICE_VERSION}}) in calls
	assert calls[0] == ("begin",) and calls[-1] == ("commit",)


# Fake the deletion request database and return the calls with a client
def _deletion_client(
    monkeypatch,
    email_verified=True,
    password_ok=True,
    seconds_left=None,
    pending=None,
    lock=None,
):
    calls = []
    user = USER

    account = {
        "password_hash": "stored-hash",
        "email_verified_at": "2026-12-12 10:00:00" if email_verified else None,
    }

    monkeypatch.setattr(security, "current_user", lambda: user)
    monkeypatch.setattr(auth, "current_user", lambda: user)
    monkeypatch.setattr(auth, "query", lambda *args, **kwargs: account)

    monkeypatch.setattr(
        auth.login_throttle,
        "reserve_attempt",
        lambda email: calls.append(("reserve", email))
        or Reservation(seconds_left=seconds_left, **(lock or {})),
    )
    monkeypatch.setattr(auth.login_throttle, "clear", lambda email: calls.append(("clear", email)))
    monkeypatch.setattr(
        auth.login_throttle,
        "record_lock",
        lambda *args: calls.append(("record_lock",)),
    )
    monkeypatch.setattr(
        auth.recovery,
        "warn_of_lock",
        lambda email, seconds: calls.append(("warn", email, seconds)),
    )
    monkeypatch.setattr(
        auth,
        "verify_password",
        lambda stored, password: calls.append(("verify", stored)) or password_ok,
    )
    monkeypatch.setattr(
        auth.audit,
        "record_alone",
        lambda *args, **kwargs: calls.append(("audit_alone", args[0])),
    )

    class Tx:
        def query(self, sql, params=(), one=False):
            if "SELECT id, due_at" in sql:
                calls.append(("check_pending",))
                return pending

            if "SELECT requested_at, verified_at, due_at" in sql:
                calls.append(("read_request",))
                return {
                    "requested_at": "2026-12-12 10:00:00",
                    "verified_at": "2026-12-12 10:00:00",
                    "due_at": "2027-12-12 10:00:00",
                }

            raise AssertionError(f"Unexpected query: {sql}")

        def insert(self, sql, params=()):
            calls.append(("insert", sql, params))
            return 17

    @contextmanager
    def fake_transaction():
        calls.append(("begin",))
        yield Tx()
        calls.append(("commit",))

    monkeypatch.setattr(auth, "transaction", fake_transaction)
    monkeypatch.setattr(
        auth.audit,
        "record",
        lambda tx, *args, **kwargs: calls.append(("audit", args[0], kwargs)),
    )

    return calls, _client()


# Body of a personal-data deletion request
def _deletion_request(client, **changes):
    body = {
        "confirm": True,
        "current_password": "Old-password-1!",
    }
    return client.post(
        "/api/auth/privacy/deletion-request",
        json={**body, **changes},
    )


# A deletion request requires explicit confirmation
def test_deletion_request_requires_explicit_confirmation(monkeypatch):
    calls, client = _deletion_client(monkeypatch)
    response = _deletion_request(client, confirm=False)
    assert response.status_code == 400
    assert calls == []


# An unverified email cannot request personal-data deletion
def test_deletion_request_requires_verified_email(monkeypatch):
    calls, client = _deletion_client(monkeypatch, email_verified=False)
    response = _deletion_request(client)
    assert response.status_code == 403
    assert calls == []


# A locked account cannot submit a deletion request
def test_deletion_request_respects_the_password_attempt_limit(monkeypatch):
    calls, client = _deletion_client(monkeypatch, seconds_left=300)
    response = _deletion_request(client)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "300"
    assert "verify" not in [call[0] for call in calls]


# An incorrect password is audited and refused
def test_deletion_request_refuses_an_incorrect_password(monkeypatch):
    calls, client = _deletion_client(monkeypatch, password_ok=False)
    response = _deletion_request(client)
    assert response.status_code == 403
    assert ("audit_alone", "privacy_deletion_requested") in calls
    assert "clear" not in [call[0] for call in calls]
    assert "begin" not in [call[0] for call in calls]


# A pending request prevents a second deletion request
def test_deletion_request_refuses_a_duplicate_pending_request(monkeypatch):
    calls, client = _deletion_client(
        monkeypatch,
        pending={"id": 12, "due_at": "2027-12-12 10:00:00"},
    )
    response = _deletion_request(client)
    assert response.status_code == 409
    assert "insert" not in [call[0] for call in calls]
    assert "audit" not in [call[0] for call in calls]


# A valid request is registered and audited in one transaction
def test_deletion_request_is_registered_with_twelve_months_retention(monkeypatch):
    calls, client = _deletion_client(monkeypatch)
    response = _deletion_request(client)

    assert response.status_code == 201
    body = response.get_json()

    assert body["request"]["id"] == 17
    assert body["request"]["status"] == "pending"
    assert body["request"]["due_at"] == "2027-12-12 10:00:00"

    insert_call = next(call for call in calls if call[0] == "insert")
    assert "INTERVAL 12 MONTH" in insert_call[1]

    assert ("audit", "privacy_deletion_requested", {
        "details": {
            "request_id": 17,
            "retention_months": 12,
            "due_at": "2027-12-12 10:00:00",
        }
    }) in calls

    names = [call[0] for call in calls]
    assert names.index("begin") < names.index("insert")
    assert names.index("insert") < names.index("audit")
    assert names.index("audit") < names.index("commit")

