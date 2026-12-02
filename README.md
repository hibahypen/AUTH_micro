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
