FROM alpine:3.22
RUN apk add --no-cache openssl
COPY generate.sh /usr/local/bin/generate-audit-certs
# Windows checkouts may use CRLF; normalize before executing the script.
RUN sed -i 's/\r$//' /usr/local/bin/generate-audit-certs \
    && chmod 0755 /usr/local/bin/generate-audit-certs \
    && /bin/sh -n /usr/local/bin/generate-audit-certs
ENTRYPOINT ["/usr/local/bin/generate-audit-certs"]
