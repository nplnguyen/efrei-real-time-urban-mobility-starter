#!/usr/bin/env bash
# Préparation de la VM Ubuntu (à lancer UNE fois) : Docker, K3s, Helm, swap et réglages noyau.
# Usage : sudo bash scripts/vm-setup.sh [IP_HOST_ONLY]
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "Lancer avec sudo : sudo bash scripts/vm-setup.sh" >&2
  exit 1
fi

TARGET_USER="${SUDO_USER:-$USER}"
VM_IP="${1:-$(ip -4 -o addr show | awk '/192\.168\.56\./ {split($4, a, "/"); print a[1]; exit}')}"
if [[ -z "${VM_IP}" ]]; then
  echo "IP host-only (192.168.56.x) introuvable : passer l'IP en argument." >&2
  exit 1
fi
echo "==> IP de la VM : ${VM_IP} (utilisateur : ${TARGET_USER})"

echo "==> Paquets de base"
apt-get update -y
apt-get install -y ca-certificates curl git jq unzip python3

echo "==> Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
usermod -aG docker "${TARGET_USER}"
systemctl enable --now docker

echo "==> Réglages noyau requis par SonarQube (Elasticsearch)"
cat > /etc/sysctl.d/99-cicd.conf <<SYSCTL
vm.max_map_count=524288
fs.file-max=131072
SYSCTL
sysctl --system >/dev/null

echo "==> Swap de 4 Go (amortit les pics mémoire)"
if ! swapon --show | grep -q '/swapfile'; then
  fallocate -l 4G /swapfile
  chmod 600 /swapfile
  mkswap /swapfile
  swapon /swapfile
  grep -q '/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

echo "==> K3s (Kubernetes léger)"
if ! command -v k3s >/dev/null; then
  curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="server --write-kubeconfig-mode 644 --tls-san ${VM_IP} --node-ip ${VM_IP}" sh -
fi
until kubectl get nodes 2>/dev/null | grep -q ' Ready'; do
  echo "   attente du nœud K3s..."; sleep 5
done

echo "==> kubeconfig pour ${TARGET_USER}"
USER_HOME="$(getent passwd "${TARGET_USER}" | cut -d: -f6)"
mkdir -p "${USER_HOME}/.kube"
cp /etc/rancher/k3s/k3s.yaml "${USER_HOME}/.kube/config"
chown -R "${TARGET_USER}:${TARGET_USER}" "${USER_HOME}/.kube"
grep -q KUBECONFIG "${USER_HOME}/.bashrc" || echo 'export KUBECONFIG=$HOME/.kube/config' >> "${USER_HOME}/.bashrc"

echo "==> Helm"
if ! command -v helm >/dev/null; then
  curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
fi

echo
echo "Terminé. Déconnecte-toi puis reconnecte-toi (groupe docker), puis :"
echo "  bash scripts/jenkins-prepare.sh ${VM_IP}"
