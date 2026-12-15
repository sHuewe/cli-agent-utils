"""Check executor readiness through the actual verified TLS listener."""
import http.client
import ssl

context = ssl.create_default_context(cafile="/ca/ca.pem")
context.minimum_version = ssl.TLSVersion.TLSv1_2
connection = http.client.HTTPSConnection("sandbox-executor", 8443, context=context, timeout=2)
try:
    connection.request("GET", "/health")
    response = connection.getresponse()
    if response.status != 200:
        raise SystemExit(1)
finally:
    connection.close()
