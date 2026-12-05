# Real-Time Urban Mobility Intelligence — CI/CD

**EFREI · M2 DE2 · Intégration continue et déploiement continu · Projet individuel · Leon Nguyen**

Plateforme de supervision de la flotte de vélos électriques **Dott à Paris** : collecte (GBFS + Open-Meteo), ETL, stockage PostgreSQL et Cassandra, API FastAPI, tableau de bord Streamlit. Elle est livrée par une chaîne **Jenkins → SonarQube → Docker Hub → Kubernetes (K3s)** et supervisée avec **Prometheus et Grafana**.

> **Infrastructure cible :** le formateur a validé à l'oral un déploiement sur une **VM locale** à la place d'un VPS. Le cluster Kubernetes (K3s) tourne dans une VM Ubuntu Server (VirtualBox) et la démonstration se fait sur l'IP de cette VM.

---

## 1. Architecture

```mermaid
flowchart LR
    subgraph Sources
        DOTT[Dott GBFS<br/>free_bike_status]
        METEO[Open-Meteo]
    end
    subgraph K3s["Cluster K3s (VM Ubuntu) — namespace mobility"]
        ETL[CronJob ETL<br/>toutes les 5 min]
        PG[(PostgreSQL<br/>état courant)]
        CASS[(Cassandra x3<br/>StatefulSet RF=3)]
        API[API FastAPI<br/>Deployment]
        DASH[Dashboard Streamlit<br/>Deployment]
    end
    subgraph Monitoring["namespace monitoring"]
        PROM[Prometheus]
        GRAF[Grafana]
    end
    subgraph CI["Docker (VM)"]
        JENK[Jenkins]
        SONAR[SonarQube]
    end
    GH[GitHub fork<br/>branche dev] -->|poll SCM| JENK
    JENK --> SONAR
    JENK -->|push images| HUB[Docker Hub]
    JENK -->|kubectl| K3s
    HUB -->|pull| K3s
    DOTT --> ETL
    METEO --> ETL
    ETL --> PG
    ETL --> CASS
    PG --> API
    CASS --> API
    API --> DASH
    API -->|/metrics| PROM
    PROM --> GRAF
```

| Composant | Technologie | Rôle |
|---|---|---|
| Collecte / ETL | Python, Pandas, `requests` | extraction Dott et météo, nettoyage, normalisation, chargement |
| État courant | PostgreSQL 16 (StatefulSet, 1 pod) | dernier snapshot de la flotte, météo, journal des ingestions |
| Historique | Cassandra 4.1 (StatefulSet, 3 pods) | snapshots horodatés par véhicule et KPI agrégés par snapshot |
| API | FastAPI + Uvicorn | KPI, listes filtrables, statistiques, historique, santé, `/metrics` |
| Dashboard métier | Streamlit, Plotly, PyDeck | KPI, graphiques, carte interactive, filtres, actualisation |
| CI | Jenkins (JCasC), SonarQube Community | tests, couverture, Quality Gate, build, publication, déploiement |
| Registre | Docker Hub (`nplnguyen/*`) | images versionnées `<build>-<commit>` et `latest` |
| Orchestration | K3s (Kubernetes léger) | Deployments, StatefulSets, CronJob, Services, PVC, probes |
| Supervision | kube-prometheus-stack | Prometheus (métriques API + cluster) et Grafana |

**Dashboard métier ≠ supervision technique.** Le dashboard Streamlit répond à des questions *métier* (combien de vélos critiques, où sont-ils). Grafana répond à des questions *d'exploitation* (l'API répond-elle, un pod ou un nœud Cassandra est-il tombé, la mémoire sature-t-elle, l'ETL est-il en retard).

## 2. Organisation du dépôt

```text
core/             Règles métier partagées (seuils batterie, disponibilité, KPI, histogrammes)
data_pipeline/    ETL : extract.py, transform.py, load_postgres.py, load_cassandra.py, pipeline.py
backend/app/      API FastAPI : main.py, repositories.py, services.py, metrics.py
frontend/         Dashboard Streamlit : app.py (UI), api_client.py, view_helpers.py
starter/          Clients API fournis par le starter kit (réutilisés par l'ETL)
database/         schema.sql (PostgreSQL) et schema.cql (Cassandra)
tests/            Tests pytest (unitaires + API avec doublures PostgreSQL/Cassandra)
k8s/              Manifests Kubernetes (kustomization.yaml)
jenkins/          Image Jenkins, plugins, Configuration as Code, docker-compose (Jenkins + SonarQube)
monitoring/       Valeurs Helm Prometheus/Grafana, ServiceMonitor, dashboard Grafana
scripts/          Installation VM, déploiement, vérification, rollback, scénarios Cassandra
docs/             Architecture et rapports des tests Cassandra
Jenkinsfile       Pipeline CI/CD
```

Chaque composant a son Dockerfile (`backend/`, `data_pipeline/`, `frontend/`), construit depuis la racine du dépôt.

## 3. Données et transformations

**Sources.** Dott GBFS v2.3 : `free_bike_status` est le flux principal, avec un seul type de véhicule observé (`dott_bicycle`). Open-Meteo fournit la température, l'humidité, les précipitations et le vent à Paris. Les clients du starter kit sont réutilisés, avec 3 tentatives et un backoff exponentiel (`data_pipeline/extract.py`).

**Règles de nettoyage** (`data_pipeline/transform.py`, toutes testées) :

| Champ | Règle |
|---|---|
| `bike_id` | ligne rejetée si absent ou vide ; doublons → on garde la remontée la plus récente |
| `lat`, `lon` | numériques et dans l'emprise Île-de-France (48.1–49.3 / 1.4–3.6), sinon rejet |
| `current_fuel_percent` | 0–1 → ×100 ; 0–100 conservé ; négatif / > 100 / non numérique → nul |
| `current_range_meters` | ÷ 1000 → `range_km` ; négatif ou invalide → nul |
| `is_disabled`, `is_reserved` | conversion booléenne (bool, 0/1, "true") ; absent → `false` |
| `last_reported` | epoch → horodatage UTC ; absent ou > 1 h dans le futur → nul |
| météo | humidité hors 0–100, pluie ou vent négatifs → nul |

Un rapport qualité est journalisé à chaque exécution : lignes brutes, ID manquants, doublons, coordonnées invalides, batteries ou autonomies nulles.

**Règle de disponibilité** (`core/rules.py`) : un véhicule est *disponible* s'il n'est **ni désactivé ni réservé**. C'est une estimation à partir des indicateurs du flux, **pas une garantie de disponibilité commerciale** (zones interdites, maintenance non remontée…).

**Niveaux de batterie :** critique < 20 % (rouge), faible 20–40 % (orange), correct ≥ 40 % (vert).

## 4. Stockage

### PostgreSQL : état courant

`database/postgres/schema.sql` est appliqué automatiquement par l'ETL (idempotent).
- `vehicles_current` : le dernier snapshot de la flotte, remplacé **dans une seule transaction** (DELETE + INSERT) à chaque exécution. L'API lit donc toujours un état cohérent.
- `weather_observations` : les observations météo successives.
- `ingestion_runs` : le journal des exécutions (statut `success` / `partial` / `failed`, volumes, état de l'écriture Cassandra). Il sert à afficher la date de dernière ingestion.

### Cassandra : historique des snapshots

`database/cassandra/schema.cql`, keyspace `mobility` en `NetworkTopologyStrategy {'dc1': 3}`.

| Table | Clé de partition | Clustering | Requête servie |
|---|---|---|---|
| `vehicle_snapshots` | `vehicle_id` | `snapshot_ts DESC` | historique d'un véhicule (TTL 14 jours) |
| `fleet_kpis_by_day` | `snapshot_date` | `snapshot_ts DESC` | courbes « batterie moyenne » et « véhicules critiques » sur N heures |
| `consistency_test` | `id` | — | tests ONE / QUORUM / ALL |

La partition par jour de `fleet_kpis_by_day` contient environ 288 lignes par jour (une toutes les 5 min). Elle reste petite et se lit en une requête par jour couvert.

**Alimentation.** Il n'y a pas de réplication native entre PostgreSQL et Cassandra : l'ETL écrit explicitement dans les deux. PostgreSQL est écrit d'abord, car c'est l'état courant attendu par l'API. Cassandra est écrit ensuite, en `LOCAL_QUORUM`. Si Cassandra est indisponible, le snapshot courant est quand même publié et l'exécution est marquée `partial`.

## 5. API (FastAPI)

Documentation interactive : `http://<IP_VM>:30081/docs`. Tous les endpoints de flotte et de statistiques acceptent les filtres `min_battery`, `max_battery`, `min_range_km`, `max_range_km`, `available`, `vehicle_type` et `battery_level` (`critical` / `low` / `ok`).

| Endpoint | Description |
|---|---|
| `GET /api/health` | santé + état PostgreSQL/Cassandra (`ok`, `degraded`, ou `down` avec 503) — readiness probe |
| `GET /api/health/live` | liveness probe |
| `GET /api/kpis` | 8 KPI + date de dernière ingestion |
| `GET /api/vehicles` | véhicules filtrés, pagination `limit` / `offset` |
| `GET /api/vehicles/{id}` | fiche d'un véhicule (404 si inconnu) |
| `GET /api/vehicle-types` | types présents |
| `GET /api/stats/battery` · `/range` · `/status` · `/battery-levels` | données des graphiques |
| `GET /api/history?hours=24` | KPI historisés depuis Cassandra (503 si Cassandra indisponible) |
| `GET /api/weather` · `GET /api/ingestion` | dernière météo, dernière ingestion |
| `GET /metrics` | métriques Prometheus |

Codes d'erreur : 400 (filtres incohérents, ex. min > max), 404 (ressource absente), 422 (paramètre invalide), 503 (base indisponible).

## 6. Tableau de bord métier (Streamlit)

`http://<IP_VM>:30080`. Toutes les données passent par l'API : aucune valeur n'est codée en dur.
- **8 KPI** : total, disponibles, batterie moyenne, critiques < 20 %, désactivés, réservés, autonomie moyenne et batterie faible.
- **Graphiques** : répartition de la batterie (colorée par niveau), distribution des autonomies, répartition des statuts, véhicules par niveau, évolution de la batterie moyenne et des véhicules critiques (historique Cassandra).
- **Carte** : tous les véhicules filtrés, colorés selon la batterie, avec infobulle au survol et **fiche détaillée au clic**.
- **Filtres** : interrupteur « uniquement batterie < 20 % », plages de batterie et d'autonomie, disponibilité, type, période de l'historique.
- **Actualisation** automatique toutes les 60 s, ou manuelle par bouton. La date de dernière ingestion est affichée en haut.

## 7. Tests, couverture et Quality Gate

- **Plus de 150 tests pytest** : règles métier, transformations ETL (cas valides, invalides, doublons, valeurs manquantes), chargements PostgreSQL et Cassandra (doublures sans serveur), orchestration ETL (échecs Dott, météo, Cassandra et PostgreSQL), repositories, endpoints API (`TestClient` : filtres, 400/404/422/503, métriques, OpenAPI), client HTTP et helpers du dashboard.
- **Couverture ≥ 80 %**, vérifiée deux fois : par `pytest --cov-fail-under=80` dans Jenkins, puis par la condition `coverage < 80` du Quality Gate SonarQube.
- **Périmètre exclu de la couverture** (`sonar-project.properties` et `.coveragerc`) : `frontend/app.py` (rendu Streamlit pur ; la logique testable est extraite dans `view_helpers.py` et `api_client.py`), `starter/main.py` et `data_pipeline/__main__.py` (points d'entrée CLI). Les fonctions de connexion à de vrais serveurs sont marquées `# pragma: no cover`.
- **Quality Gate `UrbanMobility`** (créé par `scripts/setup-sonarqube.sh`, défini par défaut) : couverture ≥ 80 %, duplication ≤ 3 %, note de fiabilité A (aucun bug), note de sécurité A (aucune vulnérabilité), nouveau code couvert à 80 %. Si le gate échoue, `sonar.qualitygate.wait=true` fait échouer l'analyse et le pipeline s'arrête avant tout build ou déploiement.

En local :

```bash
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest --cov --cov-report=term
```

## 8. Pipeline Jenkins

| Étape | Ce qui est fait |
|---|---|
| Checkout | fork GitHub, branche `dev` ; tag d'image `<BUILD_NUMBER>-<commit court>` |
| Préparation | venv Python 3.11 (uv) + `requirements-dev.txt` |
| Tests | pytest + couverture (`reports/coverage.xml`, `reports/junit.xml`), seuil 80 % |
| Analyse SonarQube | `sonar-scanner` avec la version = tag d'image |
| Quality Gate | le scanner attend le verdict (`sonar.qualitygate.wait`), puis le détail des conditions est affiché ; arrêt si échec |
| Build Docker | 3 images : `mobility-api`, `mobility-etl`, `mobility-dashboard` |
| Publication | push sur Docker Hub, tags `<build>-<commit>` et `latest` |
| Déploiement | `scripts/deploy.sh <tag>` : manifests appliqués avec le tag exact, rollout, ingestion immédiate |
| Vérification | pods, services, endpoints, PVC, 3 nœuds Cassandra, `GET /api/health`, dashboard |

**Déclenchement :** scrutation du dépôt toutes les 2 minutes (`pollSCM`). Jenkins tourne dans une VM sans URL publique, donc un webhook GitHub ne peut pas l'atteindre.

**Credentials** (créés automatiquement par Jenkins Configuration as Code depuis `jenkins/.env`, qui n'est jamais versionné) :

| ID | Type | Usage |
|---|---|---|
| `dockerhub` | utilisateur + token | `docker login` / `push` |
| `sonarqube-token` | secret texte | analyse SonarQube |
| `kubeconfig` | fichier secret | `kubectl` vers K3s |

## 9. Images Docker Hub

- https://hub.docker.com/r/nplnguyen/mobility-api
- https://hub.docker.com/r/nplnguyen/mobility-etl
- https://hub.docker.com/r/nplnguyen/mobility-dashboard

Les images sont basées sur `python:3.11-slim`, avec uniquement les dépendances du composant. Elles tournent sous un utilisateur non-root (uid 10001) et ne contiennent aucun secret (`.dockerignore` exclut `.env`, tests, docs et manifests). Chaque tag `<build>-<commit>` renvoie au build Jenkins et au commit Git correspondants.

## 10. Installation et déploiement (VM)

**Prérequis :** VirtualBox, une VM Ubuntu Server 24.04+ (10 Go de RAM, 6 vCPU, 60 Go de disque, carte 1 NAT + carte 2 « réseau privé hôte »), un compte GitHub et un compte Docker Hub avec un *access token* (Account settings → Personal access tokens, droits Read & Write).

```bash
# 1. Dans la VM : récupérer le fork
git clone https://github.com/nplnguyen/efrei-real-time-urban-mobility-starter.git
cd efrei-real-time-urban-mobility-starter && git checkout dev

# 2. Docker, K3s, Helm, swap, réglages noyau (puis se déconnecter / reconnecter)
sudo bash scripts/vm-setup.sh

# 3. Jenkins + SonarQube
bash scripts/jenkins-prepare.sh <IP_VM>          # crée jenkins/.env et jenkins/kubeconfig
nano jenkins/.env                                 # JENKINS_ADMIN_PASSWORD, DOCKERHUB_TOKEN
cd jenkins && docker compose up -d sonarqube && cd ..
bash scripts/setup-sonarqube.sh '<MotDePasseAdmin!2026>'
cd jenkins && docker compose up -d --build && cd ..

# 4. Kubernetes : namespace + Secret (une seule fois)
bash scripts/bootstrap-k8s.sh

# 5. Monitoring
GRAFANA_PASSWORD='<mot-de-passe>' bash scripts/install-monitoring.sh
```

Ensuite : ouvrir Jenkins (`http://<IP_VM>:8080`) → job `urban-mobility` → **Lancer un build**. Les builds suivants partent tout seuls à chaque `git push` sur `dev`.

| Service | URL |
|---|---|
| Dashboard métier | `http://<IP_VM>:30080` |
| API + Swagger | `http://<IP_VM>:30081/docs` |
| Jenkins | `http://<IP_VM>:8080` |
| SonarQube | `http://<IP_VM>:9000` |
| Grafana | `http://<IP_VM>:30300` |
| Prometheus | `http://<IP_VM>:30090` |

**Objets Kubernetes** (`k8s/`) : Deployments `mobility-api` et `mobility-dashboard` (RollingUpdate `maxUnavailable: 0`), StatefulSets `postgres` (1 pod) et `cassandra` (3 pods, `OrderedReady`), un PVC `local-path` par pod de base de données, un CronJob `mobility-etl` (`*/5`, `concurrencyPolicy: Forbid`), le ConfigMap `mobility-config` et le Secret `mobility-secrets` (créé par script, jamais versionné, modèle dans `secret.example.yaml`). Tous les conteneurs ont des requests/limits CPU et mémoire. Readiness et liveness probes : HTTP pour l'API et le dashboard, `pg_isready` pour PostgreSQL, TCP 9042/7000 pour Cassandra avec une startup probe.

## 11. Mise à jour et retour arrière

- **Mise à jour :** `git push` sur `dev`, puis Jenkins reconstruit, publie et lance `scripts/deploy.sh <nouveau_tag>`. Le rolling update remplace les pods sans interruption.
- **Retour à la révision précédente :** `bash scripts/rollback.sh` (`kubectl rollout undo` des Deployments, historique annoté avec le tag d'image).
- **Retour à une version précise :** `bash scripts/deploy.sh <ancien_tag>`. Les tags restent disponibles sur Docker Hub.
- Historique : `kubectl -n mobility rollout history deployment/mobility-api`.

## 12. Cassandra : réplication et cohérence

**RF ≠ CL.** Le **facteur de réplication** (RF = 3) dit *combien de copies* de chaque ligne existent dans le cluster : ici une sur chacun des 3 nœuds. C'est une propriété du keyspace. Le **niveau de cohérence** (CL) dit *combien de réplicas doivent répondre* pour qu'une lecture ou une écriture réussisse. Il se choisit à chaque requête : ONE = 1, QUORUM = 2, ALL = 3. Une lecture voit forcément la dernière écriture quand **R + W > RF** (par exemple QUORUM + QUORUM : 2 + 2 > 3).

Protocole automatisé : `bash scripts/cassandra-scenarios.sh`. Chaque commande, sa sortie et l'état des nœuds sont consignés dans `docs/cassandra-tests/resultats-<date>.md`. Les pannes sont simulées en réduisant le StatefulSet (3 → 2 → 1 nœud) : les volumes sont conservés et les nœuds arrêtés apparaissent `DN` dans `nodetool status`.

**Résultats observés le 05/12/2026** (rapport complet : [`docs/cassandra-tests/resultats-20261205-123515.md`](docs/cassandra-tests/resultats-20261205-123515.md)) :

| Scénario | Nœuds UP | ONE | QUORUM | ALL | Message obtenu en cas d'échec |
|---|---|---|---|---|---|
| 1. Cluster sain | 3/3 | ✅ | ✅ | ✅ | — |
| 2. Un nœud arrêté (cassandra-2 `DN`) | 2/3 | ✅ | ✅ | ❌ | `Cannot achieve consistency level ALL` (`required_replicas: 3, alive_replicas: 2`) |
| 3. Retour du nœud | 3/3 | — | — | ✅ | — |
| 4. Deux nœuds arrêtés (cassandra-1 et -2 `DN`) | 1/3 | ✅ | ❌ | ❌ | `Cannot achieve consistency level QUORUM` (`required 2, alive 1`) puis `ALL` (`required 3, alive 1`) |
| 5. Cohérence | 3/3 | lecture de `s5` = **v2** | **v2** | — | — |

**Interprétation.**
- *Scénarios 1, 2 et 4 :* avec RF = 3, un niveau de cohérence réussit tant que le nombre de réplicas joignables est au moins égal au nombre de réponses exigées : ONE = 1, QUORUM = ⌊3/2⌋ + 1 = 2, ALL = 3. Cassandra refuse la requête **avant** de l'exécuter (`Unavailable`) quand ce nombre n'est pas atteint : il n'y a donc pas d'écriture partielle silencieuse. Le cluster tolère **une panne en QUORUM** et **deux pannes en ONE**.
- *Scénario 3 :* le nœud redémarre avec le **même Host ID** (son volume persistant est conservé), mais avec une nouvelle IP de pod, et redevient `UN`. Les écritures qu'il a manquées (`s2-one`, `s2-quorum`) lui ont été transmises par hinted handoff, puis `nodetool repair` a garanti la convergence : la lecture en **ALL**, qui exige les 3 réplicas, renvoie bien les deux lignes.
- *Scénario 5 :* `v1` a été écrit en ALL, puis `v2` en ONE pendant que cassandra-2 était arrêté et que le hinted handoff était désactivé. Avec W = 1 et R = 1, on a R + W = 2 ≤ RF : **une lecture périmée était possible**. Ici, la lecture ONE coordonnée par cassandra-2 a renvoyé `v2`, parce que le coordinateur a interrogé un réplica à jour (choix du snitch dynamique). Ce n'est pas une garantie. Avec QUORUM en lecture et en écriture (2 + 2 > 3), le résultat est garanti. La lecture QUORUM a aussi déclenché un *read repair* : la lecture ONE suivante renvoie `v2`.
- *Choix pour l'application :* l'ETL écrit en `LOCAL_QUORUM`, ce qui laisse l'historique disponible avec un nœud en panne sans risque de divergence durable. L'API lit en `LOCAL_ONE`, car un historique de KPI légèrement en retard est acceptable et la disponibilité est privilégiée.

Les niveaux de cohérence ne remplacent pas une stratégie applicative de gestion des conflits : Cassandra applique « la dernière écriture gagne » selon l'horodatage.

## 13. Monitoring (Prometheus / Grafana)

`scripts/install-monitoring.sh` installe `kube-prometheus-stack` (Alertmanager et composants de plan de contrôle non exposés par K3s désactivés), le `ServiceMonitor` de l'API et le dashboard **« Urban Mobility — Supervision technique »**.

| Indicateur | Source |
|---|---|
| API joignable, PostgreSQL / Cassandra vus par l'API | `up`, `mobility_dependency_up` |
| Nœuds Cassandra prêts (/3), pods non prêts, redémarrages | kube-state-metrics |
| Requêtes/s par route, latence p50/p95, taux de 5xx | `http_requests_total`, `http_request_duration_seconds` |
| Âge de la dernière ingestion, véhicules ingérés | `mobility_last_ingestion_*` |
| CPU / mémoire par pod et du nœud | cAdvisor, node-exporter |

Un pod indisponible apparaît dans « Pods non prêts » et dans le tableau d'état. Une instance Cassandra non joignable fait passer « Nœuds Cassandra prêts » sous 3. Une dégradation des ressources se voit sur les courbes CPU et mémoire.

## 14. Variables d'environnement

| Variable | Composants | Défaut |
|---|---|---|
| `POSTGRES_DSN` (**secret**) | ETL, API | aucun : **obligatoire** (fourni par le Secret Kubernetes `mobility-secrets`) |
| `CASSANDRA_HOSTS`, `CASSANDRA_PORT`, `CASSANDRA_DC` | ETL, API | `localhost`, `9042`, `dc1` |
| `CASSANDRA_KEYSPACE`, `CASSANDRA_RF` | ETL, API | `mobility`, `3` |
| `CASSANDRA_WRITE_CONSISTENCY` / `CASSANDRA_READ_CONSISTENCY` | ETL / API | `LOCAL_QUORUM` / `LOCAL_ONE` |
| `CASSANDRA_ENABLED` | ETL | `true` |
| `WEATHER_LATITUDE`, `WEATHER_LONGITUDE` | ETL | Paris |
| `ETL_INTERVAL_SECONDS` | ETL (mode boucle) | `300` |
| `API_URL` | Dashboard | `http://localhost:8000` |
| `APP_VERSION` | API | tag d'image (injecté au build) |
| `LOG_LEVEL` | tous | `INFO` |

## 15. Sécurité

- Aucun secret dans Git, dans les images ni dans les logs. `jenkins/.env`, `jenkins/kubeconfig` et les `.env` sont ignorés. Les credentials Jenkins sont masqués dans les logs. Le token Docker Hub passe par `--password-stdin`.
- Le mot de passe PostgreSQL est généré aléatoirement dans un Secret Kubernetes.
- Les conteneurs applicatifs tournent en non-root.
- Données : Dott GBFS (flux public) et Open-Meteo (licence CC BY 4.0, attribution : *Weather data by Open-Meteo.com*).

## 16. Problèmes rencontrés sur la VM et solutions

| Symptôme | Cause | Solution appliquée |
|---|---|---|
| Postgres et Cassandra jamais prêts, processus `gosu` à 80 % CPU, aucun log | `gosu` (changement d'utilisateur de l'entrypoint) bloqué sur le noyau Linux 7.0 d'Ubuntu 26.04 | conteneurs lancés directement avec l'utilisateur de la base (`runAsUser` 70 / 999) : l'entrypoint saute `gosu` |
| Postgres : `could not signal for checkpoint: Permission denied` | le profil AppArmor par défaut d'Ubuntu 26.04 bloque les signaux entre processus du conteneur | `securityContext.appArmorProfile: Unconfined` pour Postgres et Cassandra |
| Pods tués en boucle pendant leur premier démarrage | VM chargée (load > 6) : sondes trop strictes (timeout 1 s) | `startupProbe` + `timeoutSeconds: 5`, démarrage Cassandra jusqu'à 20 min |
| Étape Quality Gate bloquée 10 min | webhook SonarQube → Jenkins non reçu | `sonar.qualitygate.wait=true` : le scanner attend lui-même le verdict |
| `uv` : `Permission denied` sur `/tmp/uv-cache` | cache créé par root lors du build de l'image Jenkins | `UV_CACHE_DIR` dans `JENKINS_HOME` |
| Nœud Cassandra bloqué en `UJ` puis refus de bootstrap | volume d'un nœud déjà membre supprimé : nœud « mort » encore dans l'anneau | `nodetool removenode <host-id>` puis `nodetool assassinate` du fantôme, avant de recréer le nœud |
| Écritures Cassandra en timeout (`LOCAL_QUORUM`) | 5 000 écritures très parallèles sur 3 petits nœuds | concurrence réduite à 8 et timeout client de 30 s |

Ces incidents sont réutilisés comme exemples de diagnostic dans la vidéo (lecture des événements, logs et sondes Kubernetes).
