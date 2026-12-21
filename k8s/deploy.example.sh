#!/usr/bin/env bash
# ==============================================================================
# deploy.example.sh — Generic Kubernetes build & deploy template for OnDeck
# Copy to deploy.sh, customize your image registry and manifests, then run it.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
IMAGE="${ONDECK_IMAGE:-ghcr.io/your-org/ondeck:latest}"

echo "[1/4] Building ${IMAGE}..."
docker build -t "${IMAGE}" "${ROOT_DIR}"

echo "[2/4] Pushing ${IMAGE}..."
docker push "${IMAGE}"

echo "[3/4] Ensuring namespace, PVC, and secrets..."
kubectl apply -f "${SCRIPT_DIR}/00-namespace.yaml"
kubectl apply -f "${SCRIPT_DIR}/10-pvc.yaml"

if ! kubectl -n ondeck get secret ondeck-secrets >/dev/null 2>&1; then
  GEN_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  GEN_SESSION="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  kubectl -n ondeck create secret generic ondeck-secrets \
    --from-literal=api-token="${GEN_TOKEN}" \
    --from-literal=session-secret="${GEN_SESSION}"
fi

echo "[4/4] Applying Deployment, Service, and Ingress..."
kubectl apply -f "${SCRIPT_DIR}/20-deployment.example.yaml"
kubectl apply -f "${SCRIPT_DIR}/30-service.yaml"
kubectl apply -f "${SCRIPT_DIR}/40-ingress.example.yaml"
kubectl -n ondeck rollout status deploy/ondeck --timeout=180s
echo "[OK] OnDeck deployed to namespace 'ondeck'."
