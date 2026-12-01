# Creates the certificates of the project and exits
FROM alpine:3.22
RUN apk add --no-cache openssl
COPY --chmod=755 make-certs.sh /usr/local/bin/make-certs
CMD ["make-certs"]
