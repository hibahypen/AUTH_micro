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
COPY main.py events.py analytics_consumer.py ./

# Utilisateur non-root + dossier de la base SQLite (volume, Q12).
# /app/data : convention commune de l'equipe dans compose.yaml.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown appuser:appuser /app/data
USER appuser

# Configuration par defaut pour un deploiement conteneurise.
# AUTH_JWT_SECRET n'est JAMAIS dans l'image : il est fourni au lancement.
ENV AUTH_DB_PATH=/app/data/auth.db \
    KAFKA_BOOTSTRAP_SERVERS=kafka:9092 \
    AUTH_KAFKA_TOPIC=auth-events \
    SERVICE_NAME=auth-service

# Q7a - Port d'ecoute (documentation ; la publication se fait avec -p)
EXPOSE 8081

# Q7b - 0.0.0.0 : ecouter sur toutes les interfaces du conteneur
# (127.0.0.1 rendrait le service injoignable depuis l'exterieur)
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8081"]
