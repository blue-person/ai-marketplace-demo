# Import libraries
import pytest
from flask import Flask

# Import modules
from app import routes_auth as auth
from app import security
from app.login_throttle import Reservation
from app.rbac import Actor
from app.routes_auth import bp


# App with only the auth routes and no database, enough for the routes that do not read it
def _client():
	app = Flask("test")
	app.secret_key = "test"
	app.register_blueprint(bp)
	return app.test_client()


# A form is not read as data, so the type of account that it carries is never seen
def test_the_register_route_does_not_read_a_form():
	client = _client()
	client.application.config["CASE"] = {"roles": {"company": {"public_registration": True}}}
	response = client.post("/api/auth/register", data={"role": "company"})
	assert response.status_code == 400
	assert "account type" in response.get_data(as_text=True)


# Sign up with the first role of the case and the data that the tests choose
def _register(**changes):
	client = _client()
	client.application.config["CASE"] = {"roles": {"company": {"public_registration": True, "requires_approval": True}}}
	body = {
		"name": "Test Person",
		"email": "test.person@marketplace.test",
		"password": "Violin7Harbor!Quartz42",
		"role": "company",
	}
	return client.post("/api/auth/register", json={**body, **changes})


# A password that follows a known pattern is refused with the reason before anything is saved
def test_the_register_route_refuses_a_guessable_password():
	response = _register(password="Qwerty123456789!")
	assert response.status_code == 400
	assert "too easy to guess" in response.get_data(as_text=True)


# The name of the person counts, so a password made of it is refused
def test_the_register_route_refuses_a_password_made_of_the_name():
	response = _register(name="Quokka Smith", password="Quokka2026!Quokka2026!")
	assert response.status_code == 400
	assert "too easy to guess" in response.get_data(as_text=True)


# The email of the person counts too, so a password made of its words is refused
def test_the_register_route_refuses_a_password_made_of_the_email():
	response = _register(email="quokka.smith@marketplace.test", password="Quokka2026!Quokka2026!")
	assert response.status_code == 400
	assert "too easy to guess" in response.get_data(as_text=True)


# A password above the maximum gets the rules and never reaches the estimator, which fails above 72 characters
def test_the_register_route_checks_the_length_before_the_estimator():
	response = _register(password="Violin7Harbor!Quartz42" * 4)
	assert response.status_code == 400
	assert auth.PASSWORD_RULES in response.get_data(as_text=True)


# A link or an image on another page cannot sign the user out with a GET
def test_logout_refuses_a_get_request():
	assert _client().get("/api/auth/logout").status_code == 405


# The interface signs out with a POST
def test_logout_accepts_a_post_request():
	assert _client().post("/api/auth/logout").status_code == 200


# Constants
LOGIN_ANSWER = {
	"title": "We could not sign you in.",
	"error": "Please check that you entered your credentials correctly, "
	"or check your email in case your account is still under review by our team.",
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


# Replace the database, the hash and the counter and return the list of calls and the client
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


# A locked email gets a 429 with the minutes and the header and the password is not checked
def test_a_locked_email_gets_a_429_and_the_password_is_not_checked(monkeypatch):
	calls, client = _login_client(monkeypatch, seconds_left=1500)
	response = client.post("/api/auth/login", json=_credentials())
	assert response.status_code == 429
	assert response.headers["Retry-After"] == "1500"
	assert response.get_json() == {"error": "The account is locked. Try again in 25 minutes."}
	assert [name for name, *_ in calls] == ["reserve"]


# The minutes are rounded up and one minute is singular
@pytest.mark.parametrize(
	"seconds, text", [(1, "1 minute."), (60, "1 minute."), (61, "2 minutes."), (7200, "120 minutes.")]
)
def test_the_minutes_are_rounded_up(monkeypatch, seconds, text):
	_, client = _login_client(monkeypatch, seconds_left=seconds)
	assert client.post("/api/auth/login", json=_credentials()).get_json()["error"].endswith(text)


# A locked email that does not exist gets the same answer as one that does
def test_an_email_without_account_gets_the_same_lock_answer(monkeypatch):
	_, client = _login_client(monkeypatch, account=None, seconds_left=900)
	response = client.post("/api/auth/login", json=_credentials("nobody@x.test"))
	assert response.status_code == 429
	assert response.get_json() == {"error": "The account is locked. Try again in 15 minutes."}


# The attempt is counted before the password is checked
def test_the_attempt_is_counted_before_the_password_is_checked(monkeypatch):
	calls, client = _login_client(monkeypatch)
	client.post("/api/auth/login", json=_credentials())
	names = [name for name, *_ in calls]
	assert names.index("reserve") < names.index("verify")


# The counter uses the email stored in the account and not the spelling that was typed
def test_the_counter_uses_the_stored_email(monkeypatch):
	calls, client = _login_client(monkeypatch)
	client.post("/api/auth/login", json=_credentials("dév1@marketplace.test"))
	assert calls[0] == ("reserve", STORED_EMAIL, None)
	assert ("clear", STORED_EMAIL) in calls


# An email without account is counted with the typed text and without an account id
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


# A good password clears the counter and starts a session of the server with its token in the cookie
def test_a_good_login_clears_the_counter_and_starts_a_server_session(monkeypatch):
	calls, client = _login_client(monkeypatch)
	response = client.post("/api/auth/login", json=_credentials())
	assert response.status_code == 200
	assert ("clear", STORED_EMAIL) in calls
	assert ("start", 5) in calls
	with client.session_transaction() as stored:
		assert stored["sid"] == "tok"
		assert "account_id" not in stored


# A good password of an account that cannot sign in keeps the count and starts nothing
def test_a_good_password_of_a_pending_account_keeps_the_count(monkeypatch):
	calls, client = _login_client(monkeypatch, account={**ACCOUNT, "status": "pending"})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	assert "clear" not in [name for name, *_ in calls]
	assert "start" not in [name for name, *_ in calls]


# A password that is too long counts as a failed attempt and is not hashed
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


# A failed attempt that closed the lock writes the event of the lock after the failure
def test_a_failed_tenth_attempt_writes_the_event_of_the_lock(monkeypatch):
	calls, client = _login_client(monkeypatch, password_ok=False, lock={"closed_level": 1, "closed_seconds": 1800})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	events = [name for kind, name in (c for c in calls if c[0] == "audit")]
	assert events == ["authn_login_fail", "authn_account_locked"]


# A good tenth attempt removes the lock so no event of a lock is written
def test_a_good_tenth_attempt_writes_no_event_of_a_lock(monkeypatch):
	calls, client = _login_client(monkeypatch, lock={"closed_level": 1, "closed_seconds": 1800})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 200
	assert "authn_account_locked" not in [name for kind, name in (c for c in calls if c[0] == "audit")]


# Replace the database and the emails of the sign up and record what was sent
def _fake_signup(monkeypatch, duplicate):
	calls = {"links": [], "notices": []}

	def create(values, details):
		if duplicate:
			raise auth.DuplicateError
		return "tok"

	monkeypatch.setattr(auth, "_create_account", create)
	monkeypatch.setattr(auth.verification, "send_link", lambda *args: calls["links"].append(args))
	monkeypatch.setattr(auth, "notify_existing_owner", lambda email: calls["notices"].append(email))
	return calls


# A new email and one that is already registered get the same status and the same body
def test_the_sign_up_answers_the_same_for_a_new_and_a_registered_email(monkeypatch):
	new_calls = _fake_signup(monkeypatch, duplicate=False)
	new = _register()
	known_calls = _fake_signup(monkeypatch, duplicate=True)
	known = _register()
	assert new.status_code == known.status_code == 201
	assert new.get_data() == known.get_data()
	assert len(new_calls["links"]) == 1 and new_calls["notices"] == []
	assert known_calls["links"] == [] and known_calls["notices"] == ["test.person@marketplace.test"]


# Constants of the password change
USER = {"id": 5, "name": "Dev", "email": STORED_EMAIL, "role": "developer", "status": "active"}
NEW_PASSWORD = "Violin7Harbor!Quartz42"


# Replace the session, the counter, the checks and the writes and return the list of calls and the client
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


# A good change replaces the hash, forgets the failures, rotates the session and sends the notice
def test_a_good_change_replaces_the_hash_and_the_session(monkeypatch):
	calls, client = _change_client(monkeypatch)
	response = _change(client)
	assert response.status_code == 200
	assert ("change", 5, "stored-hash", f"hash-of-{NEW_PASSWORD}") in calls
	assert ("clear", STORED_EMAIL) in calls
	assert ("mail", STORED_EMAIL, "Your password was changed") in calls
	with client.session_transaction() as stored:
		assert stored["sid"] == "new-token"


# The attempt is counted before the current password is checked
def test_the_attempt_is_counted_before_the_current_password_is_checked(monkeypatch):
	calls, client = _change_client(monkeypatch)
	_change(client)
	names = [name for name, *_ in calls]
	assert names.index("reserve") < names.index("verify") < names.index("change")


# A locked account gets the 429 of the sign in and nothing is checked or changed
def test_a_locked_account_cannot_change_the_password(monkeypatch):
	calls, client = _change_client(monkeypatch, seconds_left=900)
	response = _change(client)
	assert response.status_code == 429
	assert response.headers["Retry-After"] == "900"
	assert [name for name, *_ in calls] == ["reserve"]


# A wrong current password is refused with a 403 and not with the 401 that ends the session of the interface
def test_a_wrong_current_password_is_refused_and_recorded(monkeypatch):
	calls, client = _change_client(monkeypatch, password_ok=False, lock={"closed_level": 1, "closed_seconds": 1800})
	response = _change(client)
	assert response.status_code == 403
	assert "current password is not correct" in response.get_data(as_text=True)
	names = [name for name, *_ in calls]
	assert "audit" in names and "record_lock" in names
	assert "change" not in names and "clear" not in names and "mail" not in names


# A current password that is too long counts as a failure and is not hashed
def test_a_current_password_that_is_too_long_counts_as_a_failure(monkeypatch):
	calls, client = _change_client(monkeypatch)
	assert _change(client, current="x" * 65).status_code == 403
	names = [name for name, *_ in calls]
	assert "reserve" in names and "verify" not in names and "change" not in names


# A new password that breaks the rules is refused before the counter is touched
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


# When another change won the race the answer is a 409 and nothing else happens
def test_a_lost_race_gets_a_409_and_changes_nothing_else(monkeypatch):
	calls, client = _change_client(monkeypatch, new_session=None)
	assert _change(client).status_code == 409
	names = [name for name, *_ in calls]
	assert "clear" not in names and "mail" not in names


# Account of the recovery links
RESET_ACCOUNT = {"id": 5, "name": "Dev", "email": STORED_EMAIL, "role": "developer", "status": "active"}


# Replace the recovery module and the email and return the list of calls and the client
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


# An email that is not an email gets a 400 and asks for nothing
def test_the_forgot_route_refuses_a_text_that_is_not_an_email(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	assert client.post("/api/auth/forgot-password", json={"email": "not an email"}).status_code == 400
	assert calls == []


# A good link and a good password reset the password, tell the owner and start no session
def test_a_reset_replaces_the_password_and_starts_no_session(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	response = client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD})
	assert response.status_code == 200
	assert ("reset", "tok", f"hash-of-{NEW_PASSWORD}") in calls
	assert ("mail", STORED_EMAIL, "Your password was reset") in calls
	with client.session_transaction() as stored:
		assert "sid" not in stored


# A link that is not valid gets the same 400 for a missing, a long and an unknown token and no password is read
@pytest.mark.parametrize("token", ["", "x" * 101, "unknown"])
def test_an_invalid_link_is_refused(monkeypatch, token):
	calls, client = _recovery_client(monkeypatch, account=None)
	response = client.post("/api/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD})
	assert response.status_code == 400
	assert "The link is not valid or has expired." in response.get_data(as_text=True)
	assert "reset" not in [name for name, *_ in calls]


# A password that is refused does not spend the link
@pytest.mark.parametrize("new", ["short", "Qwerty123456789!", "correct horse battery staple"])
def test_a_refused_password_leaves_the_link_alive(monkeypatch, new):
	calls, client = _recovery_client(monkeypatch)
	assert client.post("/api/auth/reset-password", json={"token": "tok", "new_password": new}).status_code == 400
	assert "reset" not in [name for name, *_ in calls]


# The words of the account and the score of an administrator apply to the new password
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


# A link spent by another request while this one ran is refused and no email goes out
def test_a_link_spent_in_the_meantime_is_refused(monkeypatch):
	calls, client = _recovery_client(monkeypatch, reset_result="spent")
	assert (
		client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD}).status_code == 400
	)
	assert "mail" not in [name for name, *_ in calls]


# A token that is too long is refused before the database is asked about it
def test_a_long_token_does_not_reach_the_database(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	assert (
		client.post("/api/auth/reset-password", json={"token": "x" * 101, "new_password": NEW_PASSWORD}).status_code
		== 400
	)
	assert calls == []


# The failed attempt that closes the lock warns the owner with the email and the seconds of the lock
def test_the_attempt_that_closes_the_lock_warns_the_owner(monkeypatch):
	calls, client = _login_client(monkeypatch, password_ok=False, lock={"closed_level": 2, "closed_seconds": 3600})
	assert client.post("/api/auth/login", json=_credentials()).status_code == 401
	assert ("warn", STORED_EMAIL, 3600) in calls


# An email without an account also reaches the warning, which decides in the background, so the answer is the same
def test_an_email_without_an_account_reaches_the_warning_too(monkeypatch):
	calls, client = _login_client(monkeypatch, account=None, lock={"closed_level": 1, "closed_seconds": 1800})
	response = client.post("/api/auth/login", json=_credentials("nobody@marketplace.test"))
	assert response.status_code == 401
	assert ("warn", "nobody@marketplace.test", 1800) in calls


# No warning for a failure that closes no lock, for a locked answer or for a good password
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


# The answer of the sign up has a title and a text that claim nothing about the account
def test_the_sign_up_answer_has_a_title_and_claims_nothing_about_the_account(monkeypatch):
	_fake_signup(monkeypatch, duplicate=False)
	body = _register().get_json()
	assert body == {
		"title": "Check your email",
		"message": "We received your request and we sent you an email so you can continue. "
		"If you do not see it, check the spam folder.",
	}
	assert "created" not in body["message"].lower() and "account" not in body["message"].lower()


# The new account gets the verification email with its status
def test_the_verification_email_of_a_new_account_gets_its_status(monkeypatch):
	calls = _fake_signup(monkeypatch, duplicate=False)
	_register()
	assert calls["links"][0][3] == "pending"


# A person with the right password and a pending account gets the email and the same answer as any failure
def test_a_pending_account_with_the_right_password_gets_the_email(monkeypatch):
	calls, client = _login_client(monkeypatch, account={**ACCOUNT, "status": "pending"})
	response = client.post("/api/auth/login", json=_credentials())
	assert response.status_code == 401
	assert response.get_json() == LOGIN_ANSWER
	assert ("pending", STORED_EMAIL) in calls


# A wrong password, an unknown email and an active account send nothing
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


# Every failure of the sign in says the same, whatever the reason and the state of the account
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


# A reset closes the session that this browser held for another account and says so
def test_a_reset_closes_the_session_of_another_account_in_the_browser(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	with client.session_transaction() as stored:
		stored["sid"] = "session-of-another-account"
	response = client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD})
	assert response.get_json()["signed_out"] is True
	assert "signed you out" in response.get_json()["message"]
	assert ("end", "session-of-another-account") in calls
	with client.session_transaction() as stored:
		assert "sid" not in stored


# A reset in a browser without a session closes nothing
def test_a_reset_without_a_session_closes_nothing(monkeypatch):
	calls, client = _recovery_client(monkeypatch)
	response = client.post("/api/auth/reset-password", json={"token": "tok", "new_password": NEW_PASSWORD})
	assert response.get_json()["signed_out"] is False
	assert "end" not in [name for name, *_ in calls]


# A sign in closes the session that the browser held before, so it does not stay valid in the server
def test_a_sign_in_closes_the_session_of_before(monkeypatch):
	calls, client = _login_client(monkeypatch)
	monkeypatch.setattr(auth.sessions, "end", lambda token: calls.append(("end", token)))
	with client.session_transaction() as stored:
		stored["sid"] = "session-of-before"
	assert client.post("/api/auth/login", json=_credentials()).status_code == 200
	assert ("end", "session-of-before") in calls
	with client.session_transaction() as stored:
		assert stored["sid"] == "tok"
