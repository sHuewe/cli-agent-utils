#!/bin/sh
set -eu
umask 077

ca=/ca/demo-ca.pem
cert=/server/collector.crt
key=/server/collector.key

validate() {
    openssl verify -purpose sslserver -verify_hostname audit-collector \
        -CAfile "$ca" "$cert" || return 1
    cert_pub=$(openssl x509 -in "$cert" -pubkey -noout) || return 1
    key_pub=$(openssl pkey -in "$key" -pubout) || return 1
    [ "$cert_pub" = "$key_pub" ]
}

# Never silently replace a trust anchor while a running client may still use it.
if [ -e "$ca" ] || [ -e "$cert" ] || [ -e "$key" ]; then
    if ! validate; then
        echo "Invalid or incomplete demo TLS material. Stop the stack and run docker compose down -v to rotate." >&2
        exit 1
    fi
    echo "Reusing existing demo audit TLS certificates."
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 365 \
    -subj "/CN=cli-agent Docker audit demo CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" \
    -keyout "$work/ca.key" -out "$work/ca.pem"

openssl req -new -newkey rsa:2048 -nodes -sha256 \
    -subj "/CN=audit-collector" \
    -keyout "$work/collector.key" -out "$work/collector.csr"

cat > "$work/server.ext" <<'EOF'
[server]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:audit-collector
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF

openssl x509 -req -in "$work/collector.csr" -CA "$work/ca.pem" \
    -CAkey "$work/ca.key" -CAcreateserial -days 365 -sha256 \
    -extfile "$work/server.ext" -extensions server -out "$work/collector.crt"

# Root owns public trust material. Only the collector UID can read its key.
cp "$work/ca.pem" "$ca"
chmod 0444 "$ca"
cp "$work/collector.crt" "$cert"
chmod 0444 "$cert"
cp "$work/collector.key" "$key"
chmod 0400 "$key"
chown 10001:10001 "$key"
validate
echo "Generated dedicated demo audit TLS certificates."
