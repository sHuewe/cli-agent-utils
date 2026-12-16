#!/bin/sh
set -eu
umask 077
: "${TLS_HOST:?TLS_HOST is required}"
case "$TLS_HOST" in cli-specialist|pydantic-specialist) ;; *) echo "Unexpected TLS host" >&2; exit 2 ;; esac

validate_existing() {
    [ -s /caller/ca.pem ] && [ -s /caller/token.txt ] &&
    grep -Eq '^[0-9a-f]{64}$' /caller/token.txt &&
    [ -s /server/server.crt ] && [ -s /server/server.key ] &&
    openssl verify -purpose sslserver -verify_hostname "$TLS_HOST" \
        -CAfile /caller/ca.pem /server/server.crt >/dev/null &&
    [ "$(openssl x509 -in /server/server.crt -pubkey -noout)" = \
      "$(openssl pkey -in /server/server.key -pubout)" ] &&
    cmp -s /caller/ca.pem /server/ca.pem &&
    cmp -s /caller/token.txt /server/token.txt
}
if [ -n "$(ls -A /server)" ] || [ -n "$(ls -A /caller)" ]; then
    validate_existing || { echo "Invalid existing demo credentials. Run docker compose down -v to rotate." >&2; exit 1; }
    echo "Reusing A2A demo certificates."
    exit 0
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 365 \
    -subj "/CN=A2A interoperability demo CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "subjectKeyIdentifier=hash" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$work/ca.key" -out "$work/ca.pem" >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -sha256 \
    -subj "/CN=$TLS_HOST" -keyout "$work/server.key" \
    -out "$work/server.csr" >/dev/null 2>&1
cat > "$work/server.ext" <<EOF
[server]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:$TLS_HOST
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
openssl x509 -req -in "$work/server.csr" -CA "$work/ca.pem" \
    -CAkey "$work/ca.key" -CAcreateserial -days 365 -sha256 \
    -extfile "$work/server.ext" -extensions server -out /server/server.crt >/dev/null 2>&1
cp "$work/server.key" /server/server.key
cp "$work/ca.pem" /server/ca.pem
cp "$work/ca.pem" /caller/ca.pem
openssl rand -hex 32 > /server/token.txt
cp /server/token.txt /caller/token.txt
chmod 0444 /server/server.crt /server/ca.pem /caller/ca.pem
chmod 0400 /server/server.key /server/token.txt /caller/token.txt
chown 10001:10001 /server/server.key /server/token.txt /caller/token.txt
validate_existing
echo "Generated isolated TLS certificate for $TLS_HOST."
