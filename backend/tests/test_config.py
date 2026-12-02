# Import libraries
import pytest

# Import modules
from app.config import db_params, load_config


# Set the required variables and a certificate file for the authority
@pytest.fixture
def ca_path(monkeypatch, tmp_path):
	path = tmp_path / "ca.pem"
	path.write_text("certificate")
	for name in ("SECRET_KEY", "DB_USER", "DB_PASSWORD"):
		monkeypatch.setenv(name, "value")
	monkeypatch.setenv("CASE", "marketplace")
	monkeypatch.setenv("TLS_CA_FILE", str(path))
	monkeypatch.delenv("EXTERNAL_API_BASE_URL", raising=False)
	return str(path)


# The simulator is verified only against the local authority
def test_the_simulator_is_verified_with_the_local_authority(ca_path):
	config = load_config()
	assert config["EXTERNAL_API_BASE_URL"].startswith("https://mock-api:9000/")
	assert config["EXTERNAL_API_VERIFY"] == ca_path


# Another service is verified only against the public authorities
def test_another_service_is_verified_with_the_public_authorities(monkeypatch, ca_path):
	monkeypatch.setenv("EXTERNAL_API_BASE_URL", "https://api.example.test/v1/")
	config = load_config()
	assert config["EXTERNAL_API_BASE_URL"] == "https://api.example.test/v1"
	assert config["EXTERNAL_API_VERIFY"] is True


# An address without TLS stops the application
@pytest.mark.parametrize("address", ["http://api.example.test/v1", "api.example.test/v1", "ftp://api.example.test"])
def test_an_address_without_tls_is_refused(monkeypatch, ca_path, address):
	monkeypatch.setenv("EXTERNAL_API_BASE_URL", address)
	with pytest.raises(RuntimeError, match="https"):
		load_config()


# A missing certificate of the authority stops the application
@pytest.mark.parametrize("path", ["", "/nonexistent/ca.pem"])
def test_a_missing_authority_certificate_is_refused(monkeypatch, ca_path, path):
	monkeypatch.setenv("TLS_CA_FILE", path)
	with pytest.raises(RuntimeError, match="TLS_CA_FILE"):
		load_config()


# The database connection requires TLS 1.3 and verifies the identity of the server
def test_the_database_connection_verifies_the_server(ca_path):
	params = db_params()
	assert params["ssl_ca"] == ca_path
	assert params["ssl_verify_cert"] is True
	assert params["ssl_verify_identity"] is True
	assert params["tls_versions"] == ["TLSv1.3"]


# The public address has a default, loses its final slash and needs TLS
def test_the_public_address(monkeypatch, ca_path):
	assert load_config()["PUBLIC_URL"] == "https://localhost:8443"
	monkeypatch.setenv("PUBLIC_URL", "https://site.test/")
	assert load_config()["PUBLIC_URL"] == "https://site.test"
	monkeypatch.setenv("PUBLIC_URL", "http://site.test")
	with pytest.raises(RuntimeError, match="https"):
		load_config()


# The contact for reports has a default inside the case, can be set and must be an email
def test_the_security_contact(monkeypatch, ca_path):
	assert load_config()["SECURITY_CONTACT_EMAIL"] == "security@marketplace.test"
	monkeypatch.setenv("SECURITY_CONTACT_EMAIL", "Reports@Site.Test")
	assert load_config()["SECURITY_CONTACT_EMAIL"] == "reports@site.test"
	monkeypatch.setenv("SECURITY_CONTACT_EMAIL", "not an email")
	with pytest.raises(RuntimeError, match="SECURITY_CONTACT_EMAIL"):
		load_config()
