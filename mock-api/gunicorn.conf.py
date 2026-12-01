# Import libraries
import ssl

# Constants
bind = "0.0.0.0:9000"
workers = 2
threads = 4
accesslog = "-"
certfile = "/certs/server/cert.pem"
keyfile = "/certs/server/key.pem"


# Accept only TLS 1.3
def ssl_context(conf, default_ssl_context_factory):
	context = default_ssl_context_factory()
	context.minimum_version = ssl.TLSVersion.TLSv1_3
	return context
