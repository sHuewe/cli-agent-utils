#!/bin/sh
set -eu
umask 077

ca=/ca/demo-ca.pem

# Only the API agent may write its per-process token; assistant-ui receives
# the volume read-only and has supplementary group 10001.
chown 10001:10001 /api-auth
chmod 0750 /api-auth

validate_server() {
    hostname=$1
    cert=$2
    key=$3
    openssl verify -purpose sslserver -verify_hostname "$hostname" \
        -CAfile "$ca" "$cert" || return 1
    cert_pub=$(openssl x509 -in "$cert" -pubkey -noout) || return 1
    key_pub=$(openssl pkey -in "$key" -pubout) || return 1
    [ "$cert_pub" = "$key_pub" ]
}

validate_all() {
    validate_server audit-collector /server/collector.crt /server/collector.key \
        && validate_server demo-mcp /mcp/mcp.crt /mcp/mcp.key
}

# Never silently replace a trust anchor while a running client may still use it.
# The old audit-only volumes lack an MCP keypair; explicitly rotate them.
if [ -e "$ca" ] || [ -e /server/collector.crt ] || [ -e /server/collector.key ] \
    || [ -e /mcp/mcp.crt ] || [ -e /mcp/mcp.key ]; then
    if ! validate_all; then
        echo "Invalid, expired or incomplete demo TLS material. Stop the stack and run docker compose down -v to rotate." >&2
        exit 1
    fi
    echo "Reusing existing demo TLS certificates."
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
openssl req -x509 -newkey rsa:3072 -nodes -sha256 -days 365 \
    -subj "/CN=cli-agent Docker demo CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "subjectKeyIdentifier=hash" \
    -keyout "$work/ca.key" -out "$work/ca.pem"

issue_server() {
    hostname=$1
    cert=$2
    key=$3
    uid=$4
    openssl req -new -newkey rsa:2048 -nodes -sha256 \
        -subj "/CN=$hostname" \
        -keyout "$work/$hostname.key" -out "$work/$hostname.csr"

    cat > "$work/$hostname.ext" <<EOF
[server]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:$hostname
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EOF

    openssl x509 -req -in "$work/$hostname.csr" -CA "$work/ca.pem" \
        -CAkey "$work/ca.key" -CAcreateserial -days 365 -sha256 \
        -extfile "$work/$hostname.ext" -extensions server -out "$work/$hostname.crt"

    cp "$work/$hostname.crt" "$cert"
    chmod 0444 "$cert"
    cp "$work/$hostname.key" "$key"
    chmod 0400 "$key"
    chown "$uid:$uid" "$key"
}

# Both leaf certificates are issued by the same ephemeral CA signing key,
# but each service receives only its own private key.
issue_server audit-collector /server/collector.crt /server/collector.key 10001
issue_server demo-mcp /mcp/mcp.crt /mcp/mcp.key 10002
cp "$work/ca.pem" "$ca"
chmod 0444 "$ca"
validate_all
echo "Generated dedicated demo TLS certificates for the collector and MCP server."
