#!/bin/bash
# One-shot configuration applied on every `docker compose up` (idempotent).
# Settings for the master realm live here because the realm import never
# touches an existing realm (and master always exists).
set -euo pipefail

K=/opt/keycloak/bin/kcadm.sh
SERVER=http://keycloak:8080/auth

for i in $(seq 1 60); do
  if $K config credentials --server "$SERVER" --realm master \
       --user "$KEYCLOAK_ADMIN" --password "$KEYCLOAK_ADMIN_PASSWORD" >/dev/null 2>&1; then
    break
  fi
  [ "$i" = 60 ] && { echo "keycloak not reachable" >&2; exit 1; }
  sleep 3
done

# Admin console in Japanese
$K update realms/master \
  -s internationalizationEnabled=true \
  -s 'supportedLocales=["ja"]' \
  -s defaultLocale=ja
ADMIN_ID=$($K get users -r master -q username="$KEYCLOAK_ADMIN" -q exact=true --fields id --format csv --noquotes)
$K update "users/$ADMIN_ID" -r master -s 'attributes.locale=["ja"]'

# demo realm: refuse to register a second passkey on an authenticator that already
# holds one of the user's passkeys (excludeCredentials). Also set in demo-realm.json;
# applied here so that realms imported before the setting existed get it too.
$K update realms/demo -s webAuthnPolicyPasswordlessAvoidSameAuthenticatorRegister=true

echo "keycloak-init: done"
