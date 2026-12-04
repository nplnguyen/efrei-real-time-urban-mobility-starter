#!/usr/bin/env bash
# Retour arrière rapide à la révision précédente des Deployments (historique Kubernetes).
# Pour revenir à une version précise : bash scripts/deploy.sh <ancien_tag>
set -euo pipefail

NAMESPACE="mobility"
for deployment in mobility-api mobility-dashboard; do
  echo "==> Historique de ${deployment}"
  kubectl -n "${NAMESPACE}" rollout history "deployment/${deployment}"
  kubectl -n "${NAMESPACE}" rollout undo "deployment/${deployment}"
  kubectl -n "${NAMESPACE}" rollout status "deployment/${deployment}" --timeout=300s
done
kubectl -n "${NAMESPACE}" get deployments -o wide
