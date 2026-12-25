# Authentication Microservice — MSOA E-commerce

## Description

Microservice d'authentification de la plateforme e-commerce MSOA, développé avec Python et FastAPI dans le cadre du module Architectures Orientées Microservices (Pr. Zouheir BANOU, Master Big Data & Data Science).

Il gère l'inscription, la connexion, le profil, la déconnexion et les rôles des utilisateurs. Il émet les JWT signés que les autres microservices vérifient eux-mêmes, et joue le rôle de serveur d'autorisation OAuth 2.0 pour les partenaires externes. Il publie ses événements sur Kafka.

Ce dépôt contient uniquement le microservice AUTH, dans sa version finale. Le travail de chaque lab est aussi conservé dans sa propre branche (`lab4-event-streaming` à `lab9-resilience-security`).

## Dépôts liés

| Composant | GitHub | Docker Hub |
|---|---|---|
| Authentication (AUTH) | [hibahypen/AUTH_micro](https://github.com/hibahypen/AUTH_micro) | [hibahypen1/auth-service](https://hub.docker.com/r/hibahypen1/auth-service) |
| Saga de commande (LAB 8) | [hibahypen/order-saga-orchestrator](https://github.com/hibahypen/order-saga-orchestrator) | [hibahypen1/order-saga-orchestrator](https://hub.docker.com/r/hibahypen1/order-saga-orchestrator) |
| Tableau de bord CQRS (LAB 8) | [hibahypen/dashboard-service](https://github.com/hibahypen/dashboard-service) | [hibahypen1/dashboard-service](https://hub.docker.com/r/hibahypen1/dashboard-service) |
| Gateway, configurations et déploiement de l'équipe | [ayamoujoud/msoa-ecommerce-backend](https://github.com/ayamoujoud/msoa-ecommerce-backend) | — |

## Technologies

- Python 3.13 / FastAPI / Uvicorn
- PostgreSQL 16 (psycopg)
- JWT RS256 (PyJWT, cryptography), OAuth 2.0 Client Credentials
- Argon2 (hachage des mots de passe et des secrets clients)
- Kafka (confluent-kafka)
- Docker, Kubernetes (HPA), mTLS

## Organisation du dépôt

| Élément | Rôle |
|---|---|
| `main.py` | API REST, accès PostgreSQL, JWT, rôles, OAuth 2.0 |
| `events.py` | Producteur Kafka (`auth-events`) |
| `serve.py` | Lancement en HTTP (8081) ou en HTTPS avec mTLS (8443) |
| `migrate_sqlite_to_postgres.py` | Migration de l'ancienne base SQLite |
| `Dockerfile`, `compose.yaml` | Image et exécution locale (AUTH, PostgreSQL, Kafka) |
| `k8s/` | Déploiement Kubernetes : AUTH, PostgreSQL, HPA, NGINX, générateur de charge |
| `API_CONTRACT_AUTH.md` | Contrat de l'API |
| `tests/` | Scripts et résultats des labs |

## Installation

Générer la clé de signature JWT et les certificats (dossier `certs/`, exclu du dépôt) :

```bash
bash tests/lab9/gen_certs.sh certs
```

Lancer AUTH avec sa base et Kafka :

```bash
docker compose up -d --build
```

Ou avec l'image publiée : `docker pull hibahypen1/auth-service:3.1`.

En local (Git Bash sous Windows), avec une base PostgreSQL disponible :

```bash
python -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.txt
cp .env.example .env
./.venv/Scripts/python.exe serve.py
```

Documentation API : http://localhost:8081/docs

## Endpoints REST

| Méthode | Endpoint | Accès | Description |
|---|---|---|---|
| POST | `/api/auth/register` | public | Inscription |
| POST | `/api/auth/login` | public | Connexion et émission du JWT |
| POST | `/api/auth/logout` | public | Révocation du JWT |
| GET | `/api/auth/me` | authentifié | Profil de l'utilisateur connecté |
| GET | `/api/auth/users` | `ADMIN` | Liste des utilisateurs |
| PATCH | `/api/auth/users/{id}/role` | `ADMIN` | Changement de rôle |
| POST | `/api/auth/oauth/clients` | `ADMIN` | Enregistrement d'un partenaire OAuth 2.0 |
| POST | `/api/auth/oauth/token` | client OAuth | Token Client Credentials |
| GET | `/.well-known/jwks.json` | public | Clé publique de vérification des JWT |
| GET | `/` | public | État du service |

## Communication avec React

Le frontend React (`AUTH: "rest"` dans `src/config/backend.js`) passe par le Gateway. Il conserve la session renvoyée par le login et transmet le JWT dans l'en-tête `Authorization: Bearer` de chaque requête protégée.

## Sécurité

- Mots de passe hachés avec Argon2
- JWT signés en RS256, valides 15 minutes ; clé privée détenue par AUTH seul
- Révocation des tokens lors de la déconnexion
- Rôles `CUSTOMER` et `ADMIN`, scopes OAuth 2.0 pour les partenaires
- mTLS possible entre les services internes et AUTH
- Clés, certificats et secrets exclus du dépôt Git

## Tests

Les scripts et les sorties de chaque lab sont dans `tests/` (`tests/lab7/`, `tests/lab8/`, `tests/lab9/` et les fichiers `*.log` des LAB 4 à 6). Les sections suivantes présentent le travail et les résultats, lab par lab.

## LAB 4 — Kafka Event Streaming

- `events.py` : le Producer `confluent-kafka` publie `UserRegistered`, `UserLoggedIn` et `UserLoggedOut` sur le topic `auth-events` (3 partitions, rétention 7 jours).
- `tests/lab4/analytics_consumer.py` : Consumer de démonstration avec commit manuel des offsets et replay par un nouveau groupe. C'est un outil de test : il ne fait pas partie de l'image d'AUTH.

## LAB 5 — API Gateway et Service Discovery

- Gateway personnel de test avec routage statique (branche `lab5-gateway-discovery`). Il ne fait pas partie de l'architecture finale : le Gateway commun se trouve dans `gateway-service` du dépôt collectif `msoa-ecommerce-backend`.
- AUTH est intégré au Gateway collectif et à son Service Registry sous le nom `auth-service`. Via le Gateway, les URL prennent la forme `/auth/api/auth/...` ; le contrat REST d'AUTH ne change pas.
- Externalized Configuration : JWT, durée du token, base de données, CORS, Kafka et adresse du Registry sont lus depuis `.env` (voir `.env.example`). L'auto-enregistrement au Registry est optionnel (`REGISTRY_URL`, `SERVICE_ADDRESS`).
- Résultats (`tests/`) :
  - 23 tests OK sur 23 via le Gateway : register, login, me, logout ;
  - relocalisation d'AUTH de `8087` vers `9191` sans modifier le Gateway ;
  - HTTP 503 quand AUTH n'est pas enregistré ;
  - événements Kafka publiés puis relus.

## LAB 6 — Conteneurisation

### Partie I — Analyse

1. **Une VM par microservice résout la portabilité, pas le problème de fond.** Chaque service serait livré avec son OS, son runtime et ses dépendances : on n'installe plus rien à la main sur le serveur. En revanche, il faut toujours construire, patcher et maintenir un OS complet par service. Avec six services, le Gateway et l'infrastructure (Kafka, RabbitMQ), cela fait une dizaine d'OS à gérer.
2. **Limites des VM :**
   - **Ressources :** chaque VM embarque un noyau, un OS invité et de la RAM réservée (de l'ordre du Go), même pour un service FastAPI qui consomme quelques dizaines de Mo.
   - **Démarrage :** une VM démarre un OS complet, ce qui prend des dizaines de secondes à plusieurs minutes.
   - **Scalabilité :** ajouter une instance revient à créer une nouvelle VM. C'est lourd, lent et coûteux sur un matériel limité, alors que le nombre d'instances doit augmenter.
3. **Alternative : les conteneurs Docker.** Les conteneurs partagent le noyau de l'hôte et n'embarquent que le runtime et l'application. Chaque service reste isolé (processus, système de fichiers, réseau), et son image reste portable : elle tourne à l'identique partout où Docker est installé. On démarre une instance en une seconde environ, pour quelques dizaines de Mo, et on peut en lancer beaucoup sur une seule machine. Docker Compose orchestre l'ensemble de la plateforme.

### Partie II — Dockerfile d'AUTH

| Question | Réponse |
|---|---|
| 4a. Runtime | Python 3.13. Dépendances (`requirements.txt`, versions figées) : FastAPI, Uvicorn, PyJWT, pwdlib/Argon2, python-dotenv, email-validator, confluent-kafka. Infrastructure : un broker Kafka |
| 4b. Image de base | `python:3.13-slim` : même version qu'en développement, environ 4 à 5 fois plus légère que `python:3.13`, et basée sur Debian/glibc. On évite Alpine (musl) : les wheels précompilés de `confluent-kafka` (librdkafka) et d'`argon2-cffi` sont prévus pour glibc, et sous Alpine il faudrait tout compiler |
| 4c | `FROM python:3.13-slim` |
| 5a. Fichiers nécessaires | `main.py`, `events.py`, `requirements.txt` (et `analytics_consumer.py`, outil de démonstration, retiré de l'image dans la version finale 3.1) |
| 5b. `.dockerignore` | `.env` (secret JWT : ne doit jamais se retrouver dans une image publiée sur Docker Hub), `auth.db` (données locales, qui vivent dans un volume), `.venv` (binaires Windows, inutilisables sous Linux et volumineux), `__pycache__`, `tests/`, `.git`. Un contexte de build plus petit donne un build plus rapide et une image sans fuite de données |
| 5c | `WORKDIR /app` |
| 6a | `pip install --no-cache-dir -r requirements.txt` |
| 6b | **Avant** le code. Docker met chaque instruction en cache sous forme de couche. Si l'on copie d'abord `requirements.txt` puis qu'on installe, la couche `pip install` reste en cache tant que les dépendances ne changent pas. Modifier `main.py` ne relance donc pas l'installation (build de quelques secondes au lieu de plusieurs minutes) |
| 6c | `COPY requirements.txt .`, puis `RUN pip install ...`, puis `COPY main.py events.py analytics_consumer.py ./` |
| 7a | AUTH écoute sur `8081`, d'où `EXPOSE 8081` |
| 7b | `CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8081"]`. `0.0.0.0` est obligatoire : avec `127.0.0.1`, le service ne serait joignable que depuis l'intérieur du conteneur |
| 7c | **Non.** `EXPOSE` ne fait que documenter le port, il ne publie rien. Pour accéder au service depuis l'hôte, il faut publier le port avec `-p 8087:8081` (ou `ports:` dans Compose). Entre conteneurs d'un même réseau, le port est joignable sans publication |
| 8a | Non : Python est interprété, il n'y a pas de phase de compilation. Les dépendances natives arrivent déjà compilées (wheels) |
| 8b | Gain négligeable. Un multi-stage sert à jeter les outils de build (compilateur, SDK, sources). Ici, `pip` installe des wheels précompilés sans compilateur : l'image finale contiendrait exactement la même chose. On garde donc un seul étage, en optimisant avec `slim`, `--no-cache-dir`, `.dockerignore` et l'ordre des couches. Le conteneur tourne avec un utilisateur non-root |
| 9a | `docker build -t hibahypen1/auth-service:1.0 auth-service` |
| 9b | `docker run -d --name auth -p 8087:8081 --env-file auth-service/.env -v auth-data:/app/data hibahypen1/auth-service:1.0` (le secret JWT est fourni au lancement, pas dans l'image) |
| 9c | Script `test_lab6_docker.sh` : build, absence de secret dans l'image, endpoints REST, Kafka, persistance, puis push. Résultat dans `tests/lab6_results.log` |

### Partie III — Docker Compose

- **10a.** `docker tag` / `docker build -t hibahypen1/auth-service:1.0`, puis `docker login` et `docker push hibahypen1/auth-service:1.0`. Le dépôt Docker Hub est public, donc l'équipe peut faire `docker pull hibahypen1/auth-service:1.0` sans le code source.
- **10b.** (fichier `compose.yaml` commun dans le dépôt collectif `msoa-ecommerce-backend`) Composants : Kafka, RabbitMQ, API Gateway, AUTH, Catalog, Inventory, Orders, Payments et Shipping. Dans `compose.yaml`, chaque service est référencé avec `image:` et non `build:`. Pour AUTH, j'ai ajouté le bloc `auth-service` et le broker Kafka, qui manquait.
- **11a.** **Non** : dans un conteneur, `localhost` désigne le conteneur lui-même. Compose crée un réseau commun avec un DNS interne, et chaque conteneur joint les autres par leur **nom de service**. La configuration d'AUTH a été adaptée sans toucher au code (variables d'environnement du LAB 5) :
  - `KAFKA_BOOTSTRAP_SERVERS=kafka:9092` ;
  - `REGISTRY_URL=http://api-gateway:8080` ;
  - `SERVICE_ADDRESS=http://auth-service:8081`.

  AUTH s'enregistre lui-même dans le Registry. Il réessaie tant que le Gateway n'est pas prêt, puis se ré-enregistre toutes les 30 s, puisque le Registry est en mémoire.
- **11b.** Seul le **Gateway** doit être joignable de l'extérieur : c'est le point d'entrée unique du frontend. Son port est `${GATEWAY_PORT:-8080}:8080`, configurable car 8080 est déjà pris par Jenkins sur mon poste. AUTH et Kafka **ne sont pas publiés** : AUTH n'est accessible que via `/auth/...`, ce qui réduit la surface d'exposition. Les interfaces d'administration (RabbitMQ 15672) peuvent être publiées pour le développement.
- **Ordre de démarrage.** `depends_on` ne garantit que le lancement, pas la disponibilité. Kafka a donc un healthcheck. Un conteneur `kafka-init` crée les topics `auth-events` et `ecommerce.events` (3 partitions, 7 jours de rétention) une fois le broker sain. AUTH ne démarre qu'après (`condition: service_completed_successfully`). Sans cela, le premier événement (`UserRegistered`) était perdu, car il était publié avant que le broker soit prêt.
- **12a.** Doivent survivre à la suppression des conteneurs : la base SQLite d'AUTH (utilisateurs et jetons révoqués) et les journaux Kafka (rétention de 7 jours, nécessaire au replay du LAB 4).
- **12b.** Volumes nommés `auth_data:/app/data` et `kafka_data:/var/lib/kafka/data`.
- **13a.** `docker compose config --quiet`
- **13b.** `docker compose up -d --pull missing`
- **13c.** Script `test_lab6_compose.sh`. Il réalise les étapes suivantes :
  - suppression de l'image locale, puis `pull` depuis Docker Hub ;
  - démarrage, puis auto-enregistrement d'AUTH ;
  - test des 4 endpoints via le Gateway ;
  - lecture des événements Kafka ;
  - redémarrage du Gateway, suivi du ré-enregistrement automatique d'AUTH ;
  - `down` puis `up` pour vérifier que les données sont conservées.

  Résultat dans `tests/lab6_compose_results.log`.

## LAB 7 — Orchestration avec Kubernetes et NGINX

Fichiers : `k8s/deployment.yaml`, `k8s/service.yaml`, `k8s/nginx.conf`, `k8s/nginx-deployment.yaml`, `k8s/nginx-service.yaml`. Les sorties des commandes sont dans `tests/lab7/`.

Cluster utilisé : le Kubernetes local de Docker Desktop, avec un seul nœud (`desktop-control-plane`).

### Partie I — Analyse

**1.** Le serveur A (4 cœurs, 8 Go) héberge à lui seul toute la plateforme : les six microservices, le Gateway, Kafka, RabbitMQ et les bases SQLite. Lors des pics de trafic, ces conteneurs se disputent le même CPU et la même mémoire. Pour AUTH seul, 40 connexions simultanées font déjà monter le conteneur à près de 4 cœurs et 1 Go de RAM, à cause du hachage Argon2 (`tests/lab7/01_resources.log`). La machine sature, swappe ou tue des processus, et cesse de répondre. Docker Compose ne fait que redémarrer un conteneur arrêté sur la même machine : il ne répartit pas la charge et ne déplace rien ailleurs.

Cette machine est un point de défaillance unique. Toutes les instances tournent dessus, aucune réplique n'existe ailleurs et aucun mécanisme ne bascule le trafic. Si le serveur tombe (surcharge, panne matérielle, mise à jour de l'OS), toute l'application devient indisponible jusqu'à une intervention manuelle.

### Partie II — Déploiement avec Kubernetes

**2. Deployment (`k8s/deployment.yaml`)**

| Q | Choix |
|---|---|
| a | `apiVersion: apps/v1`, `kind: Deployment`. Le Deployment gère un ReplicaSet qui maintient en permanence le nombre de Pods demandé, et il permet les mises à jour progressives |
| b | `metadata.name: auth-service` |
| c | `spec.replicas: 3` |
| d | Label `app: auth-service` sur les Pods (`template.metadata.labels`) et `selector.matchLabels.app: auth-service` |
| e | Conteneur `auth-service`, image `hibahypen1/auth-service:1.0` (Docker Hub, LAB 6), `containerPort: 8081` |
| f | Variables : `AUTH_JWT_SECRET` (lue depuis le Secret `auth-jwt`, jamais écrite dans le dépôt), `AUTH_DB_PATH=/app/data/auth.db`, `KAFKA_BOOTSTRAP_SERVERS=kafka:9092`, `AUTH_KAFKA_TOPIC=auth-events`, `SERVICE_NAME=auth-service` |
| g | Requests `cpu: 250m`, `memory: 128Mi` ; limits `cpu: "1"`, `memory: 512Mi` (justification ci-dessous) |
| h | Fichier `k8s/deployment.yaml` |

Justification des ressources (Q2g), à partir de `docker stats` sur l'image du LAB 6 :

| Situation | CPU | Mémoire |
|---|---|---|
| Au repos | 0,25 % | 42 MiB |
| 40 connexions simultanées | jusqu'à 428 % | jusqu'à 983 MiB |
| Après la charge | 2,6 % | 30 MiB |

- **Requests.** Au repos, le service consomme presque rien. `128Mi` et `250m` couvrent le fonctionnement normal avec une marge, sans réserver inutilement la capacité du nœud pour 3 réplicas.
- **Limits.** Chaque login ou inscription calcule un hachage Argon2 qui réserve 64 MiB et occupe un cœur pendant le calcul. Avec `512Mi`, un Pod absorbe environ 6 hachages simultanés. Avec `256Mi`, il aurait été tué (OOMKilled) dès 3 ou 4 connexions simultanées. La limite CPU d'un cœur empêche un Pod de monopoliser le nœud : au-delà, les connexions ralentissent au lieu de faire tomber les autres services. Pour plus de connexions simultanées, on ajoute des réplicas, et la charge se répartit.

**Stockage.** AUTH utilise SQLite. Si chaque réplica avait sa propre base, un utilisateur inscrit via un Pod serait inconnu des deux autres, et le login échouerait une fois sur trois. Le PVC `auth-data` est donc monté par les 3 Pods, ce qui est possible sur ce cluster à un seul nœud. Sur un vrai cluster de cinq serveurs, il faudrait remplacer SQLite par une base partagée (PostgreSQL, par exemple), car un volume `ReadWriteOnce` ne peut pas être monté depuis plusieurs nœuds.

**Kafka.** La variable pointe vers le Service `kafka` de l'équipe. Les endpoints REST ne dépendent pas de Kafka : si le broker n'est pas joignable, l'erreur de publication est journalisée et la réponse HTTP reste correcte.

**3. Service (`k8s/service.yaml`)**

| Q | Choix |
|---|---|
| a | `apiVersion: v1`, `kind: Service`. Il donne une adresse stable (IP virtuelle et nom DNS `auth-service`) devant des Pods dont les IP changent |
| b | `metadata.name: auth-service` |
| c | `selector.app: auth-service`, soit les Pods du Deployment |
| d | `port: 8081` (port du Service), `targetPort: 8081` (port du conteneur) |
| e | `type: ClusterIP`. AUTH ne doit être appelé que depuis le cluster, par le Gateway ou NGINX. ClusterIP ne crée aucune ouverture vers l'extérieur, contrairement à NodePort et LoadBalancer. Le point d'entrée public reste le Gateway |
| f | Fichier `k8s/service.yaml` |

**4. Déploiement et validation**

a. Application des configurations (le Secret est créé à partir du `.env` local, non versionné) :
```bash
kubectl create secret generic auth-jwt --from-env-file=.env
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
kubectl rollout status deployment/auth-service
```

b. Lister les ressources :
```bash
kubectl get deployments
kubectl get pods -o wide
kubectl get services
```

c. Résultat (`tests/lab7/04_state.log`) : `auth-service 3/3`, `desired=3 ready=3 available=3`. Les 3 Pods sont en état `Running`.

d. Tests via la redirection de port `kubectl port-forward service/auth-service 8087:8081` (`tests/lab7/05_endpoints.log`) :

| Requête | Attendu | Obtenu |
|---|---|---|
| `GET /` | 200 | 200 |
| `POST /api/auth/register` | 201 | 201 |
| `POST /api/auth/register`, même email | 409 | 409 |
| `POST /api/auth/login` | 200 + JWT | 200 + JWT |
| `POST /api/auth/login`, mauvais mot de passe | 401 | 401 |
| `GET /api/auth/me` avec le token | 200 | 200 |
| `GET /api/auth/me` sans token | 401 | 401 |
| `POST /api/auth/logout` | 200 | 200 |
| `GET /api/auth/me` avec le token révoqué | 401 | 401 |

Le Service répartit ces requêtes entre les trois Pods. Toutes réussissent, ce qui confirme que les réplicas partagent bien la même base.

### Partie III — Tolérance aux pannes et répartition de charge

**5a. Stratégie : round robin pondéré.** Les serveurs n'ont pas la même puissance (4 à 24 cœurs). Avec un round robin simple, chaque réplica recevrait autant de requêtes, et le réplica placé sur un petit serveur saturerait pendant que les autres restent sous-utilisés. `least_conn` réagit à la charge mais ignore la capacité de chaque machine. `ip_hash` sert à l'affinité de session, inutile ici car le JWT est sans état. Le round robin pondéré attribue à chaque réplica une part du trafic proportionnelle à la capacité de son serveur. Ces capacités sont connues et fixes.

**5b. `k8s/nginx.conf` :** poids `1`, `2` et `3`. Les trois réplicas sont considérés comme placés sur les serveurs B (8 cœurs, 16 Go), D (16 cœurs, 32 Go) et E (24 cœurs, 48 Go). Le rapport 8:16:24 donne exactement 1:2:3 pour le CPU comme pour la RAM. Le serveur A, le plus faible et celui qui tombait, ne reçoit pas de réplica d'AUTH. C reste disponible pour les autres microservices.

**6. NGINX dans Kubernetes**
- a. IP des Pods : `kubectl get pods -l app=auth-service -o wide`. On obtient `10.244.0.9`, `10.244.0.11` et `10.244.0.10`, recopiées dans le bloc `upstream` de `nginx.conf`.
- b. `nginx.conf` est chargé dans un ConfigMap avec `kubectl create configmap nginx-conf --from-file=nginx.conf=k8s/nginx.conf`. `k8s/nginx-deployment.yaml` déploie l'image officielle `nginx:1.27` et monte ce fichier à la place de `/etc/nginx/nginx.conf`.
- c. `k8s/nginx-service.yaml` : Service `NodePort` (port 30080), point d'entrée accessible depuis l'extérieur du cluster. Le Kubernetes de Docker Desktop ne publie pas les NodePorts sur `localhost`, donc les tests passent par `kubectl port-forward service/nginx-lb 8088:80`.
- d. Sur 60 requêtes (`tests/lab7/07_distribution.log`), les 60 renvoient HTTP 200. La répartition lue dans le journal NGINX (`$upstream_addr`) suit exactement les poids 1:2:3 :

| Pod | IP | Poids | Requêtes |
|---|---|---|---|
| auth-service-74f7cdff6-57kd6 | 10.244.0.9 | 1 | 10 |
| auth-service-74f7cdff6-92tmq | 10.244.0.11 | 2 | 20 |
| auth-service-74f7cdff6-9x58c | 10.244.0.10 | 3 | 30 |

**7. Panne et reprise automatique** (`tests/lab7/08_fault.log`)
- a. L'état désiré est `spec.replicas = 3`. L'état réel est de 3 Pods `Ready` (`kubectl get deployment auth-service` affiche `3/3`).
- b. `kubectl delete pod auth-service-74f7cdff6-9x58c`, soit le réplica de poids 3.
- c. Le contrôleur du ReplicaSet compare en boucle l'état réel à l'état désiré. Dès que le Pod passe en `Terminating`, il n'en compte plus que 2 sur 3 et en crée un nouveau à partir du template du Deployment. Une seconde après la suppression, `auth-service-74f7cdff6-hlmdv` existe déjà, et il est `Running` en moins de 3 secondes. Le Deployment revient à `3/3` sans aucune intervention : c'est la réconciliation.
- d. Comparaison : le Pod supprimé était `auth-service-74f7cdff6-9x58c`, IP `10.244.0.10`. Son remplaçant est `auth-service-74f7cdff6-hlmdv`, IP `10.244.0.13`. Le préfixe (Deployment et hash du template) est identique, mais le suffixe et l'IP sont nouveaux. Un Pod est éphémère : son remplaçant est un nouvel objet, pas le même Pod redémarré.
- e. **Non.** Sur 60 nouvelles requêtes, les 60 renvoient bien HTTP 200, mais :

| IP | Requêtes |
|---|---|
| 10.244.0.10 (Pod supprimé) | 1 tentative, expirée (`upstream timed out`), relancée sur un autre réplica |
| 10.244.0.11 (poids 2) | 39 |
| 10.244.0.9 (poids 1) | 20 |
| 10.244.0.13 (nouveau Pod) | 0 |

`nginx.conf` contient des IP fixes. NGINX continue de viser l'ancienne IP : la première requête échoue au bout du `proxy_connect_timeout` de 2 s, puis est rejouée sur le serveur suivant. NGINX écarte alors ce serveur. Le nouveau Pod n'est pas dans la configuration, donc il ne reçoit rien. Le trafic se partage entre deux réplicas seulement (39/20, soit 2:1), et la capacité du serveur le plus puissant est perdue, alors que Kubernetes a bien rétabli 3 réplicas.

Solution : ne plus écrire d'IP de Pods en dur. On laisse NGINX suivre les Endpoints du Service, qui sont mis à jour automatiquement à chaque création ou suppression de Pod. Deux façons de le faire :
- un Service headless (`clusterIP: None`), qui renvoie l'IP de chaque Pod par DNS, avec `resolver` et le paramètre `resolve` dans l'upstream NGINX, pour que les adresses soient résolues à nouveau régulièrement ;
- plus simplement, le contrôleur Ingress NGINX, qui surveille les Endpoints et régénère sa configuration tout seul.

Pour garder des poids différents par serveur, on regroupe les réplicas par classe de serveur (un Deployment par classe, avec `nodeSelector`), et on pondère par groupe plutôt que par IP.

### Partie IV — Déploiement de la version 2.0

**8. Ressources pendant la transition** (N = nombre de réplicas en version 1.0)

| Stratégie | Ressources pendant la bascule |
|---|---|
| Rolling | N + `maxSurge` Pods (par exemple N+1) : surcoût faible, les Pods v1 sont remplacés un par un |
| Blue/Green | 2N : l'environnement v2 complet tourne à côté du v1 jusqu'à la bascule, ce qui double CPU et mémoire |
| Canary | N + k Pods v2, avec k petit (1 Pod pour commencer), puis on retire des v1 au fur et à mesure que les v2 sont ajoutés |

**9. Répartition des requêtes**
- **Rolling :** les deux versions servent en même temps. La part de v2 augmente à mesure que les Pods sont remplacés (0 %, puis 33 %, 66 % et 100 % avec 3 réplicas). Le Service répartit sans distinction, donc on ne choisit pas qui reçoit v2.
- **Blue/Green :** tout le trafic va sur v1 (blue) pendant que v2 (green) est déployé et testé à part. La bascule envoie 100 % du trafic vers v2 d'un coup, en changeant le sélecteur du Service ou la cible du load balancer.
- **Canary :** une petite part contrôlée du trafic va vers v2, par exemple 10 % avec des poids NGINX 9:1. On l'augmente par paliers (25 %, 50 %, puis 100 %) après avoir vérifié les erreurs et les temps de réponse à chaque étape.

**10. Défaut dans la version 2.0**
- **Rolling :** le défaut touche une part croissante d'utilisateurs jusqu'à sa détection, et si la mise à jour est terminée, tout le monde est touché. Le retour arrière (`kubectl rollout undo`) est lui-même une mise à jour progressive : il prend du temps, et les deux versions cohabitent encore pendant ce retour.
- **Blue/Green :** au moment de la bascule, 100 % des utilisateurs sont exposés au défaut. En revanche, le retour arrière est immédiat : v1 tourne encore, il suffit de rebasculer le trafic.
- **Canary :** seule la petite part routée vers v2 est touchée (10 %, par exemple). Le retour arrière est immédiat et sans risque : on remet le poids de v2 à 0 et on supprime les Pods canary. La majorité des utilisateurs ne voit rien.

**11. Recommandation : Canary.**
- **Contraintes matérielles :** l'entreprise ne peut pas se permettre de doubler les ressources pendant la bascule, ce qui exclut Blue/Green. Le Canary ne coûte que quelques Pods en plus.
- **Impact d'un défaut :** il reste limité à une petite part des requêtes, et le retour arrière est instantané. Le Rolling, au contraire, expose progressivement tout le monde sans contrôle de la proportion.
- **Outillage existant :** la pondération NGINX mise en place à la question 5 est exactement l'outil nécessaire pour doser la part de trafic envoyée à la version 2.0. On place les Pods v2 sur les serveurs les plus puissants pour que les mesures ne soient pas faussées par une machine saturée.

```mermaid
flowchart LR
    U[Utilisateurs] --> N[NGINX - round robin pondere]
    N -- "90 %" --> V1[Deployment auth-service v1.0<br/>3 Pods]
    N -- "10 %" --> V2[Deployment auth-service-canary v2.0<br/>1 Pod]
    V1 --> DB[(Donnees AUTH)]
    V2 --> DB
```

Déroulement de la transition :

| Étape | Trafic v1.0 / v2.0 | Pods v1.0 / v2.0 | Condition pour passer à l'étape suivante |
|---|---|---|---|
| 1 | 100 / 0 | 3 / 0 | Situation initiale |
| 2 | 90 / 10 | 3 / 1 | Taux d'erreur et latence de v2 équivalents à v1 |
| 3 | 50 / 50 | 2 / 2 | Pas d'anomalie |
| 4 | 0 / 100 | 0 / 3 | v2.0 devient la version de production, v1.0 est retirée |

En cas de défaut, on revient à l'étape 1 en mettant le poids de v2.0 à 0.

## LAB 8 — Gestion des données dans les microservices

| Problème | Emplacement |
|---|---|
| 1. PostgreSQL pour AUTH | `main.py`, `migrate_sqlite_to_postgres.py`, `Dockerfile`, `compose.yaml` |
| 2. Saga (transactions distribuées) | dépôt [order-saga-orchestrator](https://github.com/hibahypen/order-saga-orchestrator) |
| 3. CQRS et tableau de bord | dépôt [dashboard-service](https://github.com/hibahypen/dashboard-service) |
| Tests et résultats | `tests/lab8/` (sorties `*.log`) |

Images Docker Hub : `hibahypen1/auth-service:2.0`, `hibahypen1/order-saga-orchestrator:1.0`, `hibahypen1/dashboard-service:1.0`.

Les tests d'intégration de ce lab (AUTH, Saga, Dashboard et participants de test réunis dans `compose.lab8.yaml`) se trouvent dans la branche `lab8-data-management`. La Saga et le Dashboard sont des microservices distincts, chacun dans son dépôt.

### Problème 1 — Nouvelle technologie de base de données

**1. Stratégie de réplication : single-leader.**

Les écritures d'AUTH sont rares (inscription, déconnexion) et les lectures nombreuses (login, vérification d'un token à chaque requête). Un seul leader ordonne toutes les écritures, ce qui garantit l'unicité de l'email : deux inscriptions simultanées avec la même adresse ne peuvent pas réussir toutes les deux. Les followers absorbent les lectures.

Les deux autres stratégies ne conviennent pas :
- **Multi-leader :** deux leaders pourraient accepter la même adresse en même temps, ce qui crée des conflits à résoudre après coup.
- **Leaderless (quorums, dernier écrit gagnant) :** elle ne garantit ni contrainte d'unicité ni transaction.

**2. Réplication synchrone pour les écritures.**

Une inscription ou une révocation de token ne doit pas disparaître si le leader tombe. Un token révoqué qui redevient valide après une bascule est une faille de sécurité.

Le coût en performance est faible : les écritures sont peu nombreuses, et le temps de réponse est dominé par le hachage Argon2 (plusieurs centaines de ms), pas par l'aller-retour vers le réplica.

Pour la disponibilité, une réplication synchrone vers un seul réplica bloque les écritures si ce réplica tombe. On utilise donc un quorum (`synchronous_standby_names = 'ANY 1 (r1, r2)'`) : une écriture est confirmée dès qu'un réplica sur deux l'a reçue. Les réplicas peuvent servir les lectures non critiques en asynchrone.

**3. Garanties de cohérence**
- a. **Cohérence forte requise pour :**
  - l'unicité de l'email à l'inscription ;
  - la vérification de la révocation dans `GET /me` et après `POST /logout` (un token révoqué doit être refusé immédiatement, partout) ;
  - le login juste après une inscription, qui doit lire le compte qui vient d'être créé ;
  - le rôle d'un utilisateur, qui conditionne ses droits.
- b. **Cohérence à terme acceptable pour :** les statistiques du tableau de bord (nombre d'inscrits, de connexions), les événements Kafka destinés à l'analyse, la date de dernière connexion.

**4. CAP : la cohérence est prioritaire.**

Exemple : un utilisateur se déconnecte, et son token est révoqué sur le nœud A. Une partition réseau isole ensuite le nœud B, qui n'a pas reçu la révocation. Si B privilégiait la disponibilité, il accepterait encore ce token, éventuellement volé, pendant toute la partition. Il vaut mieux qu'AUTH réponde 503 pendant quelques secondes plutôt que d'accepter un token révoqué ou d'enregistrer deux fois le même email.

**5. Choix : PostgreSQL**
- a. **Justification :**
  - le modèle relationnel correspond aux données : utilisateurs, tokens révoqués, contrainte `UNIQUE` sur l'email ;
  - les transactions ACID sont complètes, et les requêtes sont en SQL ;
  - la réplication single-leader correspond à la question 1 ;
  - la cohérence est configurable (réplication synchrone par quorum), ce qui correspond aux questions 2 et 4 ;
  - le déploiement est simple et les ressources nécessaires faibles, adaptées à un service à faible volume.

  Les autres candidats :
  - **CockroachDB** est aussi CP et fortement cohérent, mais ses ressources et sa complexité ne se justifient pas pour quelques milliers d'utilisateurs.
  - **Cassandra**, orientée AP et leaderless, ne garantit pas l'unicité.
  - **MongoDB** n'apporte rien à un modèle tabulaire.
- b. **Limites et compromis :**
  - pas de sharding natif : les écritures passent par un seul leader, et seule la lecture se répartit ;
  - la bascule automatique en cas de panne du leader demande un outil supplémentaire (Patroni, offre managée) ;
  - la réplication synchrone ajoute de la latence aux écritures, et le quorum doit rester joignable ;
  - le nombre de connexions est limité, ce qui demande un pool (PgBouncer) si les réplicas d'AUTH se multiplient ;
  - c'est un conteneur de plus à exploiter, avec ses sauvegardes.

### Migration

**6. Image et conteneur avec volume persistant** (`tests/lab8/01_postgresql_migration.log`)
```bash
docker pull postgres:16
docker run -d --name auth-db -e POSTGRES_DB=auth_db -e POSTGRES_USER=auth \
  -e POSTGRES_PASSWORD=<mot de passe> -v auth_pgdata:/var/lib/postgresql/data postgres:16
```
Le service `auth-db` de `compose.yaml` fait la même chose : volume nommé `auth_pgdata` monté sur `/var/lib/postgresql/data`, avec un healthcheck `pg_isready`. Après suppression puis recréation du conteneur, les 2 utilisateurs migrés sont toujours présents.

**7. Migration des données** : `migrate_sqlite_to_postgres.py`.
- Il lit `users` et `revoked_tokens` dans `auth.db` et crée les tables PostgreSQL si besoin.
- Il copie tout en une seule transaction : les lignes sont toutes copiées, ou aucune.
- Il vérifie ensuite que chaque utilisateur SQLite est présent dans PostgreSQL.
- On peut le relancer sans créer de doublons (`ON CONFLICT DO NOTHING`).

Commande : `docker compose --profile migration run --rm auth-migrate`.

Résultat : 2 utilisateurs et 1 token révoqué migrés, identiques à la source. Les hachages Argon2 sont copiés tels quels, donc les anciens mots de passe restent valides : `testkafka01@example.com` se connecte après la migration.

**8. Adaptation de la couche d'accès aux données** (`main.py`)
- Connexion avec `psycopg` via `DATABASE_URL`, au lieu du fichier SQLite. Au démarrage, le service réessaie tant que la base n'est pas prête.
- Paramètres `?` remplacés par `%s` ; `INSERT OR IGNORE` remplacé par `INSERT ... ON CONFLICT (jti) DO NOTHING`.
- `sqlite3.IntegrityError` remplacée par `psycopg.errors.UniqueViolation` (email déjà pris, réponse 409).
- `expires_at` passe en `BIGINT`.
- Endpoints, corps JSON et codes HTTP inchangés. Tous les tests passent (`tests/lab8/02_auth_endpoints.log`) :

| Requête | Attendu | Obtenu |
|---|---|---|
| `POST /api/auth/login`, utilisateur migré | 200 + JWT | 200 + JWT |
| `POST /api/auth/register` | 201 | 201 |
| `POST /api/auth/register`, même email | 409 | 409 |
| `POST /api/auth/login`, mauvais mot de passe | 401 | 401 |
| `GET /api/auth/me` | 200 | 200 |
| `POST /api/auth/logout` | 200 | 200 |
| `GET /api/auth/me` avec le token révoqué | 401 | 401 |

### Problème 2 — Transactions distribuées

**9. Passage d'une commande**
- a. **Microservices concernés :** Auth (identité du client), Catalog (prix), Orders, Inventory (stock), Payments et Shipping.
- b. **Transactions locales :**
  - Orders insère la commande en `PENDING_PAYMENT`, et Inventory décrémente le stock réservé (appel gRPC depuis Orders) ;
  - Payments insère le paiement `SUCCESS`, et Orders passe la commande en `PAID` ;
  - Shipping insère l'expédition `PREPARING`.

  Auth et Catalog sont seulement lus.
- c. **Ce qui se passe en cas d'échec après des commits :** chaque base est indépendante, donc rien n'annule automatiquement ce qui a déjà été validé. Si Shipping échoue après le paiement, le client est débité, le stock reste bloqué et la commande est `PAID`, mais elle ne sera jamais expédiée. La plateforme reste dans cet état incohérent tant que personne n'intervient.
- d. **Transactions de compensation :**

| Transaction locale | Compensation |
|---|---|
| Shipping : création de l'expédition | `PATCH /api/shipments/{id}/status` → `CANCELLED` |
| Payments : paiement accepté | `POST /api/payments/order/{orderId}/refund` → `REFUNDED` |
| Orders + Inventory : commande et réservation | `POST /api/orders/{orderId}/cancel` → `CANCELLED`, puis Orders libère le stock dans Inventory |

**10. Choix : orchestration.**
- **Un processus strictement ordonné :** quatre participants, et les compensations doivent s'exécuter dans l'ordre inverse. Un orchestrateur porte cette logique à un seul endroit.
- **Un état consultable :** le journal `saga_db` donne l'état de chaque saga, ce qui facilite le suivi, la gestion des délais d'attente, les nouvelles tentatives et le débogage.
- **L'indépendance des services :** l'orchestrateur appelle les commandes REST que les services de l'équipe exposent déjà (`cancel`, `refund`, changement de statut), sans modifier leur code.

En chorégraphie, chaque service devrait écouter les événements des autres et savoir quoi compenser. La logique serait dispersée, l'état global d'une commande ne serait visible nulle part, et des dépendances en boucle apparaîtraient entre services.

Le compromis : l'orchestrateur est un composant de plus. Son état est persisté dans PostgreSQL pour qu'il puisse être relancé ou répliqué.

**11. Implémentation** (dépôt [order-saga-orchestrator](https://github.com/hibahypen/order-saga-orchestrator)) : `POST /api/sagas/place-order`, avec le JWT du client.
- Étapes : `VERIFY_USER` (Auth), `CREATE_ORDER` (Orders), `PROCESS_PAYMENT` (Payments), `CREATE_SHIPMENT` (Shipping).
- En cas d'échec, les étapes déjà validées sont compensées dans l'ordre inverse, avec 3 tentatives par compensation.
- Chaque exécution et chaque compensation sont enregistrées dans `saga_db`.
- Un événement `OrderSagaCompleted` ou `OrderSagaFailed` est publié sur Kafka.
- Consultation : `GET /api/sagas/{id}` et `GET /api/sagas`.

Les adresses des participants viennent de l'environnement (`ORDERS_URL`, `PAYMENTS_URL`, `SHIPPING_URL`). Pour le test, ces variables pointent vers des participants qui reproduisent les contrats REST d'Orders, Payments et Shipping (branche `lab8-data-management`). En déploiement d'équipe, il suffit de les faire pointer vers les vrais services.

Résultats (`tests/lab8/03_saga.log`) :

| Scénario | Réponse | État final | Compensations | Stock produit 1 |
|---|---|---|---|---|
| Commande normale | 201 | `COMPLETED` | aucune | 5 → 3 |
| Stock insuffisant | 409 | `FAILED` à `CREATE_ORDER` | rien à compenser | inchangé |
| Paiement refusé | 402 | `COMPENSATED` | commande annulée, stock libéré | inchangé |
| Shipping indisponible après paiement | 503 | `COMPENSATED` | remboursement, puis annulation de la commande | inchangé |
| Token invalide | 401 | `FAILED` à `VERIFY_USER` | rien à compenser | inchangé |

### Problème 3 — CQRS et agrégation par événements

**12.**
- a. **Pourquoi ne pas interroger directement les bases des autres microservices :**
  - le tableau de bord dépendrait du schéma interne de chaque service : un renommage de colonne le casserait ;
  - il faudrait partager des identifiants de base entre équipes ;
  - les technologies diffèrent (PostgreSQL, MySQL, SQLite), et aucune jointure n'est possible entre elles ;
  - les requêtes d'agrégation chargeraient les bases transactionnelles ;
  - la panne d'un service rendrait le tableau de bord indisponible.

  Tout cela casse l'indépendance des microservices.
- b. **Ce qu'apporte CQRS :** on sépare le côté écriture du côté lecture. Les écritures restent dans la base de chaque service. Les lectures du tableau de bord passent par une base dédiée (le Read Model), organisée exactement pour l'affichage, et alimentée par les événements que publient les services. Le tableau de bord n'interroge que sa propre base. Le prix à payer : il est cohérent à terme, avec quelques secondes de décalage.
- c. **Informations affichées :**
  - utilisateurs inscrits, nombre de connexions, sessions ouvertes (Auth) ;
  - commandes passées, abouties, compensées et échouées, chiffre d'affaires des commandes abouties (Saga) ;
  - expéditions par statut (Shipping) ;
  - produits les plus consultés (Catalog) ;
  - date du dernier événement traité.

**13. Événements publiés par AUTH**
- a. **Opérations qui modifient ces informations :**
  - `INSERT` dans `users` (inscription) : événement `UserRegistered` ;
  - `INSERT` dans `revoked_tokens` (déconnexion, première révocation seulement) : événement `UserLoggedOut` ;
  - le login n'écrit pas en base mais ouvre une session : événement `UserLoggedIn`.

  La suppression des tokens expirés ne change aucune information affichée, et AUTH n'a pas d'opération de modification ou de suppression d'utilisateur.
- b. Chaque événement est publié après le commit de la transaction : jamais d'événement pour une écriture annulée. `UserRegistered` porte maintenant le rôle de l'utilisateur. Le contrat ne contient toujours ni email, ni mot de passe, ni token.

  Limite connue : si Kafka est indisponible au moment du commit, l'événement est perdu. Le pattern Transactional Outbox y répondrait, en enregistrant l'événement dans la même transaction et en le publiant ensuite.

**14. Service `dashboard-service`** (dépôt [dashboard-service](https://github.com/hibahypen/dashboard-service))
- a. **Read Model :** base PostgreSQL `dashboard_db`, avec les tables :
  - `users_view`, `orders_view`, `shipments_view`, `products_view` ;
  - `processed_events`, pour ne jamais compter deux fois un événement.
- b. **Consommateur Kafka :**
  - il écoute `auth-events`, `order-saga-events`, `shipping-events` et `ecommerce.events`, dans les formats publiés par AUTH, la Saga, Shipping et Catalog ;
  - chaque événement met à jour le Read Model dans une transaction ;
  - l'offset n'est validé qu'après cette mise à jour (livraison « au moins une fois ») ;
  - un événement déjà traité est ignoré grâce à son identifiant.
- c. **Endpoint `GET /api/dashboard`**, résultat obtenu (`tests/lab8/04_cqrs_dashboard.log`) :

```json
{
  "users": {"registered": 2, "logins": 3, "openSessions": 2},
  "orders": {"total": 5, "completed": 1, "compensated": 2, "failed": 2, "revenue": 200.0},
  "shipments": {"total": 2, "byStatus": {"PREPARING": 1, "SHIPPED": 1}},
  "topProducts": [{"productId": "1", "consultations": 2}, {"productId": "2", "consultations": 1}]
}
```

Après une nouvelle inscription et une nouvelle commande, le tableau de bord passe à 3 inscrits et 6 commandes, pour un chiffre d'affaires de 250, sans aucun appel aux autres services. Après un redémarrage du service, les chiffres restent identiques : les événements relus ne sont pas comptés deux fois.

L'utilisateur migré au Problème 1 apparaît dans les connexions mais pas dans les inscriptions : il s'était inscrit avant la création de ce topic Kafka. Les événements Shipping et Catalog du test ont été publiés au format exact de ces services.

## LAB 9 — Résilience et sécurité des microservices

| Problème | Emplacement |
|---|---|
| 1. Mise à l'échelle automatique | `k8s/hpa.yaml`, `k8s/deployment.yaml`, `k8s/postgres.yaml`, `k8s/load-generator.yaml` |
| 2. JWT | `main.py` (émission RS256, JWKS, rôles) ; validation locale et Gateway : branche `lab9-resilience-security` |
| 3. mTLS | `serve.py`, `tests/lab9/gen_certs.sh` ; pile de test : branche `lab9-resilience-security` |
| 4. OAuth 2.0 | `main.py` (`/api/auth/oauth/clients`, `/api/auth/oauth/token`) |
| Tests et résultats | `tests/lab9/` (scripts et sorties `*.log`) |

Image Docker Hub : `hibahypen1/auth-service:3.0` (version finale : `3.1`, identique sans l'outil de démonstration du LAB 4).

Les clés et certificats sont générés en local et ne sont jamais versionnés :
- génération : `bash tests/lab9/gen_certs.sh certs` (le dossier `certs/` est dans `.gitignore`) ;
- Problèmes 2 à 4 : pile de test `compose.lab9.yaml` (AUTH, Gateway et participants), dans la branche `lab9-resilience-security` ;
- Problème 1 : `bash tests/lab9/run_problem1.sh`.

### Problème 1 — Adaptation aux variations de charge

**1.a. Choix : HPA seul.**
- La vente flash augmente le **nombre de requêtes**, pas le coût de chacune. Il faut donc plus de Pods, pas des Pods plus gros.
- AUTH est sans état : les utilisateurs sont dans PostgreSQL (LAB 8), et les sessions sont dans le JWT. N'importe quel replica peut répondre à n'importe quelle requête, donc on peut en ajouter ou en retirer à chaud.
- Le VPA ne convient pas ici :
  - pour changer les ressources d'un Pod, il le recrée, ce qui coupe des connexions au pire moment (20 h) ;
  - il reste limité à la taille d'un nœud ;
  - activé en même temps qu'un HPA sur le CPU, il crée un conflit : l'HPA calcule l'utilisation par rapport à la requête CPU, que le VPA modifie en permanence.
- Le VPA reste utile en mode recommandation (`updateMode: "Off"`), pour vérifier hors production si la requête de 200m est bien dimensionnée.

**1.b. Utilisation CPU moyenne** (utilisation = consommation / requête)
- Heures normales : 40m / 200m = **20 %**
- Vente flash : 180m / 200m = **90 %**

**1.c. Nombre de replicas souhaité**, avec la formule de l'HPA : `desired = ceil(current × utilisation / cible)`
- Heures normales : ceil(3 × 20 / 70) = ceil(0,857) = **1 replica**. Toute la charge (3 × 40m = 120m) passe alors sur ce Pod, soit 60 % : il n'y a pas de nouvelle remontée.
- Vente flash : ceil(3 × 90 / 70) = ceil(3,857) = **4 replicas**. La charge totale (540m) se répartit à 135m par Pod, soit 67,5 % : la situation est stable, sous la cible de 70 %.

Les deux valeurs restent dans les bornes 1–6.

**2. Manifests**
- `k8s/deployment.yaml` : 3 replicas au départ et une requête de `cpu: 200m`. C'est la référence de calcul de l'HPA.
  - Une readiness probe garantit qu'un nouveau Pod ne reçoit du trafic qu'une fois prêt.
  - La clé privée JWT est montée depuis un Secret.
- `k8s/postgres.yaml` : la base d'AUTH, dont dépendent tous les replicas.
- `k8s/hpa.yaml` : `autoscaling/v2`, de 1 à 6 replicas, avec une cible de 70 % de CPU.
  - Montée immédiate : jusqu'à 4 Pods ajoutés toutes les 15 s.
  - Descente seulement après 120 s de charge stable : on ne retire pas de Pods sur un creux passager pendant la vente.
  - En production, on garderait la fenêtre par défaut de 300 s.
- **metrics-server** : il fournit à l'HPA la consommation CPU des Pods.
- `k8s/load-generator.yaml` : la simulation de charge. Chaque requête est un login, dont la vérification Argon2 consomme du CPU, envoyé à débit constant (`RATE`).
  - Le script commence par une calibration : il mesure le coût CPU d'un login.
  - Il en déduit le débit qui reproduit 40m, puis 180m par Pod avec 3 replicas.

**3. Observation** (`tests/lab9/13_regular_hours.log`, `tests/lab9/14_flash_sale.log`)

Les deux scénarios suivent le même protocole :
1. 3 replicas au départ ;
2. application de la charge ;
3. mesure de l'utilisation réelle ;
4. création de l'HPA ;
5. suivi pendant 6 minutes.

Commandes : `kubectl top pods -l app=auth-service`, `kubectl get hpa auth-service`, `kubectl get deployment auth-service`, `kubectl describe hpa auth-service`.

Calibration (`12_calibration.log`) : un login coûte 0,30 s de CPU. Il faut donc 0,40 login/s pour 120m (3 × 40m) et 1,79 login/s pour 540m (3 × 180m).

| | Théorie (Q1) | Observé |
|---|---|---|
| Heures normales, consommation avec 3 replicas | 40m par Pod, soit 20 % | 45m par Pod, soit 22 % |
| Heures normales, replicas | **1** | 3 → 2 → **1**, environ 2 min après la création de l'HPA (fenêtre de descente) ; le Pod restant tourne entre 50 et 65 % (théorie : 60 %) |
| Vente flash, consommation avec 3 replicas | 180m par Pod, soit 90 % | 172m par Pod, soit 86 %, mesuré avant l'HPA ; 95 % lu par l'HPA à sa création |
| Vente flash, replicas | **4** | 3 → **5**, puis stable à 5 Pods entre 47 et 66 % |

**Heures normales : conforme à la théorie.**
- Un pic à 77 % sur le Pod unique n'a pas déclenché de montée : l'HPA tolère un écart de 10 % autour de la cible (77 / 70 = 1,1).

**Vente flash : un replica de plus que prévu.**
- Le rapport théorique est 3 × 90 / 70 = 3,86, juste sous 4. Au-delà de 93,3 % d'utilisation, le calcul donne 5.
- Chaque login est une rafale de CPU d'environ 0,3 s, donc la mesure fluctue d'environ ±10 % d'une fenêtre à l'autre. La première lecture de l'HPA (95 %) a donné ceil(3 × 95 / 70) = 5.
- Avec 5 Pods à environ 53 % en moyenne, 4 suffiraient. Mais l'HPA retient la recommandation la plus haute des 120 dernières secondes, et des lectures entre 59 et 66 % redonnent 5 : il garde donc 5 Pods.
- Ce comportement prudent est voulu pendant la vente. Avec 4 Pods, la marge sous la cible n'aurait été que de 2,5 points (67,5 % contre 70 %).
- La charge totale observée (environ 5 × 53 % × 200m ≈ 530m) correspond bien aux 540m prévus.

### Problème 2 — Sécurisation des requêtes clientes par JWT

**4.a. Endpoints d'AUTH**

| Endpoint | Accès | Autorisé |
|---|---|---|
| `POST /api/auth/register` | public | tout le monde |
| `POST /api/auth/login` | public | tout le monde |
| `POST /api/auth/logout` | public | révoque le token s'il est valide |
| `POST /api/auth/oauth/token` | public | le client s'authentifie avec son secret (Problème 4) |
| `GET /.well-known/jwks.json` | public | clé publique, utilisée par les autres services |
| `GET /` | public | état du service |
| `GET /api/auth/me` | protégé | tout utilisateur authentifié, pour son propre profil |
| `GET /api/auth/users` | protégé | `ADMIN` |
| `PATCH /api/auth/users/{id}/role` | protégé | `ADMIN` |
| `POST /api/auth/oauth/clients` | protégé | `ADMIN` |

Règles appliquées par les autres services pour les cas cités dans l'audit :
- `GET /api/orders` : client authentifié, qui ne voit que ses propres commandes ; l'`ADMIN` les voit toutes ;
- `PATCH /api/products/{id}/price` : `ADMIN` seulement ;
- `GET /api/payments` : `ADMIN`, ou partenaire avec le scope `payments:read` ;
- remboursement : `ADMIN`.

**4.b. Claims, durée de validité et vérifications**

Claims du token :
- `sub` : identifiant de l'utilisateur ;
- `role` : `CUSTOMER` ou `ADMIN` ;
- `iss` : `msoa-auth` ;
- `aud` : `msoa-ecommerce` ;
- `iat`, `exp` ;
- `jti` : identifiant unique, utilisé pour la révocation.

L'en-tête contient `alg: RS256` et `kid`. Ni email, ni nom, ni mot de passe : le token est lisible par quiconque le possède.

Validité : **15 minutes**.
- Les services vérifient le token localement, sans demander à AUTH s'il a été révoqué. Une durée courte limite donc la fenêtre pendant laquelle un token déconnecté ou volé reste utilisable.
- 15 minutes couvrent une session d'achat normale.

Vérifications faites par chaque service :
1. **Algorithme imposé à RS256.** On refuse `none` et `HS256`, sinon on s'expose à une attaque par confusion d'algorithme.
2. **Signature** vérifiée avec la clé publique correspondant au `kid`.
3. `exp` non dépassé, avec 30 s de tolérance d'horloge.
4. `iss` et `aud` attendus, et présence de tous les claims obligatoires.
5. **Autorisation** : vérification du rôle ou du scope, puis de la propriété de la ressource.

AUTH ajoute deux contrôles : le `jti` ne doit pas être révoqué, et l'utilisateur doit toujours exister.

La signature est **asymétrique** : seul AUTH détient la clé privée, et les autres services n'ont que la clé publique. Un service compromis ne peut donc pas fabriquer de tokens, ce qui serait possible avec un secret HS256 partagé.

**4.c. Où valider, où autoriser**
- **Le Gateway** valide le token : il rejette tôt (401) toute requête non authentifiée vers une route protégée, sans charger les services.
- **Chaque microservice** valide à nouveau le token et prend lui-même la décision d'autorisation : rôle, scope, propriété (« sa » commande, « son » produit). Seul le service connaît ses données.

Une requête peut contourner le Gateway : un appel depuis le réseau interne, un Pod compromis, un `port-forward`. Les tests sont donc faits aussi en accès direct (port 8096). Le Gateway n'est pas une frontière de confiance suffisante.

**5. AUTH émet un JWT signé** (`main.py`)
- Au login, AUTH signe le token en RS256 avec la clé privée (`AUTH_JWT_PRIVATE_KEY_FILE`, montée depuis un Secret).
- La clé publique est publiée sur `/.well-known/jwks.json`, avec son `kid`.
- La réponse du login garde son format : `{user, token}`.

Exemple de token obtenu (`tests/lab9/21_jwt.log`) :

```
en-tete : {'alg': 'RS256', 'kid': '…', 'typ': 'JWT'}
claims  : {'aud': 'msoa-ecommerce', 'exp': …, 'iat': …, 'iss': 'msoa-auth', 'jti': '…', 'role': 'CUSTOMER', 'sub': '…'}
validite: 900 secondes
```

**6. Transmission et validation**
- **Frontend :** `src/services/apiClient.js` envoie déjà `Authorization: Bearer <token>` sur chaque requête, avec la session enregistrée au login. Le format de réponse d'AUTH n'ayant pas changé, aucune modification n'est nécessaire. Un 401 (token expiré) remonte avec son statut, ce qui permet de renvoyer l'utilisateur vers la connexion.
- **Gateway :**
  - il vérifie le JWT sur toutes les routes sauf les routes publiques (login, register, logout, token OAuth, lecture du catalogue) ;
  - il transmet l'en-tête `Authorization` intact ;
  - les adresses des services viennent de `GATEWAY_ROUTES`.
- **Microservices :** `security/jwt_guard.py` (branche `lab9-resilience-security`, configuration partagée de l'équipe) est le module commun à intégrer dans chaque service.
  - Il télécharge une fois la clé publique d'AUTH et la garde en cache. Un `kid` inconnu déclenche un nouveau téléchargement, ce qui gère la rotation de clé.
  - Il fournit `current_claims`, `require_role(...)` et `require_scope(...)`.
  - Il n'appelle jamais AUTH pour valider une requête.
- **Démonstration :** dans le test, il est intégré à des participants qui reproduisent les endpoints sensibles d'Orders, Catalog, Payments et Inventory (branche `lab9-resilience-security`).

**7. Résultats** (`tests/lab9/21_jwt.log`, 62/62)

Chaque cas est testé via le Gateway **et** en accès direct au service.

| Scénario | Commandes, prix, paiements, liste des utilisateurs | Explication |
|---|---|---|
| a. Sans JWT | **401** partout | aucune identité : le Gateway et le service refusent tous les deux |
| b. Signature modifiée (rôle changé en `ADMIN`) | **401** | la signature ne correspond plus au contenu |
| b. Signé par une autre clé | **401** | le token n'a pas été émis par AUTH |
| b. Expiré | **401** `Token expired` | `exp` dépassé |
| b. `alg=none` | **401** | algorithme refusé |
| c. JWT valide, rôle `CUSTOMER` | commandes **200** (les siennes), prix **403**, paiements **403**, utilisateurs **403** | identité prouvée mais droits insuffisants : 403 et non 401 |
| d. JWT valide, rôle `ADMIN` | **200** partout | rôle requis présent |

Vérifications complémentaires :
- un client lit sa propre commande (**200**), mais pas celle d'un autre client (**403**) ;
- après un logout, `GET /api/auth/me` refuse le token révoqué (**401**). Le même token reste accepté par les autres services jusqu'à son expiration, car ils valident localement.

Ce dernier point est le compromis accepté de la validation locale, borné par la durée de 15 minutes.

### Problème 3 — Sécurisation des communications internes

**8.a. Communications à protéger, autour d'AUTH**
- **Gateway → AUTH :** les mots de passe (login, register) et les tokens y circulent. C'est la communication la plus sensible.
- **Services → AUTH (JWKS) :** la clé publique n'est pas secrète, mais son intégrité est critique. Un attaquant placé au milieu qui la remplacerait par la sienne pourrait faire accepter ses propres tokens.
- **Saga → AUTH :** vérification de l'utilisateur (LAB 8).
- **AUTH → PostgreSQL et AUTH → Kafka :** les hachages de mots de passe et les événements y transitent. PostgreSQL et Kafka ont leur propre configuration TLS.

**8.b. Certificats et confiance**
- **Une autorité de certification interne (CA) :** c'est la racine de confiance. Sa clé privée sert seulement à signer et n'est distribuée à aucun service.
- **Un certificat serveur pour AUTH :** usage `serverAuth`, SAN `DNS:auth-service`. Le client vérifie qu'il parle bien au service attendu.
- **Un certificat client par service, avec sa propre identité :** `api-gateway`, `orders-service`, usage `clientAuth`. Un service ne partage jamais son certificat.
- **La confiance :** chaque service reçoit le seul certificat de la CA comme magasin de confiance. Il accepte uniquement un pair dont le certificat a été signé par cette CA. Les deux côtés se vérifient mutuellement.
- **Une durée de vie courte :** 90 jours pour les certificats des services. En production, cert-manager ou un service mesh (Istio, Linkerd) les émet et les renouvelle automatiquement.

Pour le cas de l'audit (Shipping qui se fait passer pour Orders auprès de Payments), le mTLS fournit **l'identité prouvée** de l'appelant. Shipping ne peut pas présenter le certificat d'Orders sans sa clé privée. Payments doit ensuite **autoriser** par identité : seul `orders-service` peut demander un remboursement. Avec un mesh, c'est une `AuthorizationPolicy` basée sur cette identité.

**9. Implémentation : mTLS entre le Gateway et AUTH**
- `serve.py` démarre AUTH en HTTPS sur le port 8443 avec `ssl_cert_reqs=CERT_REQUIRED`. Un client sans certificat signé par la CA interne est refusé pendant la poignée de main TLS, avant d'atteindre l'application.
- Le Gateway présente son certificat `api-gateway` pour toutes ses requêtes vers AUTH.
- Le service participant présente `orders-service` pour récupérer la clé publique.
- Dans `compose.lab9.yaml` (branche `lab9-resilience-security`), chaque conteneur ne reçoit que ses propres fichiers, sous forme de secrets en lecture seule. Aucun ne reçoit la clé de la CA.

**10. Résultats** (`tests/lab9/22_mtls.log`)

Les tests sont faits depuis le réseau des conteneurs (curl) et depuis la machine hôte (Python).

| Tentative | Résultat | Explication |
|---|---|---|
| a. Certificat client valide (`api-gateway`) | **connexion établie**, TLS 1.3, HTTP 200 | les deux certificats sont vérifiés et le trafic est chiffré |
| b. Aucun certificat client | **refusée** (curl : erreur 56, connexion fermée) | AUTH exige un certificat et ferme la connexion pendant la poignée de main ; aucune requête HTTP n'est traitée |
| c. Certificat d'une CA non approuvée (`CN=orders-service`, signé par « Rogue CA ») | **refusée** (curl : erreur 56) | le nom `orders-service` ne prouve rien : seule compte la signature par la CA interne |

Contrôles complémentaires :
- un client qui ne fait pas confiance à la CA interne refuse le certificat d'AUTH : l'authentification se fait bien dans les deux sens ;
- une requête HTTP en clair vers le port 8443 est rejetée.

Comme le Gateway est le seul client accepté pour ces appels, la session de test du Problème 2 prouve aussi que le chemin chiffré fonctionne de bout en bout.

### Problème 4 — Sécurisation des appels de services externes

**11. Analyse des trois scénarios**

| | Comptabilité | Gestion d'inventaire | Fournisseurs |
|---|---|---|---|
| a. Client | logiciel du cabinet comptable externe | système d'inventaire tiers | application de chaque fournisseur (un client OAuth par fournisseur) |
| a. Propriétaire de la ressource | l'entreprise (données de paiement de la plateforme) | l'entreprise (stock) | le fournisseur pour ses fiches produit, dans le catalogue de l'entreprise |
| a. Ressources protégées | paiements et transactions (Payments) | quantités en stock (Inventory) | produits du fournisseur (Catalog) |
| b. Scopes | `payments:read` | `inventory:read`, `inventory:write` | `catalog:products:write` |
| b. Restrictions | lecture seule : ni remboursement, ni commandes, ni comptes clients | stock seulement : ni prix, ni commandes, ni paiements | création de produits, et modification de **ses seuls** produits (`supplierId` = `sub` du token) ; pas de modification de prix réservée à l'`ADMIN` |
| Flux | Client Credentials | Client Credentials | Client Credentials |

Les trois accès sont des intégrations de machine à machine, continues et sans utilisateur présent : le flux adapté est **Client Credentials** (RFC 6749, section 4.4).

Si un fournisseur passait par un portail web avec un employé connecté, on utiliserait Authorization Code avec PKCE, pour que l'employé consente lui-même à l'accès.

Restrictions communes :
- un client par partenaire, pour pouvoir révoquer un partenaire sans toucher aux autres ;
- des tokens de 10 minutes ;
- des secrets hachés (Argon2) ;
- jamais d'identifiants internes ni de comptes utilisateurs partagés.

**12. Implémentation**

AUTH joue le rôle de **serveur d'autorisation** pour les trois scénarios.
- `POST /api/auth/oauth/clients` (`ADMIN`) enregistre un partenaire et ses scopes autorisés. Le secret est affiché une seule fois, et seul son hachage est stocké.
- `POST /api/auth/oauth/token` reçoit un formulaire `grant_type=client_credentials` (et `scope`, optionnel).
  - Le client s'authentifie en HTTP Basic ou dans le formulaire.
  - Il ne peut demander que des scopes qui lui ont été accordés, ou un sous-ensemble.
  - AUTH renvoie un JWT signé avec la même clé, qui porte `scope` et `client_id` mais **aucun rôle utilisateur**.
  - Les erreurs suivent la RFC : `invalid_client` (401), `invalid_scope` et `unsupported_grant_type` (400).
- Les services ressources vérifient ces tokens avec `require_scope(...)` du même module `jwt_guard`.

Résultats (`tests/lab9/23_oauth.log`, 31/31) :

| Client | Autorisé | Refusé |
|---|---|---|
| Comptable (`payments:read`) | `GET /api/payments` **200** | remboursement **403**, stock **403**, commandes **403**, `GET /api/auth/me` **401** (ce n'est pas un utilisateur) |
| Inventaire (`inventory:read inventory:write`) | `GET /api/stock` **200**, `PUT /api/stock/1` **200** | `PUT` avec un token réduit à `inventory:read` **403**, paiements **403**, prix **403** |
| Fournisseur (`catalog:products:write`) | création **201**, modification de son produit **200** | modification par un autre fournisseur **403**, produit de la plateforme **403**, paiements **403** |
| Demande de token | secret correct **200** | mauvais secret **401** `invalid_client`, scope non accordé **400** `invalid_scope`, `grant_type=password` **400** |

Les mêmes refus s'appliquent en accès direct, sans le Gateway. Un `CUSTOMER` ne peut pas enregistrer de client OAuth (**403**).

### Remarques
- **Participants de test :** Orders, Catalog, Payments et Inventory sont représentés par des participants qui reproduisent les endpoints concernés (branche `lab9-resilience-security`). Pour sécuriser les vrais services de l'équipe, il suffit d'y intégrer `security/jwt_guard.py` et de configurer `JWT_JWKS_URL`.
- **Kafka :** il n'est pas déployé dans ces deux environnements de test, donc la publication d'événements y est désactivée (`AUTH_EVENTS_ENABLED=false`). Le comportement par défaut reste inchangé.
- **Cluster :** le Problème 1 tourne sur un cluster local à un nœud, créé avec kind (`tests/lab9/09_cluster.log`).
