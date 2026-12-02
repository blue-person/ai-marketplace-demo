# Import libraries
import smtplib
from flask import Flask

# Import modules
from app import mail


# SMTP connection that keeps the order of the calls and can refuse STARTTLS
class FakeSmtp:
	def __init__(self, calls, offers_starttls):
		self.calls = calls
		self.offers_starttls = offers_starttls

	def __enter__(self):
		return self

	def __exit__(self, *arguments):
		return False

	def starttls(self, context):
		if not self.offers_starttls:
			raise smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server.")
		self.calls.append(("starttls", context))

	def send_message(self, message):
		self.calls.append(("send_message", message["To"]))


# Send one email through the fake server and return the result and the calls
def _send(monkeypatch, offers_starttls):
	calls = []
	monkeypatch.setattr(mail.smtplib, "SMTP", lambda *arguments, **options: FakeSmtp(calls, offers_starttls))
	monkeypatch.setattr(mail.tls, "client_context", lambda: "verified context")
	app = Flask("test")
	app.config.update(SMTP_HOST="mailpit", SMTP_PORT=1025, MAIL_FROM="no-reply@marketplace.test")
	with app.app_context():
		return mail.send("someone@marketplace.test", "Subject", "Body"), calls


# The email is sent only after STARTTLS with the verified context
def test_the_email_is_sent_after_starttls(monkeypatch):
	sent, calls = _send(monkeypatch, offers_starttls=True)
	assert sent is True
	assert calls == [("starttls", "verified context"), ("send_message", "someone@marketplace.test")]


# A server without STARTTLS receives no email
def test_nothing_is_sent_without_starttls(monkeypatch):
	sent, calls = _send(monkeypatch, offers_starttls=False)
	assert sent is False
	assert calls == []


# The email goes out through the background thread and the call returns at once
def test_send_later_hands_the_email_to_the_background(monkeypatch):
	seen = []
	monkeypatch.setattr(mail.background, "run_later", lambda function, *args: seen.append((function, args)) or "future")
	assert mail.send_later("someone@marketplace.test", "Subject", "Body") == "future"
	assert seen == [(mail.send, ("someone@marketplace.test", "Subject", "Body"))]
