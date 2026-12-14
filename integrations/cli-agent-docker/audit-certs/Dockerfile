FROM alpine:3.22
RUN apk add --no-cache openssl
COPY generate.sh /usr/local/bin/generate-audit-certs
RUN chmod 0755 /usr/local/bin/generate-audit-certs
ENTRYPOINT ["/usr/local/bin/generate-audit-certs"]
