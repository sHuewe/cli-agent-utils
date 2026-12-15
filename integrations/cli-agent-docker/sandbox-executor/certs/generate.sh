#!/bin/sh
set -eu
umask 077
ca=/ca/ca.pem
cert=/server/server.crt
key=/server/server.key
token=/auth/token

validate() {
    openssl verify -purpose sslserver -verify_hostname sandbox-executor \
        -CAfile "$ca" "$cert" || return 1
    cert_pub=$(openssl x509 -in "$cert" -pubkey -noout) || return 1
    key_pub=$(openssl pkey -in "$key" -pubout) || return 1
    [ "$cert_pub" = "$key_pub" ] || return 1
    [ -f "$token" ] && grep -Eq '^[a-f0-9]{64}$' "$token"
}

if [ -e "$ca" ] || [ -e "$cert" ] || [ -e "$key" ] || [ -e "$token" ]; then
    if ! validate; then
        echo "Invalid sandbox TLS or authentication material. Stop the stack and rotate sandbox-only volumes." >&2
        exit 1
    fi
    echo "Reusing sandbox TLS and authentication material."
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 365 \
    -subj "/CN=cli-agent sandbox demo CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" \
    -keyout "$work/ca.key" -out "$work/ca.pem"
openssl req -new -newkey rsa:2048 -nodes -sha256 \
    -subj "/CN=sandbox-executor" -keyout "$work/server.key" -out "$work/server.csr"
cat > "$work/server.ext" <<'EOF'
[server]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:sandbox-executor
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
openssl x509 -req -in "$work/server.csr" -CA "$work/ca.pem" \
    -CAkey "$work/ca.key" -CAcreateserial -days 365 -sha256 \
    -extfile "$work/server.ext" -extensions server -out "$work/server.crt"
cp "$work/ca.pem" "$ca"
chmod 0444 "$ca"
cp "$work/server.crt" "$cert"
chmod 0444 "$cert"
cp "$work/server.key" "$key"
chmod 0400 "$key"
openssl rand -hex 32 > "$token"
chown 0:10001 "$token"
chmod 0440 "$token"
validate
echo "Generated sandbox TLS and authentication material."
