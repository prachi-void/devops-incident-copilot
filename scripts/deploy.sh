#!/usr/bin/env bash
# Run against an explicitly selected cluster. Requires Helm 3 and kubectl.
set -euo pipefail
if [[ $# -lt 2 ]]; then
  echo "Usage: bash scripts/deploy.sh CONTEXT NAMESPACE [Helm values flags...]" >&2
  exit 2
fi
context=$1
namespace=$2
shift 2
[[ -n "$context" && -n "$namespace" ]] || exit 2
helm upgrade --install relay deploy/relay "$@" \
  --kube-context "$context" --namespace "$namespace" --create-namespace \
  --atomic --wait --timeout 5m --history-max 5
kubectl --context "$context" --namespace "$namespace" rollout status statefulset/relay-desk --timeout=2m
echo "To open Relay: kubectl --context $context -n $namespace port-forward svc/relay-desk 8791:8791"
