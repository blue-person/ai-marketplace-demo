# Import libraries
import re
import pytest
from flask import request

# Import modules
from app import create_app, external_api, routes_admin, routes_executions, routes_general, security

# Constants
FOREIGN_ORIGIN = "https://attacker.example.test"
SCRIPT_HEADERS = {"X-Requested-With": "fetch", "Content-Type": "application/json"}
FORM_TYPES = ["application/x-www-form-urlencoded", "multipart/form-data", "text/plain"]


# Application with the real routes and the settings it needs to start
@pytest.fixture
def app(monkeypatch, tmp_path):
	ca_path = tmp_path / "ca.pem"
	ca_path.write_text("certificate")
	for name in ("SECRET_KEY", "DB_USER", "DB_PASSWORD"):
		monkeypatch.setenv(name, "value")
	monkeypatch.setenv("CASE", "marketplace")
	monkeypatch.setenv("TLS_CA_FILE", str(ca_path))
	monkeypatch.delenv("EXTERNAL_API_BASE_URL", raising=False)
	return create_app()


# Another origin receives no permission to read an answer or to send credentials
@pytest.mark.parametrize("method", ["GET", "OPTIONS"])
def test_no_answer_allows_another_origin(app, method):
	headers = {"Origin": FOREIGN_ORIGIN, "Access-Control-Request-Method": "POST"}
	response = app.test_client().open("/api/config", method=method, headers=headers)
	assert response.status_code == 200
	assert [name for name, _ in response.headers if name.lower().startswith("access-control-")] == []


# The public settings do not show the address of the external API
def test_the_public_settings_hide_the_external_api(app):
	assert "external_api" not in app.test_client().get("/api/config").get_json()


# Answer of the external API with a status and a JSON body
class FakeResponse:
	def __init__(self, status_code=200, body=None):
		self.status_code = status_code
		self.ok = status_code < 400
		self._body = body

	# Return the body like the real response
	def json(self):
		return self._body


# Options that the last status check sent to the external API
options_sent = {}


# Read the status as a signed in user and record the addresses
def _status(app, monkeypatch, response, query=None):
	asked = []
	options_sent.clear()

	# Record the address and raise or return the fake answer
	def answer(address, *arguments, **options):
		asked.append(address)
		options_sent.update(options)
		if isinstance(response, Exception):
			raise response
		return response

	monkeypatch.setattr(security, "current_user", lambda: {"id": 1})
	monkeypatch.setattr(routes_general, "current_user", lambda: {"id": 1})
	monkeypatch.setattr(external_api, "get", answer)
	monkeypatch.setattr(external_api, "post", lambda address, body: pytest.fail("the status must not call a model"))
	return app.test_client().get("/api/external-api/status", query_string=query), asked


# A service that lists its models is available and no model is called
def test_a_service_that_lists_its_models_is_available(app, monkeypatch):
	response, asked = _status(app, monkeypatch, FakeResponse(body={"data": [{"id": "a/one"}]}))
	assert response.get_json() == {"available": True, "message": "The AI service is available."}
	assert asked == [f"{app.config['EXTERNAL_API_BASE_URL']}/models"]


# A failure gives the same generic message without the detail of the error
@pytest.mark.parametrize(
	"failure",
	[external_api.ExternalApiError("mock-api refused the connection"), FakeResponse(503), FakeResponse(body={})],
)
def test_a_failure_gives_a_generic_message(app, monkeypatch, failure):
	response, _ = _status(app, monkeypatch, failure)
	assert response.status_code == 200
	assert response.get_json() == {"available": False, "message": "The AI service is not available."}


# The status check waits only a few seconds for the external API
@pytest.mark.parametrize("case_key", ["marketplace", "healthsync"])
def test_the_status_waits_only_three_seconds(app, monkeypatch, case_key):
	app.config["CASE"] = {**app.config["CASE"], "key": case_key}
	_status(app, monkeypatch, FakeResponse(body={"data": []}))
	assert options_sent["timeout"] == 3


# An address sent by the user never decides where the backend connects
def test_the_status_ignores_an_address_of_the_user(app, monkeypatch):
	listing = FakeResponse(body={"data": []})
	_, asked = _status(app, monkeypatch, listing, query={"url": f"{FOREIGN_ORIGIN}/steal"})
	assert asked == [f"{app.config['EXTERNAL_API_BASE_URL']}/models"]


# The health case asks for a sample since it has no model list
@pytest.mark.parametrize("status_code, available", [(200, True), (500, False)])
def test_the_health_case_asks_for_a_sample(app, monkeypatch, status_code, available):
	app.config["CASE"] = {**app.config["CASE"], "key": "healthsync"}
	response, asked = _status(app, monkeypatch, FakeResponse(status_code))
	assert response.get_json()["available"] is available
	assert asked == [f"{app.config['EXTERNAL_API_BASE_URL']}/dataPoints"]


# Without a session the status is not given
def test_the_status_needs_a_session(app):
	assert app.test_client().get("/api/external-api/status").status_code == 401


# The example that called a model does not exist any more
def test_the_example_route_is_gone(app):
	assert app.test_client().get("/api/example/external-api").status_code == 404


# Spy on every view and return the unsafe routes and the views reached
def _spy_on_unsafe_routes(app, monkeypatch) -> tuple[list, list]:
	reached = []
	for endpoint in list(app.view_functions):
		monkeypatch.setitem(
			app.view_functions, endpoint, lambda endpoint=endpoint, **kwargs: reached.append(endpoint) or {}
		)
	routes = []
	for rule in app.url_map.iter_rules():
		for method in sorted(rule.methods - set(security.SAFE_METHODS)):
			routes.append((method, re.sub(r"<[^>]+>", "1", rule.rule)))
	return routes, reached


# Every kind of write route is in the list
def test_the_routes_that_change_data_are_found(app, monkeypatch):
	routes, _ = _spy_on_unsafe_routes(app, monkeypatch)
	expected = {
		("POST", "/api/auth/register"),
		("POST", "/api/auth/login"),
		("POST", "/api/auth/logout"),
		("PUT", "/api/accounts/1"),
		("POST", "/api/accounts/1/api-key"),
		("POST", "/api/agents"),
		("POST", "/api/agents/1/executions"),
		("POST", "/api/schedules/1/cancel"),
		("POST", "/api/credit/transfers"),
		("POST", "/api/admin/accounts/1/suspend"),
		("POST", "/api/internal/schedules/1/launch"),
	}
	assert expected <= set(routes)


# A request from this site with the header passes every route
def test_every_route_accepts_a_request_of_this_site(app, monkeypatch):
	routes, reached = _spy_on_unsafe_routes(app, monkeypatch)
	for method, path in routes:
		response = app.test_client().open(path, method=method, headers=SCRIPT_HEADERS, data="{}")
		assert response.status_code == 200, (method, path)
	assert len(reached) == len(routes)


# A request without the header never reaches a view
@pytest.mark.parametrize("content_type", ["application/json", *FORM_TYPES])
def test_every_route_refuses_a_request_without_the_header(app, monkeypatch, content_type):
	routes, reached = _spy_on_unsafe_routes(app, monkeypatch)
	for method, path in routes:
		headers = {"Origin": FOREIGN_ORIGIN, "Content-Type": content_type}
		response = app.test_client().open(path, method=method, headers=headers, data="a=1")
		assert response.status_code == 403, (method, path)
	assert reached == []


# The types that a form can send are refused even with the header
@pytest.mark.parametrize("content_type", FORM_TYPES)
def test_every_route_refuses_the_types_of_a_form(app, monkeypatch, content_type):
	routes, reached = _spy_on_unsafe_routes(app, monkeypatch)
	for method, path in routes:
		headers = {"X-Requested-With": "fetch", "Content-Type": content_type}
		response = app.test_client().open(path, method=method, headers=headers, data="a=1")
		assert response.status_code == 415, (method, path)
	assert reached == []


# A bearer key is not sent by browsers so no header is needed
def test_a_request_with_a_bearer_key_needs_no_header(app, monkeypatch):
	routes, reached = _spy_on_unsafe_routes(app, monkeypatch)
	for method, path in routes:
		response = app.test_client().open(path, method=method, headers={"Authorization": "Bearer mk_abc"})
		assert response.status_code == 200, (method, path)
	assert len(reached) == len(routes)


# Other Authorization values must not skip the check
@pytest.mark.parametrize("value", ["Basic dXNlcjpwYXNz", "Bearer", "Bearer   ", "mk_abc", ""])
def test_another_authorization_header_does_not_skip_the_check(app, monkeypatch, value):
	routes, reached = _spy_on_unsafe_routes(app, monkeypatch)
	for method, path in routes:
		response = app.test_client().open(path, method=method, headers={"Authorization": value})
		assert response.status_code == 403, (method, path)
	assert reached == []


# A route that is added later is protected without a decorator
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_new_route_is_protected_by_default(app, method):
	app.add_url_rule("/api/new", "new", dict, methods=[method])
	assert app.test_client().open("/api/new", method=method, json={}).status_code == 403
	assert app.test_client().open("/api/new", method=method, headers=SCRIPT_HEADERS, data="{}").status_code == 200


# The preflight of another origin receives no permission to send the header
def test_a_preflight_of_another_origin_gets_no_permission(app):
	headers = {
		"Origin": FOREIGN_ORIGIN,
		"Access-Control-Request-Method": "POST",
		"Access-Control-Request-Headers": "x-requested-with, content-type",
	}
	response = app.test_client().options("/api/auth/login", headers=headers)
	assert [name for name, _ in response.headers if name.lower().startswith("access-control-")] == []


# Call a read route that writes using fakes that count writes
def _read_that_writes(app, monkeypatch, path, role, method="GET", headers=None):
	writes = []
	user = {"id": 1, "role": role, "status": "active"}
	monkeypatch.setattr(security, "current_user", lambda: user)
	monkeypatch.setattr(security, "api_key_actor", lambda: security.Actor(1, role, "active"))
	monkeypatch.setattr(routes_executions.executions, "expire_stale", lambda account_id: writes.append("refund"))
	monkeypatch.setattr(routes_executions.executions, "own_executions", lambda account_id: [])
	monkeypatch.setattr(routes_executions, "_balance", lambda account_id: "0")
	monkeypatch.setattr(routes_admin.audit, "list_events", lambda **filters: [])
	monkeypatch.setattr(routes_admin.audit, "record_alone", lambda *args, **kwargs: writes.append("event"))
	response = app.test_client().open(path, method=method, headers=headers or {})
	return response.status_code, writes


# A cross site read with the cookie writes nothing
@pytest.mark.parametrize("method", ["GET", "HEAD"])
@pytest.mark.parametrize("path, role", [("/api/executions", "company"), ("/api/admin/audit", "admin")])
def test_a_read_that_writes_refuses_a_session_without_the_header(app, monkeypatch, path, role, method):
	assert _read_that_writes(app, monkeypatch, path, role, method) == (403, [])


# With the header the read works and the write happens
@pytest.mark.parametrize(
	"path, role, write", [("/api/executions", "company", "refund"), ("/api/admin/audit", "admin", "event")]
)
def test_a_read_that_writes_accepts_the_header(app, monkeypatch, path, role, write):
	headers = {"X-Requested-With": "fetch"}
	assert _read_that_writes(app, monkeypatch, path, role, headers=headers) == (200, [write])


# Only a bearer key replaces the header
@pytest.mark.parametrize("value", ["Basic dXNlcjpwYXNz", "Bearer", "mk_abc"])
@pytest.mark.parametrize("path, role", [("/api/executions", "company"), ("/api/admin/audit", "admin")])
def test_another_authorization_header_does_not_replace_the_header_of_a_read(app, monkeypatch, path, role, value):
	assert _read_that_writes(app, monkeypatch, path, role, headers={"Authorization": value}) == (403, [])


# A client with a key lists its executions without the header
def test_a_key_lists_the_executions_without_the_header(app, monkeypatch):
	headers = {"Authorization": "Bearer mk_abc"}
	assert _read_that_writes(app, monkeypatch, "/api/executions", "company", headers=headers) == (200, ["refund"])


# The audit log needs a session and not only a key
def test_a_key_does_not_open_the_audit_log(app, monkeypatch):
	monkeypatch.setattr(security, "current_user", lambda: None)
	response = app.test_client().get("/api/admin/audit", headers={"Authorization": "Bearer mk_abc"})
	assert response.status_code == 401


# Every answer of the API forbids storage even on errors
@pytest.mark.parametrize(
	"method, path, status",
	[
		("GET", "/api/config", 200),
		("GET", "/api/auth/me", 401),
		("GET", "/api/admin/accounts", 401),
		("GET", "/api/missing", 404),
		("GET", "/api/auth/login", 405),
		("POST", "/api/auth/login", 403),
	],
)
def test_every_api_answer_forbids_caching(app, method, path, status):
	response = app.test_client().open(path, method=method)
	assert response.status_code == status
	assert response.headers["Cache-Control"] == "no-store"


# An unexpected error also forbids storage
def test_an_unexpected_error_forbids_caching(app, monkeypatch):

	# Raise an error from the health view
	def fail():
		raise RuntimeError("boom")

	monkeypatch.setitem(app.view_functions, "general.health", fail)
	response = app.test_client().get("/api/health")
	assert response.status_code == 500
	assert response.headers["Cache-Control"] == "no-store"


# The directory needs a session
def test_the_directory_needs_a_session(app):
	assert app.test_client().get("/api/directory?q=a").status_code == 401


# The real application reads the client address from the proxy and not from the client
def test_the_application_trusts_only_the_address_added_by_the_proxy(app):
	app.add_url_rule("/address", "address", lambda: request.remote_addr)
	headers = {"X-Forwarded-For": "6.6.6.6, 203.0.113.9"}
	response = app.test_client().get("/address", headers=headers, environ_overrides={"REMOTE_ADDR": "172.18.0.7"})
	assert response.get_data(as_text=True) == "203.0.113.9"


# The public settings carry what the privacy notice shows
def test_the_public_settings_carry_the_privacy_notice_data(app):
	data = app.test_client().get("/api/config").get_json()
	assert data["privacy_notice_version"] == "2026-12-12"
	assert data["privacy_contact"] == app.config["SECURITY_CONTACT_EMAIL"]
