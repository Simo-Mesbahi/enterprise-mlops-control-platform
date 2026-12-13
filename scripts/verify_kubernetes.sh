#!/usr/bin/env bash
set -euo pipefail

stage="$1"
image="$2"
namespace="mlops-smoke"
chart="infra/helm/mlops-serving"
kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f -
kubectl -n "$namespace" create configmap mlops-snapshot \
  --from-file="$stage/snapshot/catalog.sqlite3" --from-file="$stage/snapshot/artifacts" \
  --dry-run=client -o yaml | kubectl apply -f -
kubectl -n "$namespace" create secret generic mlops-serving-principals \
  --from-file="principals.json=$stage/principals.json" --dry-run=client -o yaml | kubectl apply -f -
python - "$stage" "$image" <<'PY'
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
(root / "values.json").write_text(json.dumps({
    "image": sys.argv[2],
    "artifactFiles": [path.name for path in sorted((root / "snapshot" / "artifacts").glob("*.json"))],
}))
PY

helm -n "$namespace" upgrade --install mlops "$chart" -f "$stage/values.json" --wait --timeout 100s
kubectl -n "$namespace" rollout status deployment/mlops --timeout=90s
kubectl -n "$namespace" port-forward service/mlops 18081:8000 > "$stage/k8s-port-forward.log" 2>&1 &
forward_pid=$!
trap 'kill "$forward_pid" 2>/dev/null || true' EXIT
for attempt in $(seq 1 25); do
  if curl -fsS --noproxy '*' http://127.0.0.1:18081/readyz >/dev/null 2>&1; then break; fi
  sleep 1
done
python scripts/container_smoke.py --evidence "$stage/evidence/release.json" \
  --token-file "$stage/viewer.token" --url http://127.0.0.1:18081 | tee "$stage/evidence/kubernetes-smoke.json"
helm -n "$namespace" upgrade mlops "$chart" -f "$stage/values.json" --set releaseMarker=rolling-check --wait --timeout 100s
kubectl -n "$namespace" rollout status deployment/mlops --timeout=90s
helm -n "$namespace" rollback mlops 1 --wait --timeout 100s
kubectl -n "$namespace" rollout status deployment/mlops --timeout=90s
kubectl -n "$namespace" get deployment,pods,services,networkpolicies -o wide > "$stage/evidence/kubernetes-resources.txt"
