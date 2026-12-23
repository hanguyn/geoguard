#!/bin/sh
set -eu
umask 077
mkdir -p /keys/gateway /keys/gateway-02 /keys/gateway-03 /keys/agent /token
chmod 0700 /keys/gateway /keys/gateway-02 /keys/gateway-03 /keys/agent /token
for role in gateway gateway-02 gateway-03 agent; do
  if [ "${GEOGUARD_ROTATE_KEYS:-0}" = 1 ] || [ ! -s "/keys/$role/private" ]; then
    tmp="$(mktemp "/keys/$role/.private.XXXXXX")"
    wg genkey > "$tmp"
    mv "$tmp" "/keys/$role/private"
  fi
  chmod 0600 "/keys/$role/private"
done
# Retain the first gateway and client key paths used by existing deployments.
for role in gateway gateway-02 gateway-03; do
  tmp="$(mktemp "/keys/$role/.peer-public.XXXXXX")"
  wg pubkey < /keys/agent/private > "$tmp"
  chmod 0600 "$tmp"
  mv "$tmp" "/keys/$role/peer-public"
  if [ "$role" = gateway ]; then peer=peer-public; else peer="peer-public-${role#gateway-}"; fi
  tmp="$(mktemp "/keys/agent/.peer-public.XXXXXX")"
  wg pubkey < "/keys/$role/private" > "$tmp"
  chmod 0600 "$tmp"
  mv "$tmp" "/keys/agent/$peer"
done
if [ ! -s /token/token ]; then
  tmp="$(mktemp /token/.token.XXXXXX)"
  python -c 'import secrets; print(secrets.token_hex(32))' > "$tmp"
  chmod 0400 "$tmp"
  mv "$tmp" /token/token
fi
echo 'Lab keys and internal service token provisioned.'
