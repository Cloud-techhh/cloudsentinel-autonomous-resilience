#!/bin/sh
# Local disposable PostgreSQL TLS fixture. Never use an external database.
set -eu
umask 077
work=$(mktemp -d)
id=''
finish() {
  if [ -n "$id" ]; then docker stop "$id" >/dev/null; fi
  python3 -c 'import sys,shutil; shutil.rmtree(sys.argv[1])' "$work"
}
trap finish EXIT
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
cat >"$work/test.cnf" <<'EOF'
[req]
distinguished_name = dn
x509_extensions = ext
prompt = no
[dn]
CN=localhost
[ext]
subjectAltName=DNS:localhost
basicConstraints=critical,CA:TRUE
EOF
openssl req -newkey rsa:2048 -nodes -x509 -days 1 -config "$work/test.cnf" -keyout "$work/key" -out "$work/rds.pem" 2>/dev/null
id=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_PASSWORD postgres:16-alpine sh -ec '
while [ ! -f /tmp/ready ]; do sleep 1; done
chown postgres /tmp/key /tmp/rds.pem
chmod 600 /tmp/key
exec docker-entrypoint.sh postgres -c ssl=on -c ssl_cert_file=/tmp/rds.pem -c ssl_key_file=/tmp/key')
docker cp "$work/key" "$id:/tmp/key"
docker cp "$work/rds.pem" "$id:/tmp/rds.pem"
docker exec "$id" touch /tmp/ready
export LAMBDA_TASK_ROOT="$work"
export CSDR_LOCAL_PORT=$(docker port "$id" 5432/tcp | cut -d: -f2)
for i in $(seq 1 30); do
  docker exec "$id" pg_isready -h 127.0.0.1 -U postgres >/dev/null && break
  sleep 1
done
if [ "${1:-}" = "--all" ]; then
  "${P:-python3}" -m unittest discover -s tests -v
  exit 0
fi
"${P:-python3}" -m unittest -v tests.test_dr_clients tests.test_dr_ledger tests.test_postgres_dr tests.test_dr_acceptance tests.test_dr_safety tests.test_dr_watchdog
