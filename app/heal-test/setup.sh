#!/bin/sh
set -eu
test "$(kubectl config current-context)" = kind-cloudsentinel-local
case "$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')" in
  https://127.0.0.1:*) ;;
  *) exit 1 ;;
esac
ns=cloudsentinel-heal-test
kubectl create namespace "$ns"
kubectl -n "$ns" apply -f app/heal-test/rbac.yaml -f app/test-workload/service.yaml -f app/test-workload/pod-disruption-budget.yaml
sed 's|PLACEHOLDER_ECR_REPOSITORY_URI:latest|localhost:5001/cloudsentinel-test-workload:local|' app/test-workload/deployment.yaml |
kubectl patch --local -f - --type=json -p='[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe","value":{"exec":{"command":["sh","-c","test ! -f /tmp/hold-readiness && python -c \"import urllib.request; urllib.request.urlopen(\u0027http://127.0.0.1:8000/ready\u0027)\""]},"periodSeconds":2,"failureThreshold":1,"timeoutSeconds":2}}]' -o yaml |
kubectl -n "$ns" apply -f -
kubectl -n "$ns" rollout status deployment/cloudsentinel-test-workload --timeout=60s
