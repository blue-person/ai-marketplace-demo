# Import libraries
import os
import ssl
from pathlib import Path


# Return the local CA file and stop when it is missing
def ca_file() -> str:
	path = os.environ.get("TLS_CA_FILE", "")
	if not Path(path).is_file():
		raise RuntimeError("TLS_CA_FILE must point to the certificate of the certificate authority")
	return path


# Verify servers with the local CA and accept only TLS 1.3
def client_context() -> ssl.SSLContext:
	context = ssl.create_default_context(cafile=ca_file())
	context.minimum_version = ssl.TLSVersion.TLSv1_3
	return context
