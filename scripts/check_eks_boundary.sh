#!/bin/sh
# Test the module input without loading provider configuration, credentials or state.
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
sed -n '/^variable "public_access_cidrs" {/,/^}/p' terraform/modules/eks/variables.tf > "$work/main.tf"
grep -q 'Specify individual approved' "$work/main.tf"
check() {
    if terraform -chdir="$work" plan -lock=false -refresh=false -no-color -input=false \
        -var="public_access_cidrs=$1" >"$work/result" 2>&1; then
        test "$2" = pass
    else
        test "$2" = reject
        grep -q 'Specify individual approved' "$work/result"
    fi
    echo "$2 $1"
}
check '["192.0.2.9/32"]' pass
check '["0.0.0.0/0"]' reject
check '["192.0.2.9/32","198.51.100.0/24"]' reject
check '["::/32"]' reject
check '["bad/32"]' reject
check '[]' reject
check '["192.0.2.9/32","198.51.100.2/32"]' reject
