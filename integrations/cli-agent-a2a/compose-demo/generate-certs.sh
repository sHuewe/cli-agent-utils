#!/bin/sh
set -eu
umask 077

validate_peer() {
    name=$1
    dir=$2
    openssl verify -purpose sslserver -verify_hostname "$name" \
        -CAfile /caller/ca.pem "$dir/server.crt" >/dev/null || return 1
    [ "$(openssl x509 -in "$dir/server.crt" -pubkey -noout)" = "$(openssl pkey -in "$dir/server.key" -pubout)" ] || return 1
    cmp -s /caller/ca.pem "$dir/ca.pem" || return 1
    cmp -s "/caller/$name.token" "$dir/token.txt" || return 1
    grep -Eq '^[0-9a-f]{64}$' "$dir/token.txt"
}

validate_all() {
    validate_peer catalog-agent /catalog && validate_peer support-agent /support \
        && ! cmp -s /caller/catalog-agent.token /caller/support-agent.token
}

# Preserve the CA and tokens across ordinary restarts; do not silently
# replace incomplete or expired material while another container may use it.
if [ -n "$(ls -A /caller)" ] || [ -n "$(ls -A /catalog)" ] || [ -n "$(ls -A /support)" ]; then
    if ! validate_all; then
        echo "Invalid or incomplete demo credentials; stop and run docker compose down -v to rotate." >&2
        exit 1
    fi
    echo "Reusing demo A2A certificates and tokens."
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 365 \
    -subj "/CN=cli-agent A2A demo CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" \
    -keyout "$work/ca.key" -out "$work/ca.pem"

issue_peer() {
    name=$1
    dir=$2
    openssl req -new -newkey rsa:2048 -nodes -sha256 \
        -subj "/CN=$name" -keyout "$work/$name.key" -out "$work/$name.csr"
    cat > "$work/$name.ext" <<EOF
[server]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:$name
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF
    openssl x509 -req -in "$work/$name.csr" -CA "$work/ca.pem" \
        -CAkey "$work/ca.key" -CAcreateserial -days 365 -sha256 \
        -extfile "$work/$name.ext" -extensions server -out "$dir/server.crt"
    cp "$work/$name.key" "$dir/server.key"
    cp "$work/ca.pem" "$dir/ca.pem"
    openssl rand -hex 32 > "$dir/token.txt"
    cp "$dir/token.txt" "/caller/$name.token"
    chmod 0444 "$dir/server.crt" "$dir/ca.pem"
    chmod 0400 "$dir/server.key" "$dir/token.txt" "/caller/$name.token"
    chown 10001:10001 "$dir/server.key" "$dir/token.txt" "/caller/$name.token"
}

issue_peer catalog-agent /catalog
issue_peer support-agent /support
cp "$work/ca.pem" /caller/ca.pem
chmod 0444 /caller/ca.pem
validate_all
echo "Generated isolated A2A TLS credentials."
