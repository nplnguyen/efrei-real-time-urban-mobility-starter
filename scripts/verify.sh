#!/usr/bin/env bash
# Vérifie l'état des workloads et l'accessibilité de l'application après déploiement.
set -euo pipefail

NAMESPACE="mobility"
VM_IP="${VM_IP:?Variable VM_IP manquante}"

echo "==> Pods, services, volumes et endpoints"
kubectl -n "${NAMESPACE}" get pods -o wide
kubectl -n "${NAMESPACE}" get svc,endpoints,pvc
kubectl -n "${NAMESPACE}" get cronjob,jobs

echo "==> Cassandra : 3 nœuds prêts"
kubectl -n "${NAMESPACE}" wait --for=condition=ready pod -l app=cassandra --timeout=600s
kubectl -n "${NAMESPACE}" exec cassandra-0 -- nodetool status

echo "==> Santé de l'API"
curl -fsS --retry 10 --retry-delay 6 --retry-all-errors "http://${VM_IP}:30081/api/health"
echo
curl -fsS "http://${VM_IP}:30081/api/kpis"
echo

echo "==> Dashboard"
curl -fsS --retry 10 --retry-delay 6 --retry-all-errors -o /dev/null -w "HTTP %{http_code}\n" \
  "http://${VM_IP}:30080/_stcore/health"

echo "Vérification OK"
