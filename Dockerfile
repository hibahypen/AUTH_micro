# ==========================================================
# LAB 6 - Image Docker du microservice Authentication
# ==========================================================

# Q4 - Runtime : Python 3.13 (version utilisee en developpement).
# Image "slim" (Debian, glibc) : bien plus legere que l'image complete,
# et compatible avec les wheels precompiles de confluent-kafka
# (librdkafka) et d'argon2-cffi, ce qu'Alpine (musl) n'est pas.
FROM python:3.13-slim

# Pas de fichiers .pyc, logs Python affiches immediatement
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Q5c - Repertoire de travail dans le conteneur
WORKDIR /app

# Q6 - Dependances AVANT le code source : cette couche reste en cache
# tant que requirements.txt ne change pas, meme si le code change.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Q5a - Seuls les fichiers necessaires a l'execution
COPY main.py events.py serve.py analytics_consumer.py migrate_sqlite_to_postgres.py ./

# Utilisateur non-root
RUN useradd --create-home --uid 10001 appuser
USER appuser

# Configuration par defaut pour un deploiement conteneurise.
# LAB 8 : les donnees sont dans PostgreSQL (DATABASE_URL), plus dans un fichier.
# LAB 9 : la cle privee JWT, les certificats TLS et le mot de passe de la
# base ne sont JAMAIS dans l'image (fichiers montes au demarrage).
ENV KAFKA_BOOTSTRAP_SERVERS=kafka:9092 \
    AUTH_KAFKA_TOPIC=auth-events \
    SERVICE_NAME=auth-service

# Q7a - Ports d'ecoute : 8081 en HTTP, 8443 en HTTPS avec mTLS (LAB 9)
EXPOSE 8081 8443

# serve.py lance uvicorn sur 0.0.0.0 ; il active le mTLS seulement si
# AUTH_TLS_CERT_FILE est defini.
CMD ["python", "serve.py"]
