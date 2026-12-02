# Import libraries
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from flask import current_app

# Logger of the background tasks
log = logging.getLogger(__name__)

# Constants
WORKER_THREADS = 2

# Threads for work that no response waits for
workers = ThreadPoolExecutor(max_workers=WORKER_THREADS, thread_name_prefix="background")


# Run the function in the app context and log its failures
def _run_in_context(app, function, arguments: tuple):
	with app.app_context():
		try:
			return function(*arguments)
		except Exception:
			log.exception("Background task %s failed", function.__name__)
			return None


# Run the function in a thread so the response does not wait
def run_later(function, *arguments) -> Future:
	return workers.submit(_run_in_context, current_app._get_current_object(), function, arguments)
