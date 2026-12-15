FROM alpine:3.22
RUN apk add --no-cache openssl
COPY generate.sh /usr/local/bin/generate-sandbox-certs
RUN sed -i 's/\r$//' /usr/local/bin/generate-sandbox-certs \
    && chmod 0755 /usr/local/bin/generate-sandbox-certs \
    && /bin/sh -n /usr/local/bin/generate-sandbox-certs
ENTRYPOINT ["/usr/local/bin/generate-sandbox-certs"]
