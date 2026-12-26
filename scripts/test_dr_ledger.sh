#!/bin/sh
set -eu
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
id=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_PASSWORD postgres:16-alpine)
trap 'docker stop "$id" >/dev/null' EXIT
export CSDR_LOCAL_PORT=$(docker port "$id" 5432/tcp | cut -d: -f2)
for i in $(seq 1 30); do
  docker exec "$id" pg_isready -h 127.0.0.1 -U postgres >/dev/null && break
  sleep 1
done
"${P:-python3}" -m unittest -v tests.test_dr_ledger tests.test_postgres_dr
