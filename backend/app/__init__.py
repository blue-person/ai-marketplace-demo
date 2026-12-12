# Import libraries
import logging
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

# Import modules
from . import (
	db,
	routes_admin,
	routes_agents,
	routes_auth,
	routes_credit,
	routes_executions,
	routes_general,
	routes_internal,
	routes_schedules,
	security,
)
from .config import load_config


# Create and configure the Flask application
def create_app() -> Flask:
	logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

	app = Flask(__name__)
	app.config.update(load_config())

	# Read the client address from the proxy and not from the request
	security.trust_one_proxy(app)

	# Check every request against CSRF by default
	app.before_request(security.reject_forged_request)

	# Forbid every cache from storing an answer of the API
	@app.after_request
	def forbid_caching(response):
		if request.path.startswith("/api/"):
			response.headers["Cache-Control"] = "no-store"
		return response

	# Register the route blueprints
	app.register_blueprint(routes_general.bp)
	app.register_blueprint(routes_auth.bp)
	app.register_blueprint(routes_admin.bp)
	app.register_blueprint(routes_agents.bp)
	app.register_blueprint(routes_credit.bp)
	app.register_blueprint(routes_executions.bp)
	app.register_blueprint(routes_schedules.bp)
	app.register_blueprint(routes_internal.bp)

	# Close the database connection when the request context ends
	app.teardown_appcontext(db.close)

	# Return HTTP errors as JSON instead of HTML pages
	@app.errorhandler(HTTPException)
	def http_error(error):
		return jsonify(error=error.description or error.name), error.code

	# Log unexpected errors and hide the details from the client
	@app.errorhandler(Exception)
	def unexpected_error(error):
		app.logger.exception("Unhandled error")
		return jsonify(error="Internal server error."), 500

	return app
