# Application server for the backend (replaces the Flask development server).
import ssl

bind = "0.0.0.0:8000"
workers = 2
threads = 2
timeout = 30
accesslog = "-"
errorlog = "-"
loglevel = "info"

# Made by the certs service
certfile = "/certs/server/cert.pem"
keyfile = "/certs/server/key.pem"


# Accept only TLS 1.3
def ssl_context(conf, default_ssl_context_factory):
	context = default_ssl_context_factory()
	context.minimum_version = ssl.TLSVersion.TLSv1_3
	return context
