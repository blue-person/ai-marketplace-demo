# Import libraries
import pytest

# Import modules
from app import create_app, external_api, routes_general, security

# Constants
FOREIGN_ORIGIN = "https://attacker.example.test"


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

	def json(self):
		return self._body


# Ask the status as a signed in user and keep the addresses that the backend requested
def _status(app, monkeypatch, response, query=None):
	asked = []

	def answer(address, *arguments, **options):
		asked.append(address)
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


# An address sent by the user never decides where the backend connects
def test_the_status_ignores_an_address_of_the_user(app, monkeypatch):
	listing = FakeResponse(body={"data": []})
	_, asked = _status(app, monkeypatch, listing, query={"url": f"{FOREIGN_ORIGIN}/steal"})
	assert asked == [f"{app.config['EXTERNAL_API_BASE_URL']}/models"]


# The case of the health data asks for one sample because its service has no list of models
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
