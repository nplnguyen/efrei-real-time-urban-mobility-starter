#!/usr/bin/env bash
# Installe Prometheus + Grafana (kube-prometheus-stack) et le tableau de bord de supervision.
# Usage : GRAFANA_PASSWORD='...' bash scripts/install-monitoring.sh
set -euo pipefail
cd "$(dirname "$0")/.."

GRAFANA_PASSWORD="${GRAFANA_PASSWORD:?Définir GRAFANA_PASSWORD}"

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
helm repo update >/dev/null
kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -

helm upgrade --install kps prometheus-community/kube-prometheus-stack \
  --namespace monitoring \
  -f monitoring/kube-prometheus-values.yaml \
  --set grafana.adminPassword="${GRAFANA_PASSWORD}" \
  --wait --timeout 15m

kubectl apply -f monitoring/servicemonitor-api.yaml

kubectl -n monitoring create configmap urban-mobility-dashboard \
  --from-file=urban-mobility.json=monitoring/grafana/urban-mobility-dashboard.json \
  --dry-run=client -o yaml \
  | kubectl label --local -f - grafana_dashboard=1 -o yaml \
  | kubectl apply -f -

echo "Grafana    : http://<IP_VM>:30300 (admin / mot de passe choisi)"
echo "Prometheus : http://<IP_VM>:30090"
