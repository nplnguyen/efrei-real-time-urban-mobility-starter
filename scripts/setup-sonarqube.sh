#!/usr/bin/env bash
# Configure SonarQube : mot de passe admin, Quality Gate (couverture >= 80 %), webhook Jenkins
# et token d'analyse (écrit dans jenkins/.env).
# Usage : bash scripts/setup-sonarqube.sh '<NouveauMotDePasseAdmin>'
#   (SonarQube exige >= 12 caractères avec majuscule, minuscule, chiffre et caractère spécial)
set -euo pipefail
cd "$(dirname "$0")/.."

SONAR_URL="${SONAR_URL:-http://localhost:9000}"
NEW_PASSWORD="${1:?Usage : bash scripts/setup-sonarqube.sh '<NouveauMotDePasseAdmin>'}"
GATE="UrbanMobility"

echo "==> Attente de SonarQube (${SONAR_URL})"
until curl -fsS "${SONAR_URL}/api/system/status" 2>/dev/null | grep -q '"status":"UP"'; do
  sleep 5
done

if curl -fsS -u admin:admin "${SONAR_URL}/api/authentication/validate" | grep -q '"valid":true'; then
  echo "==> Changement du mot de passe admin par défaut"
  curl -fsS -u admin:admin -X POST "${SONAR_URL}/api/users/change_password" \
    --data-urlencode "login=admin" --data-urlencode "previousPassword=admin" \
    --data-urlencode "password=${NEW_PASSWORD}"
fi
AUTH="admin:${NEW_PASSWORD}"

echo "==> Quality Gate ${GATE}"
curl -sS -u "${AUTH}" -X POST "${SONAR_URL}/api/qualitygates/create" --data-urlencode "name=${GATE}" >/dev/null || true
add_condition() {
  curl -sS -u "${AUTH}" -X POST "${SONAR_URL}/api/qualitygates/create_condition" \
    --data-urlencode "gateName=${GATE}" --data-urlencode "metric=$1" \
    --data-urlencode "op=$2" --data-urlencode "error=$3" >/dev/null || true
}
add_condition coverage LT 80                 # couverture globale >= 80 %
add_condition duplicated_lines_density GT 3  # duplication <= 3 %
add_condition reliability_rating GT 1        # aucun bug (note A)
add_condition security_rating GT 1           # aucune vulnérabilité (note A)
add_condition new_coverage LT 80             # nouveau code couvert à 80 %
curl -fsS -u "${AUTH}" -X POST "${SONAR_URL}/api/qualitygates/set_as_default" \
  --data-urlencode "name=${GATE}" >/dev/null

echo "==> Webhook vers Jenkins (débloque l'étape Quality Gate)"
if ! curl -fsS -u "${AUTH}" "${SONAR_URL}/api/webhooks/list" | grep -q 'sonarqube-webhook'; then
  curl -fsS -u "${AUTH}" -X POST "${SONAR_URL}/api/webhooks/create" \
    --data-urlencode "name=jenkins" \
    --data-urlencode "url=http://jenkins:8080/sonarqube-webhook/" >/dev/null
fi

echo "==> Token d'analyse pour Jenkins"
TOKEN="$(curl -fsS -u "${AUTH}" -X POST "${SONAR_URL}/api/user_tokens/generate" \
  --data-urlencode "name=jenkins-$(date +%s)" | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')"
sed -i "s#^SONAR_TOKEN=.*#SONAR_TOKEN=${TOKEN}#" jenkins/.env

echo "SonarQube configuré. Token enregistré dans jenkins/.env."
echo "Relance Jenkins pour qu'il le prenne en compte : cd jenkins && docker compose up -d jenkins --force-recreate"
