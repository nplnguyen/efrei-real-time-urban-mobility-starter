#!/usr/bin/env bash
# Déploie (ou redéploie) une version taguée des images Docker Hub sur K3s.
# Usage : bash scripts/deploy.sh <IMAGE_TAG>      ex. bash scripts/deploy.sh 12-a1b2c3d
# Le même script sert au retour arrière : il suffit de passer un tag précédent.
set -euo pipefail
cd "$(dirname "$0")/.."

TAG="${1:?Usage : bash scripts/deploy.sh <IMAGE_TAG>}"
REGISTRY_USER="${DOCKERHUB_USER:-nplnguyen}"
NAMESPACE="mobility"

if ! kubectl -n "${NAMESPACE}" get secret mobility-secrets >/dev/null 2>&1; then
  echo "Secret mobility-secrets absent : lancer d'abord bash scripts/bootstrap-k8s.sh" >&2
  exit 1
fi

echo "==> Application des manifests avec les images ${REGISTRY_USER}/*:${TAG}"
kubectl kustomize k8s \
  | sed -E "s#(image: )nplnguyen/(mobility-(api|etl|dashboard)):latest#\1${REGISTRY_USER}/\2:${TAG}#" \
  | kubectl apply -f -

for deployment in mobility-api mobility-dashboard; do
  kubectl -n "${NAMESPACE}" annotate deployment "${deployment}" \
    kubernetes.io/change-cause="image ${TAG}" --overwrite
done

echo "==> Attente des déploiements"
kubectl -n "${NAMESPACE}" rollout status statefulset/postgres --timeout=900s
kubectl -n "${NAMESPACE}" rollout status deployment/mobility-api --timeout=900s
kubectl -n "${NAMESPACE}" rollout status deployment/mobility-dashboard --timeout=900s

echo "==> Ingestion immédiate (sans attendre le prochain passage du CronJob)"
JOB="etl-deploy-$(echo "${TAG}" | tr '[:upper:]_.' '[:lower:]--')-$(date +%s)"
kubectl -n "${NAMESPACE}" create job "${JOB}" --from=cronjob/mobility-etl
kubectl -n "${NAMESPACE}" wait --for=condition=complete "job/${JOB}" --timeout=240s \
  || echo "ATTENTION : l'ingestion initiale n'est pas terminée (voir kubectl -n ${NAMESPACE} logs job/${JOB})"
