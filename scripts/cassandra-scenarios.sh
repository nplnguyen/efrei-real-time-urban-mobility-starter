#!/usr/bin/env bash
# Scénarios de tests Cassandra (RF = 3, 3 nœuds) : ONE / QUORUM / ALL avec simulations de panne.
# Chaque commande et sa sortie sont consignées dans un rapport Markdown (docs/cassandra-tests/).
#
# Usage : bash scripts/cassandra-scenarios.sh [all|1|2|3|4|5]
#
# Simulation de panne : on réduit le StatefulSet (scale 3 -> 2 -> 1). Les pods les plus hauts
# (cassandra-2 puis cassandra-1) s'arrêtent proprement, leurs volumes sont conservés, et les nœuds
# restants les voient "DN" (Down/Normal). Le retour se fait en remontant à 3 réplicas.
set -uo pipefail
cd "$(dirname "$0")/.."

NS="mobility"
KS="mobility"
TABLE="${KS}.consistency_test"
LEVELS=(ONE QUORUM ALL)
SCENARIO="${1:-all}"
REPORT="docs/cassandra-tests/resultats-$(date +%Y%m%d-%H%M%S).md"
mkdir -p "$(dirname "${REPORT}")"

log() { printf '%b\n' "$*" | tee -a "${REPORT}"; }

# Exécute une commande, consigne la commande, la sortie et le code retour.
run() {
  local output rc
  log "\n\`\`\`bash\n\$ $*\n\`\`\`"
  output="$("$@" 2>&1)"
  rc=$?
  log "\`\`\`text\n${output}\n[code retour : ${rc}]\n\`\`\`"
  return 0
}

cql() {
  local pod="$1"; shift
  kubectl -n "${NS}" exec "${pod}" -- cqlsh --request-timeout=15 -e "$*"
}

up_count() {
  kubectl -n "${NS}" exec cassandra-0 -- nodetool status 2>/dev/null | grep -c '^UN' || true
}

down_count() {
  kubectl -n "${NS}" exec cassandra-0 -- nodetool status 2>/dev/null | grep -c '^DN' || true
}

scale_to() {
  local replicas="$1" expected_down="$2"
  log "\n> Mise à l'échelle du StatefulSet Cassandra à **${replicas}** réplica(s)"
  run kubectl -n "${NS}" scale statefulset cassandra --replicas="${replicas}"
  if [[ "${replicas}" -eq 3 ]]; then
    kubectl -n "${NS}" rollout status statefulset/cassandra --timeout=900s >/dev/null
    until [[ "$(up_count)" -eq 3 ]]; do sleep 10; done
  else
    until [[ "$(down_count)" -ge "${expected_down}" ]]; do sleep 5; done
  fi
  run kubectl -n "${NS}" exec cassandra-0 -- nodetool status "${KS}"
}

write_and_read() {
  local prefix="$1" level key
  for level in "${LEVELS[@]}"; do
    key="${prefix}-$(echo "${level}" | tr '[:upper:]' '[:lower:]')"
    log "\n**Écriture puis lecture en ${level}** (clé \`${key}\`)"
    run cql cassandra-0 "CONSISTENCY ${level}; INSERT INTO ${TABLE} (id, value, written_at) VALUES ('${key}', 'ecrit en ${level}', toTimestamp(now()));"
    run cql cassandra-0 "CONSISTENCY ${level}; SELECT * FROM ${TABLE} WHERE id = '${key}';"
  done
}

restore() {
  if [[ "$(kubectl -n "${NS}" get statefulset cassandra -o jsonpath='{.spec.replicas}')" != "3" ]]; then
    log "\n> Remise à 3 nœuds"
    scale_to 3 0
  fi
}

scenario_0() {
  log "\n## Topologie initiale\n"
  run kubectl -n "${NS}" get pods -l app=cassandra -o wide
  run kubectl -n "${NS}" get pvc -l app=cassandra
  run kubectl -n "${NS}" exec cassandra-0 -- nodetool status "${KS}"
  run cql cassandra-0 "DESCRIBE KEYSPACE ${KS};"
  run kubectl -n "${NS}" exec cassandra-0 -- nodetool getendpoints "${KS}" consistency_test s1-one
}

scenario_1() {
  log "\n## Scénario 1 — cluster sain (3 nœuds UN)\n"
  log "Attendu : ONE, QUORUM et ALL réussissent (3 réplicas sur 3 disponibles)."
  write_and_read "s1"
}

scenario_2() {
  log "\n## Scénario 2 — un nœud indisponible\n"
  log "Attendu : ONE (1/3) et QUORUM (2/3) réussissent ; ALL (3/3) échoue (Unavailable)."
  scale_to 2 1
  write_and_read "s2"
}

scenario_3() {
  log "\n## Scénario 3 — retour du nœud et convergence\n"
  log "Attendu : le nœud redevient UN ; les écritures manquées sont rejouées (hinted handoff) puis une réparation garantit la convergence ; la lecture en ALL des clés s2 réussit."
  scale_to 3 0
  run kubectl -n "${NS}" exec cassandra-0 -- nodetool repair -full "${KS}" consistency_test
  run cql cassandra-2 "CONSISTENCY ALL; SELECT * FROM ${TABLE} WHERE id IN ('s2-one', 's2-quorum');"
}

scenario_4() {
  log "\n## Scénario 4 — deux nœuds indisponibles\n"
  log "Attendu : seul ONE réussit (1 réplica joignable) ; QUORUM (2 requis) et ALL (3 requis) échouent."
  scale_to 1 2
  write_and_read "s4"
  scale_to 3 0
}

scenario_5() {
  log "\n## Scénario 5 — cohérence des lectures selon le niveau utilisé\n"
  log "Règle : une lecture voit toujours la dernière écriture si R + W > RF (ex. QUORUM + QUORUM = 2 + 2 > 3)."
  log "Avec W = ONE et R = ONE (1 + 1 <= 3), une lecture peut renvoyer une valeur périmée."
  log "Pour l'observer, on désactive le hinted handoff afin que le nœud arrêté ne soit pas rattrapé automatiquement."
  run cql cassandra-0 "CONSISTENCY ALL; INSERT INTO ${TABLE} (id, value, written_at) VALUES ('s5', 'v1', toTimestamp(now()));"
  run kubectl -n "${NS}" exec cassandra-0 -- nodetool disablehandoff
  run kubectl -n "${NS}" exec cassandra-1 -- nodetool disablehandoff
  scale_to 2 1
  run cql cassandra-0 "CONSISTENCY ONE; UPDATE ${TABLE} SET value = 'v2', written_at = toTimestamp(now()) WHERE id = 's5';"
  scale_to 3 0
  log "\nLecture en ONE coordonnée par cassandra-2 (qui a manqué l'écriture v2) : peut renvoyer **v1** (valeur périmée)."
  run cql cassandra-2 "CONSISTENCY ONE; SELECT * FROM ${TABLE} WHERE id = 's5';"
  log "\nLecture en QUORUM : interroge 2 réplicas, retient la valeur la plus récente (v2) et répare le réplica en retard (read repair)."
  run cql cassandra-2 "CONSISTENCY QUORUM; SELECT * FROM ${TABLE} WHERE id = 's5';"
  run cql cassandra-2 "CONSISTENCY ONE; SELECT * FROM ${TABLE} WHERE id = 's5';"
  run kubectl -n "${NS}" exec cassandra-0 -- nodetool enablehandoff
  run kubectl -n "${NS}" exec cassandra-1 -- nodetool enablehandoff
}

trap restore EXIT

log "# Tests de réplication et de cohérence Cassandra"
log "\nDate : $(date '+%d/%m/%Y %H:%M:%S') — keyspace \`${KS}\`, RF = 3, StatefulSet \`cassandra\` (3 nœuds)."

case "${SCENARIO}" in
  all) scenario_0; scenario_1; scenario_2; scenario_3; scenario_4; scenario_5 ;;
  0|1|2|3|4|5) scenario_0; "scenario_${SCENARIO}" ;;
  *) echo "Usage : $0 [all|1|2|3|4|5]" >&2; exit 1 ;;
esac

log "\n---\nRapport : ${REPORT}"
