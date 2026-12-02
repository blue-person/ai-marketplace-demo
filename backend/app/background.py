# Import libraries
import logging
from concurrent.futures import Future, ThreadPoolExecutor
from flask import current_app

# Log singleton
log = logging.getLogger(__name__)

# Constants
WORKER_THREADS = 2

# Threads that do the work that no answer waits for
workers = ThreadPoolExecutor(max_workers=WORKER_THREADS, thread_name_prefix="background")


# Run the function inside the app context of the request that asked for it and log a failure that nobody else would see
def _run_in_context(app, function, arguments: tuple):
	with app.app_context():
		try:
			return function(*arguments)
		except Exception:
			log.exception("Background task %s failed", function.__name__)
			return None


# Run the function in a thread so the answer takes the same time whatever the function does
def run_later(function, *arguments) -> Future:
	return workers.submit(_run_in_context, current_app._get_current_object(), function, arguments)
