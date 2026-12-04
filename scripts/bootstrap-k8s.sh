#!/usr/bin/env bash
# Crée le namespace et le Secret applicatif (mot de passe PostgreSQL aléatoire). À lancer UNE fois.
set -euo pipefail

NAMESPACE="mobility"
kubectl apply -f "$(dirname "$0")/../k8s/namespace.yaml"

if kubectl -n "${NAMESPACE}" get secret mobility-secrets >/dev/null 2>&1; then
  echo "Secret mobility-secrets déjà présent : rien à faire."
  exit 0
fi

PASSWORD="$(openssl rand -hex 16)"
kubectl -n "${NAMESPACE}" create secret generic mobility-secrets \
  --from-literal=POSTGRES_PASSWORD="${PASSWORD}" \
  --from-literal=POSTGRES_DSN="postgresql://mobility:${PASSWORD}@postgres:5432/mobility"
echo "Secret mobility-secrets créé (valeur non affichée)."
