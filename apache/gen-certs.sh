#!/bin/sh
# Generates a local CA and a server certificate for example.com into apache/certs/.
# Import apache/certs/ca.crt into the browser's OS trust store: WebAuthn/passkeys
# are blocked on pages with certificate errors.
# The CA is name-constrained to example.com, so it cannot sign other domains.
# Re-running keeps an existing CA (so it stays trusted) and only re-issues the server cert.
set -eu

DOMAIN=${1:-example.com}
DIR=$(cd "$(dirname "$0")" && pwd)/certs
mkdir -p "$DIR"
cd "$DIR"

if [ ! -f ca.key ]; then
  openssl req -x509 -nodes -newkey rsa:3072 -days 3650 -sha256 \
    -keyout ca.key -out ca.crt \
    -subj "/CN=Local Dev CA ($DOMAIN)" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "nameConstraints=critical,permitted;DNS:$DOMAIN"
fi

openssl req -nodes -newkey rsa:2048 -sha256 \
  -keyout server.key -out server.csr -subj "/CN=$DOMAIN"
cat > server.ext <<EOF
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:$DOMAIN
EOF
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -days 397 -sha256 -extfile server.ext -out server.crt
rm -f server.csr server.ext
chmod 600 ca.key server.key
# Apache inside the container runs as root at startup and reads the key then.

echo "Generated in $DIR:"
ls -l "$DIR"
