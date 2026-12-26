#!/bin/sh
# Execute inside the Lambda Linux runtime with no host credentials or network.
set -eu
docker run --rm --network none --platform linux/amd64 --entrypoint python3 \
 -e PSYCOPG_IMPL=binary -e LAMBDA_TASK_ROOT=/tmp/package \
 -v "$PWD/clients.zip:/tmp/clients.zip:ro" public.ecr.aws/lambda/python:3.12 -c '
import sys,zipfile,ssl,platform
zipfile.ZipFile("/tmp/clients.zip").extractall("/tmp/package")
sys.path.insert(0,"/tmp/package")
from control_plane.recovery import dr_client
ctx=ssl.create_default_context(cafile="/tmp/package/rds.pem")
assert len(ctx.get_ca_certs())>0
assert dr_client.psycopg.pq.__impl__=="binary"
print(sys.version,platform.machine(),dr_client.psycopg.__version__,ctx.cert_store_stats())
assert callable(dr_client.handler)
'
