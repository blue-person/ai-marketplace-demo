#!/bin/sh

set -eu

CA=/certs/ca/ca.pem
SERVERS_DIR=/certs/servers
CA_KEY=/work/ca.key
NEW_CA=/work/ca.pem
DAYS=365
RENEW_MARGIN_SECONDS=2592000

# Server name and the user id that reads its key
SERVERS="web:101 backend:10001 db:999 mailpit:10004 mock-api:10002 dev:0"

# Servers opened from the host also accept the local names
names_of() {
    case "$1" in
        web | mailpit | dev) echo "DNS:$1,DNS:localhost,IP:127.0.0.1,IP:::1" ;;
        *) echo "DNS:$1" ;;
    esac
}

# Check the key owner and that the certificate chains and does not expire soon
server_is_valid() {
    cert="$SERVERS_DIR/$1/cert.pem"
    key="$SERVERS_DIR/$1/key.pem"
    [ -s "$cert" ] && [ -s "$key" ] || return 1
    [ "$(stat -c '%u %a' "$key")" = "$2 400" ] || return 1
    openssl verify -CAfile "$CA" -purpose sslserver -verify_hostname "$1" "$cert" >/dev/null 2>&1 || return 1
    openssl x509 -in "$cert" -noout -checkend "$RENEW_MARGIN_SECONDS" >/dev/null || return 1
    [ "$(openssl x509 -in "$cert" -noout -pubkey)" = "$(openssl pkey -in "$key" -pubout 2>/dev/null)" ]
}

# The set is valid when the authority and every pair are valid
set_is_valid() {
    [ -s "$CA" ] || return 1
    openssl x509 -in "$CA" -noout -checkend "$RENEW_MARGIN_SECONDS" >/dev/null 2>&1 || return 1
    for server in $SERVERS; do
        server_is_valid "${server%:*}" "${server#*:}" || return 1
    done
}

# Older volumes keep their keys so only the key owner is fixed
fix_key_owners() {
    for server in $SERVERS; do
        key="$SERVERS_DIR/${server%:*}/key.pem"
        if [ -f "$key" ]; then
            chown "${server#*:}" "$key"
        fi
    done
}

fix_key_owners

if set_is_valid; then
    echo "Keeping the current certificates"
    exit 0
fi

# Only the owner can read the new files
umask 077

# The key of the authority stays in memory and signs only this set
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days "$DAYS" \
    -subj "/CN=AI Agent Marketplace local CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$CA_KEY" -out "$NEW_CA"

for server in $SERVERS; do
    name="${server%:*}"
    owner="${server#*:}"
    cert="$SERVERS_DIR/$name/cert.pem"
    key="$SERVERS_DIR/$name/key.pem"
    rm -f "$cert" "$key"
    openssl req -x509 -CA "$NEW_CA" -CAkey "$CA_KEY" -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
        -days "$DAYS" -subj "/CN=$name" \
        -addext "subjectAltName=$(names_of "$name")" \
        -addext "basicConstraints=critical,CA:FALSE" \
        -addext "keyUsage=critical,digitalSignature" \
        -addext "extendedKeyUsage=serverAuth" \
        -keyout "$key" -out "$cert"
    chmod 400 "$key"
    chmod 444 "$cert"

    # Change the owner last so chmod works on files still owned by root
    chown "$owner" "$key"
done

rm -f "$CA_KEY"
cp -f "$NEW_CA" "$CA"
chmod 444 "$CA"

# Stop with an error if the new set does not pass the same checks
set_is_valid || { echo "The new certificates are not valid" >&2; exit 1; }
echo "Created a new certificate authority and the server certificates"
