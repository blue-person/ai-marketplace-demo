# Import libraries
from urllib.parse import urlsplit
import requests
from flask import current_app


# Raised when a request to the external API fails at the network level
class ExternalApiError(RuntimeError):
	pass


# Send the API key as a bearer token only when one is configured
def _headers() -> dict:
	headers = {"Accept": "application/json"}
	key = current_app.config["EXTERNAL_API_KEY"]
	if key:
		headers["Authorization"] = f"Bearer {key}"
	return headers


# Build the full external API address for a path
def url(path: str) -> str:
	return f"{current_app.config['EXTERNAL_API_BASE_URL']}/{path.lstrip('/')}"


# Refuse an address that would send the key without TLS
def _require_https(address: str):
	if urlsplit(address).scheme != "https":
		raise ExternalApiError("Only https addresses are allowed")


# Send a GET request and turn network errors into ExternalApiError
def get(address: str, params: dict | None = None) -> requests.Response:
	_require_https(address)
	verify = current_app.config["EXTERNAL_API_VERIFY"]
	try:
		return requests.get(address, params=params, headers=_headers(), timeout=15, verify=verify)
	except requests.RequestException as error:
		raise ExternalApiError(str(error)) from error


# Send a POST request with a JSON body and turn network errors into ExternalApiError
def post(address: str, body: dict) -> requests.Response:
	_require_https(address)
	verify = current_app.config["EXTERNAL_API_VERIFY"]
	try:
		return requests.post(address, json=body, headers=_headers(), timeout=15, verify=verify)
	except requests.RequestException as error:
		raise ExternalApiError(str(error)) from error


# Return the identifiers of the models the external API offers and refuse an answer that is not a list of models
def list_models() -> list[str]:
	response = get(url("models"))
	if not response.ok:
		raise ExternalApiError(f"HTTP {response.status_code}")
	try:
		return [model["id"] for model in response.json()["data"]]
	except (ValueError, KeyError, TypeError) as error:
		raise ExternalApiError("The list of models has an unexpected format") from error


# Send the prompt to the model and return the text of the answer or raise ExternalApiError when it is unusable
def chat_completion(model: str, prompt: str) -> str:
	response = post(url("chat/completions"), {"model": model, "messages": [{"role": "user", "content": prompt}]})
	if not response.ok:
		raise ExternalApiError(f"HTTP {response.status_code}")
	try:
		content = response.json()["choices"][0]["message"]["content"]
	except (ValueError, KeyError, IndexError, TypeError) as error:
		raise ExternalApiError("The answer of the model has an unexpected format") from error
	if not isinstance(content, str) or not content.strip():
		raise ExternalApiError("The answer of the model is empty")
	return content
