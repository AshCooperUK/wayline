#!/bin/sh
set -eu
cd "$(dirname "$0")"
umask 077
docker compose version >/dev/null
docker info >/dev/null
if [ ! -f .env ]; then
    addr=$(hostname -I 2>/dev/null | awk '{ print $1 }')
    case "$addr" in
        192.168.*|10.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;;
        *) addr=127.0.0.1 ;;
    esac
    printf 'Dashboard bind address [%s] (use a trusted LAN only) ' "$addr"
    read -r bind
    bind=${bind:-$addr}
    case "$bind" in
        *[!0-9.]*|'') echo 'Enter an IPv4 address.' >&2; exit 1 ;;
        127.*|192.168.*|10.*|172.1[6-9].*|172.2[0-9].*|172.3[01].*) ;;
        *) echo 'Use loopback or a private LAN IPv4 address.' >&2; exit 1 ;;
    esac
    printf 'WAYLINE_BIND=%s\nWAYLINE_PORT=8787\n' "$bind" > .env
fi
if [ "${1:-}" = casaos ]; then
    docker compose build
    bind=$(sed -n 's/^WAYLINE_BIND=//p' .env)
    port=$(sed -n 's/^WAYLINE_PORT=//p' .env)
    case "$bind$port" in *[!0-9.]*|'') echo "Check .env"; exit 1;; esac
    sed -e '/^    build: /d' -e "s|^      - .*WAYLINE_BIND.*|      - \"$bind:$port:8787\"|" \
        -e "s|^  port_map: .*|  port_map: \"$port\"|" compose.yaml > casaos-import.yaml
    printf 'Import casaos-import.yaml in CasaOS Custom Install. The image is already built locally.\n'
    exit 0
fi
docker compose up -d --build --wait
printf '\nOpen https://%s\n' "$(docker compose port wayline 8787)"
docker compose exec -T wayline openssl x509 -in /data/cert.pem -noout -fingerprint -sha256
printf 'Private admin token (do not share)  '
docker compose exec -T wayline cat /data/admin-token
