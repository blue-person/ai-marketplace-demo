# Import libraries
import pytest

# Import modules
from app import create_app, external_api, security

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


# An address sent by the user never decides where the backend connects
def test_the_example_ignores_an_address_of_the_user(app, monkeypatch):
	asked = []
	reply = {"choices": [{"message": {"content": "Hello"}}]}

	class Response:
		def json(self):
			return reply

	monkeypatch.setattr(security, "current_user", lambda: {"id": 1})
	monkeypatch.setattr(external_api, "get", lambda address, params=None: asked.append(address) or Response())
	monkeypatch.setattr(external_api, "post", lambda address, body: asked.append(address) or Response())
	response = app.test_client().get("/api/example/external-api", query_string={"url": f"{FOREIGN_ORIGIN}/steal"})
	assert response.status_code == 200
	assert asked == [f"{app.config['EXTERNAL_API_BASE_URL']}/chat/completions"]
