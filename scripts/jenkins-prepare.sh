#!/usr/bin/env bash
# Prépare jenkins/.env et jenkins/kubeconfig (fichiers locaux, ignorés par Git).
# Usage : bash scripts/jenkins-prepare.sh <IP_VM>
set -euo pipefail
cd "$(dirname "$0")/.."

VM_IP="${1:?Usage : bash scripts/jenkins-prepare.sh <IP_VM>}"

# kubeconfig utilisable depuis le conteneur Jenkins (API K3s joignable sur l'IP de la VM)
sed "s#https://127.0.0.1:6443#https://${VM_IP}:6443#" /etc/rancher/k3s/k3s.yaml > jenkins/kubeconfig
chmod 644 jenkins/kubeconfig

if [[ ! -f jenkins/.env ]]; then
  cp jenkins/.env.example jenkins/.env
fi
DOCKER_GID="$(getent group docker | cut -d: -f3)"
sed -i "s#^VM_IP=.*#VM_IP=${VM_IP}#; s#^DOCKER_GID=.*#DOCKER_GID=${DOCKER_GID}#" jenkins/.env
chmod 600 jenkins/.env

echo "jenkins/kubeconfig et jenkins/.env prêts."
echo "Complète maintenant jenkins/.env : JENKINS_ADMIN_PASSWORD et DOCKERHUB_TOKEN."
