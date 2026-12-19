#!/usr/bin/env bash
# Test a newly built relay:local image on a disposable runner.
set -euo pipefail
cluster="relay-ci-${GITHUB_RUN_ID:-$$}"
context="kind-$cluster"
tmp=$(mktemp -d)
export KUBECONFIG="$tmp/config"
forward=""
created=""
k() { kubectl --context "$context" -n relay "$@"; }
cleanup() {
  if [[ -n "$forward" ]]; then kill "$forward" 2>/dev/null || true; fi
  if [[ -n "$created" ]]; then kind delete cluster --name "$cluster"; fi
  rm -f "$tmp/config" "$tmp/port.log"
  rmdir "$tmp" || true
}
trap cleanup EXIT
trap 'k get pods,pvc || true; k get events --sort-by=.lastTimestamp | tail -25 || true; k logs relay-desk-0 --tail=40 || true' ERR
kind create cluster --name "$cluster" --wait 120s
created=yes
kind load docker-image relay:local --name "$cluster"
bash scripts/deploy.sh "$context" relay --set image.pullPolicy=Never
connect() {
  k port-forward --address 127.0.0.1 service/relay-desk 18791:8791 >"$tmp/port.log" 2>&1 &
  forward=$!
  for i in {1..30}; do
    if curl -fs --max-time 3 http://127.0.0.1:18791/health/ready >/dev/null; then return 0; fi
    sleep 1
  done
  cat "$tmp/port.log"
  return 1
}
connect
export RELAY_SMOKE_PASSWORD="$(openssl rand -hex 24)"
incident=$(k exec relay-desk-0 -- cat /data/relay.db.setup | python3 scripts/smoke_test.py --base http://127.0.0.1:18791 --setup)
kill "$forward"
wait "$forward" || true
forward=""
k delete pod relay-desk-0 --wait=true
k wait --for=create pod/relay-desk-0 --timeout=90s
k rollout status statefulset/relay-desk --timeout=180s
k wait --for=condition=Ready pod/relay-desk-0 --timeout=180s
connect
python3 scripts/smoke_test.py --base http://127.0.0.1:18791 --previous "$incident"
