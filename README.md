# Authentication Microservice — MSOA E-commerce

## Description

Microservice REST d'authentification développé avec Python et FastAPI dans le cadre du TP d'Architecture Orientée Microservices (MSOA).

Il permet l'inscription, la connexion, la récupération du profil et la déconnexion des utilisateurs.

## Technologies

- Python / FastAPI
- SQLite
- JWT (JSON Web Token)
- Argon2 (hachage des mots de passe)
- Uvicorn

## Installation

Créer un environnement virtuel :

```bash
python -m venv .venv
```

Installer les dépendances (Git Bash sur Windows) :

```bash
./.venv/Scripts/python.exe -m pip install -r requirements.txt
```

Créer un fichier `.env` à partir de `.env.example` et remplacer la valeur de `AUTH_JWT_SECRET` par une clé secrète générée de manière sécurisée.

Lancer le serveur :

```bash
./.venv/Scripts/python.exe -m uvicorn main:app --reload --port 8081
```

Documentation API : http://localhost:8081/docs

## Endpoints REST

| Méthode | Endpoint | Description |
|---|---|---|
| POST | `/api/auth/register` | Inscription |
| POST | `/api/auth/login` | Connexion et génération JWT |
| GET | `/api/auth/me` | Profil de l'utilisateur connecté |
| POST | `/api/auth/logout` | Révocation du JWT |

## Communication avec React

Le frontend React est configuré avec `AUTH: "rest"` dans `src/config/backend.js` et communique avec le microservice sur le port 8081.

Le frontend utilise les API REST pour les opérations d'authentification et transmet le JWT dans l'en-tête Authorization pour les requêtes protégées.

## Sécurité

- Mots de passe hachés avec Argon2
- Tokens JWT signés et expirables
- Révocation des tokens lors de la déconnexion
- Configuration CORS pour le frontend React
- Secrets exclus du dépôt Git

## Tests

Les scénarios à vérifier sont l'inscription, la connexion, la récupération du profil, la déconnexion, le refus des identifiants incorrects et le refus des emails déjà enregistrés.


## LAB 4 — Kafka Event Streaming

- `events.py` : le Producer `confluent-kafka` publie `UserRegistered`, `UserLoggedIn` et `UserLoggedOut` sur le topic `auth-events` (3 partitions, rétention 7 jours).
- `analytics_consumer.py` : Consumer de démonstration avec commit manuel des offsets et replay par un nouveau groupe.

## LAB 5 — API Gateway et Service Discovery

- `gateway/` : Gateway personnel de test avec routage statique. Il n'est pas utilisé dans l'architecture finale : le Gateway commun se trouve dans `gateway-service` du dépôt collectif `msoa-ecommerce-backend`.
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
| 5a. Fichiers nécessaires | `main.py`, `events.py`, `requirements.txt` (et `analytics_consumer.py`, outil de démonstration) |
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
