# Import libraries
import json
import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

# Import modules
from .email_address import InvalidEmailError, normalize_email
from .sessions import ABSOLUTE_TIMEOUT_SECONDS
from .tls import ca_file

# Constants
CASES_ROOT = Path(__file__).resolve().parents[2] / "cases"
DEFAULT_PUBLIC_URL = "https://localhost:8443"


# Read the case.json of the case named in CASE
def load_case() -> dict:
	case_key = os.environ.get("CASE", "healthsync").lower()
	with open(CASES_ROOT / case_key / "case.json", encoding="utf-8") as file:
		data = json.load(file)
	data["key"] = case_key
	return data


# Build MySQL parameters that require TLS and check the authority and server name
def db_params() -> dict:
	return {
		"host": os.environ.get("DB_HOST", "db"),
		"port": int(os.environ.get("DB_PORT", "3306")),
		"user": os.environ["DB_USER"],
		"password": os.environ["DB_PASSWORD"],
		"database": os.environ.get("MYSQL_DATABASE", "app"),
		"connection_timeout": 5,
		"ssl_ca": ca_file(),
		"ssl_verify_cert": True,
		"ssl_verify_identity": True,
		"tls_versions": ["TLSv1.3"],
	}


# Read the address where people report an attempt that was not theirs, with a default inside the case
def security_contact(case: dict) -> str:
	address = os.environ.get("SECURITY_CONTACT_EMAIL", "").strip() or f"security@{case['key']}.test"
	try:
		return normalize_email(address)
	except InvalidEmailError as error:
		raise RuntimeError("SECURITY_CONTACT_EMAIL must be an email address") from error


# Pick the address of the external API and the authorities that verify it
def external_api_settings(case: dict) -> dict:
	custom_url = os.environ.get("EXTERNAL_API_BASE_URL", "").strip()
	address = custom_url or case["external_api"]["simulator_url"]
	if urlsplit(address).scheme != "https":
		raise RuntimeError("EXTERNAL_API_BASE_URL must start with https://")

	# The local authority signs only the simulator and other services use the public authorities
	verify = True if custom_url else ca_file()
	return {"EXTERNAL_API_BASE_URL": address.rstrip("/"), "EXTERNAL_API_VERIFY": verify}


# Read the public address of the site that the links of the emails use, never the one of the request
def public_url() -> str:
	address = os.environ.get("PUBLIC_URL", "").strip() or DEFAULT_PUBLIC_URL
	if urlsplit(address).scheme != "https":
		raise RuntimeError("PUBLIC_URL must start with https://")
	return address.rstrip("/")


# Build the Flask configuration values from the environment and the case
def load_config() -> dict:
	case = load_case()

	# Keep the session cookie away from scripts, plain HTTP and other sites
	return {
		"SECRET_KEY": os.environ["SECRET_KEY"],
		"SESSION_COOKIE_NAME": "session",
		"SESSION_COOKIE_HTTPONLY": True,
		"SESSION_COOKIE_SECURE": True,
		"SESSION_COOKIE_SAMESITE": "Lax",
		"PERMANENT_SESSION_LIFETIME": timedelta(seconds=ABSOLUTE_TIMEOUT_SECONDS),
		"CASE": case,
		"DB": db_params(),
		"SMTP_HOST": os.environ.get("SMTP_HOST", "mailpit"),
		"SMTP_PORT": int(os.environ.get("SMTP_PORT", "1025")),
		"PUBLIC_URL": public_url(),
		"SECURITY_CONTACT_EMAIL": security_contact(case),
		"MAIL_FROM": os.environ.get("MAIL_FROM", f"no-reply@{case['key']}.test"),
		**external_api_settings(case),
		"EXTERNAL_API_KEY": os.environ.get("EXTERNAL_API_KEY", ""),
	}
