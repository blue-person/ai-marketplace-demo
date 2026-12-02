# Import libraries
import threading
from flask import Flask, current_app

# Import modules
from app import background


# The function runs in another thread inside the app of the request and the caller gets the result later
def test_run_later_runs_in_another_thread_with_the_app_context():
	app = Flask("test")
	seen = {}

	def task(value):
		seen["thread"] = threading.current_thread().name
		seen["app"] = current_app.name
		return value * 2

	with app.app_context():
		future = background.run_later(task, 21)
	assert future.result(timeout=5) == 42
	assert seen["app"] == "test"
	assert seen["thread"] != threading.current_thread().name


# A failure is logged and does not reach the request
def test_run_later_survives_a_failure():
	def task():
		raise RuntimeError("broken")

	with Flask("test").app_context():
		assert background.run_later(task).result(timeout=5) is None
