#!/bin/bash
# Linux x86_64 CI only. Use an isolated copy to protect local Lambda packages and state.
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar --exclude=.terraform --exclude='.checks' --exclude=.build --exclude='*.zip' --exclude='*.tfplan' --exclude='*.tfvars*' --exclude='*.tfstate*' --exclude='__pycache__' -cf - terraform control-plane fis | tar -C "$work" -xf -
cd "$work"
ln -s control-plane control_plane
export PYTHONPATH="$work" AWS_EC2_METADATA_DISABLED=true
terraform -chdir=terraform fmt -recursive -check
python -m pip install --no-compile -r terraform/recovery/requirements-linux.txt --target terraform/recovery/.build
python terraform/recovery/package.py
python terraform/recovery/package_advisor.py
python terraform/dr/package.py
mkdir -p terraform/dr/.checks/wheels
python -m pip download --no-deps --only-binary=:all: --dest terraform/dr/.checks/wheels psycopg==3.3.11 psycopg-binary==3.3.11 typing-extensions==4.15.0
curl -fsSL --retry 2 --max-time 30 https://truststore.pki.rds.amazonaws.com/ap-south-1/ap-south-1-bundle.pem -o terraform/dr/.checks/ca.pem
python terraform/dr/package_clients.py
python -m pip install --no-compile -r terraform/healing/requirements-linux.txt --target "$work/crypto"
python terraform/healing/package.py "$work/crypto"
python terraform/monitoring/package.py
# File hash input only for validation in the disposable tree. Never deploy this copy.
cp terraform/monitoring/collector.zip terraform/monitoring/monitor.zip
export TF_PLUGIN_CACHE_DIR="$work/plugins"
mkdir "$TF_PLUGIN_CACHE_DIR"
for root in terraform terraform/{dr,fis,healing,healing-admin,monitoring,recovery}; do
  terraform -chdir="$root" init -backend=false -input=false -no-color
  terraform -chdir="$root" validate -no-color
done
terraform -chdir=terraform test -no-color
