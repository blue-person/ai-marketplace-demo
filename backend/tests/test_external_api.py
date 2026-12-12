# Import libraries
import pytest
from flask import Flask

# Import modules
from app import external_api


# Answer that keeps the status and the JSON body of a response
class FakeResponse:
	def __init__(self, status_code=200, body=None, invalid_json=False):
		self.status_code = status_code
		self.ok = status_code < 400
		self._body = body
		self._invalid_json = invalid_json

	def json(self):
		if self._invalid_json:
			raise ValueError("not json")
		return self._body


# Answer the next request of the module with the given response
def _answer(monkeypatch, response):
	monkeypatch.setattr(external_api, "get", lambda address, params=None, **options: response)
	monkeypatch.setattr(external_api, "url", lambda path: f"https://api.test/{path}")


# The identifiers are read from the data list
def test_list_models_returns_the_identifiers(monkeypatch):
	_answer(monkeypatch, FakeResponse(body={"data": [{"id": "a/one", "name": "One"}, {"id": "a/two"}]}))
	assert external_api.list_models() == ["a/one", "a/two"]


# An answer with an error status is a failure of the external API
def test_list_models_refuses_an_error_status(monkeypatch):
	_answer(monkeypatch, FakeResponse(status_code=503))
	with pytest.raises(external_api.ExternalApiError):
		external_api.list_models()


# A body with the wrong shape is an external API failure
@pytest.mark.parametrize("body", [{"models": []}, {"data": [{"name": "x"}]}, {"data": 5}, [1, 2], None])
def test_list_models_refuses_an_unexpected_shape(monkeypatch, body):
	_answer(monkeypatch, FakeResponse(body=body))
	with pytest.raises(external_api.ExternalApiError):
		external_api.list_models()


# A body that cannot be decoded is a failure of the external API
def test_list_models_refuses_a_body_that_is_not_json(monkeypatch):
	_answer(monkeypatch, FakeResponse(invalid_json=True))
	with pytest.raises(external_api.ExternalApiError):
		external_api.list_models()


# The address of the models list is built from the configured base
def test_list_models_asks_for_the_models_path(monkeypatch):
	asked = []
	monkeypatch.setattr(external_api, "url", lambda path: asked.append(path) or f"https://api.test/{path}")
	monkeypatch.setattr(external_api, "get", lambda address, params=None, **options: FakeResponse(body={"data": []}))
	with Flask("test").app_context():
		external_api.list_models()
	assert asked == ["models"]


# Answer the next post and keep the body that was sent
def _answer_post(monkeypatch, response):
	sent = []
	monkeypatch.setattr(external_api, "url", lambda path: f"https://api.test/{path}")
	monkeypatch.setattr(external_api, "post", lambda address, body: sent.append((address, body)) or response)
	return sent


# The prompt is sent as one user message and the text is returned
def test_chat_completion_sends_the_prompt_and_returns_the_text(monkeypatch):
	body = {"choices": [{"message": {"role": "assistant", "content": "Hello back"}}]}
	sent = _answer_post(monkeypatch, FakeResponse(body=body))
	assert external_api.chat_completion("a/one", "Hello") == "Hello back"
	assert sent == [
		("https://api.test/chat/completions", {"model": "a/one", "messages": [{"role": "user", "content": "Hello"}]})
	]


# An error status is a failure of the external API
def test_chat_completion_refuses_an_error_status(monkeypatch):
	_answer_post(monkeypatch, FakeResponse(status_code=502))
	with pytest.raises(external_api.ExternalApiError):
		external_api.chat_completion("a/one", "Hello")


# An answer with the wrong shape or no text is an external API failure
@pytest.mark.parametrize(
	"body",
	[
		{},
		{"choices": []},
		{"choices": [{}]},
		{"choices": [{"message": {}}]},
		{"choices": [{"message": {"content": None}}]},
		{"choices": [{"message": {"content": 5}}]},
		{"choices": [{"message": {"content": "   "}}]},
		{"choices": "x"},
		[1],
		None,
	],
)
def test_chat_completion_refuses_an_unexpected_answer(monkeypatch, body):
	_answer_post(monkeypatch, FakeResponse(body=body))
	with pytest.raises(external_api.ExternalApiError):
		external_api.chat_completion("a/one", "Hello")


# A body that is not JSON is a failure of the external API
def test_chat_completion_refuses_a_body_that_is_not_json(monkeypatch):
	_answer_post(monkeypatch, FakeResponse(invalid_json=True))
	with pytest.raises(external_api.ExternalApiError):
		external_api.chat_completion("a/one", "Hello")


# Application that holds the values the module reads from the configuration
def _app():
	app = Flask("test")
	app.config.update(EXTERNAL_API_KEY="secret", EXTERNAL_API_VERIFY="/certs/ca/ca.pem")
	return app


# Every request verifies the certificate with the configured authorities
@pytest.mark.parametrize("method, arguments", [("get", ()), ("post", ({},))])
def test_a_request_verifies_the_certificate(monkeypatch, method, arguments):
	sent = {}
	monkeypatch.setattr(external_api.requests, method, lambda address, **options: sent.update(options))
	with _app().app_context():
		getattr(external_api, method)("https://api.test/models", *arguments)
	assert sent["verify"] == "/certs/ca/ca.pem"


# An address without TLS is refused before anything is sent
@pytest.mark.parametrize("method, arguments", [("get", ()), ("post", ({},))])
def test_a_request_without_tls_is_not_sent(monkeypatch, method, arguments):
	sent = []
	monkeypatch.setattr(external_api.requests, method, lambda address, **options: sent.append(address))
	with _app().app_context(), pytest.raises(external_api.ExternalApiError):
		getattr(external_api, method)("http://api.test/models", *arguments)
	assert sent == []


# A request waits fifteen seconds unless the caller asks for less
@pytest.mark.parametrize("options, expected", [({}, 15), ({"timeout": 3}, 3)])
def test_a_request_waits_for_the_time_it_is_given(monkeypatch, options, expected):
	sent = {}
	monkeypatch.setattr(external_api.requests, "get", lambda address, **kwargs: sent.update(kwargs))
	with _app().app_context():
		external_api.get("https://api.test/models", **options)
	assert sent["timeout"] == expected


# The list of models passes the time limit to the request
def test_list_models_passes_the_time_limit(monkeypatch):
	received = {}

	# Keep the options of the request and answer with an empty list
	def answer(address, params=None, **options):
		received.update(options)
		return FakeResponse(body={"data": []})

	monkeypatch.setattr(external_api, "url", lambda path: f"https://api.test/{path}")
	monkeypatch.setattr(external_api, "get", answer)
	external_api.list_models(timeout=3)
	assert received["timeout"] == 3
