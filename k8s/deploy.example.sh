#!/usr/bin/env bash
# ==============================================================================
# deploy.example.sh — Generic Kubernetes build & deploy template for OnDeck
# Copy k8s/*.example.yaml to k8s/*.yaml (remove ".example"), customize your
# registry/hosts/env vars, and run this script.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
TAG="${ONDECK_TAG:-$(git -C "${ROOT_DIR}" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)}"
IMAGE="${ONDECK_IMAGE:-ghcr.io/your-org/ondeck:${TAG}}"

for req in 10-pvc.yaml 20-deployment.yaml 40-ingress.yaml; do
  if [[ ! -f "${SCRIPT_DIR}/${req}" ]]; then
    echo "Missing ${SCRIPT_DIR}/${req}. Copy from ${req%.yaml}.example.yaml and customize first." >&2
    exit 1
  fi
done

echo "[1/4] Building ${IMAGE}..."
docker build -t "${IMAGE}" "${ROOT_DIR}"

echo "[2/4] Pushing ${IMAGE}..."
docker push "${IMAGE}"

echo "[3/4] Ensuring namespace, PVC, and secrets..."
kubectl apply -f "${SCRIPT_DIR}/00-namespace.yaml"
kubectl apply -f "${SCRIPT_DIR}/10-pvc.yaml"

if ! kubectl -n ondeck get secret ondeck-secrets >/dev/null 2>&1; then
  TMP_ENV="$(mktemp)"
  chmod 600 "${TMP_ENV}"
  trap 'rm -f "${TMP_ENV}"' EXIT
  python3 -c 'import secrets; print(f"api-token={secrets.token_hex(32)}\nsession-secret={secrets.token_hex(32)}")' > "${TMP_ENV}"
  kubectl -n ondeck create secret generic ondeck-secrets --from-env-file="${TMP_ENV}"
  rm -f "${TMP_ENV}"
  echo "  -> Created secret 'ondeck-secrets'. Inspect your API token with:"
  echo "     kubectl -n ondeck get secret ondeck-secrets -o jsonpath='{.data.api-token}' | base64 -d; echo"
fi

echo "[4/4] Applying Deployment, Service, and Ingress..."
kubectl apply -f "${SCRIPT_DIR}/20-deployment.yaml"
kubectl set image -n ondeck deployment/ondeck ondeck="${IMAGE}"
kubectl apply -f "${SCRIPT_DIR}/30-service.yaml"
kubectl apply -f "${SCRIPT_DIR}/40-ingress.yaml"
kubectl -n ondeck rollout status deploy/ondeck --timeout=180s
echo "[OK] OnDeck deployed to namespace 'ondeck' (${IMAGE})."
