import os
import json
import threading
import time
import urllib.request
from pathlib import Path
from uuid import uuid4
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from pwdlib import PasswordHash
import psycopg
from psycopg.rows import dict_row

# ======================================
# 1. CONFIGURATION
# ======================================

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# Kafka Producer
from events import publish_event, TOPIC as KAFKA_TOPIC

SECRET_KEY = os.getenv("AUTH_JWT_SECRET")

if not SECRET_KEY or len(SECRET_KEY) < 32:
    raise RuntimeError(
        "Configure AUTH_JWT_SECRET dans le fichier .env"
    )

ALGORITHM = "HS256"

# Externalized Configuration (LAB 5 - Q6) :
# toutes les valeurs susceptibles de changer viennent de
# l'environnement (.env), avec des valeurs par defaut locales.
TOKEN_DURATION_HOURS = int(os.getenv("AUTH_TOKEN_HOURS", "8"))

# LAB 8 : PostgreSQL remplace le fichier SQLite local
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://auth:auth_pwd@localhost:5432/auth_db"
)

CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "AUTH_CORS_ORIGINS",
        "http://localhost:5173,http://localhost:5174"
    ).split(",")
    if origin.strip()
]

# Service Discovery (LAB 5) : auto-enregistrement optionnel
# aupres du Service Registry du Gateway. Desactive si
# REGISTRY_URL n'est pas defini (enregistrement manuel possible
# via POST /registry/register).
REGISTRY_URL = os.getenv("REGISTRY_URL", "").rstrip("/")
SERVICE_NAME = os.getenv("SERVICE_NAME", "auth-service")
SERVICE_ADDRESS = os.getenv("SERVICE_ADDRESS", "").rstrip("/")

app = FastAPI(
    title="MSOA - Authentication Microservice",
    version="2.0.0"
)

password_hasher = PasswordHash.recommended()
bearer_scheme = HTTPBearer(auto_error=False)

# ======================================
# 2. CONFIGURATION CORS
# ======================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

# ======================================
# 3. BASE DE DONNEES POSTGRESQL
# ======================================

@contextmanager
def get_db():
    connection = psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=10
    )

    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_database(retries=30, delay=2):
    # La base peut demarrer apres le service : on reessaie
    for attempt in range(1, retries + 1):
        try:
            with get_db() as db:

                db.execute("""
                    CREATE TABLE IF NOT EXISTS users (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        email TEXT UNIQUE NOT NULL,
                        password_hash TEXT NOT NULL,
                        role TEXT NOT NULL DEFAULT 'CUSTOMER'
                    )
                """)

                db.execute("""
                    CREATE TABLE IF NOT EXISTS revoked_tokens (
                        jti TEXT PRIMARY KEY,
                        expires_at BIGINT NOT NULL
                    )
                """)
            return
        except psycopg.OperationalError as e:
            if attempt == retries:
                raise
            print(f"PostgreSQL not ready ({attempt}/{retries}): {e}")
            time.sleep(delay)


init_database()


REGISTRY_RETRY_SECONDS = int(os.getenv("REGISTRY_RETRY_SECONDS", "3"))
REGISTRY_HEARTBEAT_SECONDS = int(os.getenv("REGISTRY_HEARTBEAT_SECONDS", "30"))


def register_once():
    body = json.dumps({
        "name": SERVICE_NAME,
        "address": SERVICE_ADDRESS
    }).encode("utf-8")

    request = urllib.request.Request(
        f"{REGISTRY_URL}/registry/register",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST"
    )

    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status


def register_in_registry():
    """Self-registration : AUTH declare son nom logique et son
    adresse actuelle au Service Registry du Gateway.
    - tant que le Gateway n'est pas joignable : nouvel essai toutes
      les REGISTRY_RETRY_SECONDS secondes (ordre de demarrage des
      conteneurs non garanti) ;
    - ensuite : re-enregistrement toutes les REGISTRY_HEARTBEAT_SECONDS
      secondes, car le Registry est en memoire et se vide si le
      Gateway redemarre.
    Un echec n'empeche jamais AUTH de fonctionner."""
    if not REGISTRY_URL or not SERVICE_ADDRESS:
        return

    state = None  # None = debut, True = enregistre, False = injoignable

    while True:
        try:
            status = register_once()
            if state is not True:
                print(
                    f"Registered '{SERVICE_NAME}' -> {SERVICE_ADDRESS} "
                    f"(HTTP {status})"
                )
            state = True
            time.sleep(REGISTRY_HEARTBEAT_SECONDS)
        except Exception as e:
            if state is not False:
                print(
                    f"Service Registry unreachable ({REGISTRY_URL}), "
                    f"retrying every {REGISTRY_RETRY_SECONDS}s: {e}"
                )
            state = False
            time.sleep(REGISTRY_RETRY_SECONDS)


@app.on_event("startup")
def on_startup():
    threading.Thread(
        target=register_in_registry,
        daemon=True
    ).start()

# ======================================
# 4. MODELES DE DONNEES
# ======================================

class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# ======================================
# 5. FONCTIONS UTILITAIRES
# ======================================

def find_user_by_email(email):
    with get_db() as db:
        row = db.execute(
            "SELECT * FROM users WHERE email = %s",
            (email,)
        ).fetchone()

        return dict(row) if row else None


def find_user_by_id(user_id):
    with get_db() as db:
        row = db.execute(
            "SELECT * FROM users WHERE id = %s",
            (user_id,)
        ).fetchone()

        return dict(row) if row else None


def safe_user(user):
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "role": user["role"]
    }


def create_token(user_id):
    now = datetime.now(timezone.utc)

    payload = {
        "sub": user_id,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(
            hours=TOKEN_DURATION_HOURS
        )
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )


def get_current_session(
    credentials: HTTPAuthorizationCredentials = Depends(
        bearer_scheme
    )
):
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required"
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

        user_id = payload["sub"]
        jti = payload["jti"]

    except (jwt.InvalidTokenError, KeyError, TypeError):
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token"
        )

    with get_db() as db:
        revoked = db.execute(
            "SELECT 1 FROM revoked_tokens WHERE jti = %s",
            (jti,)
        ).fetchone()

    if revoked:
        raise HTTPException(
            status_code=401,
            detail="Token has been revoked"
        )

    user = find_user_by_id(user_id)

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="User not found"
        )

    return user


# ======================================
# 6. GESTION DES ERREURS
# ======================================

@app.exception_handler(HTTPException)
async def http_error_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={"message": exc.detail}
    )


# ======================================
# 7. ENDPOINT REGISTER
# ======================================

@app.post("/api/auth/register", status_code=201)
def register(data: RegisterRequest):

    name = data.name.strip()
    email = str(data.email).strip().lower()

    if not name:
        raise HTTPException(
            status_code=400,
            detail="Name is required"
        )

    if find_user_by_email(email):
        raise HTTPException(
            status_code=409,
            detail="Email already registered"
        )

    user_id = str(uuid4())

    hashed_password = password_hasher.hash(
        data.password
    )

    try:
        with get_db() as db:
            db.execute("""
                INSERT INTO users
                (id, name, email, password_hash, role)
                VALUES (%s, %s, %s, %s, %s)
            """, (
                user_id,
                name,
                email,
                hashed_password,
                "CUSTOMER"
            ))

    except psycopg.errors.UniqueViolation:
        raise HTTPException(
            status_code=409,
            detail="Email already registered"
        )

    # KAFKA : publication apres insertion reussie de l'utilisateur
    publish_event("UserRegistered", user_id, {"role": "CUSTOMER"})

    return {
        "id": user_id,
        "name": name,
        "email": email,
        "role": "CUSTOMER"
    }


# ======================================
# 8. ENDPOINT LOGIN
# ======================================

@app.post("/api/auth/login")
def login(data: LoginRequest):

    email = str(data.email).strip().lower()

    user = find_user_by_email(email)

    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    valid_password = password_hasher.verify(
        data.password,
        user["password_hash"]
    )

    if not valid_password:
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password"
        )

    token = create_token(user["id"])

    # KAFKA : publication apres connexion reussie
    publish_event("UserLoggedIn", user["id"])

    return {
        "user": safe_user(user),
        "token": token
    }


# ======================================
# 9. ENDPOINT ME
# ======================================

@app.get("/api/auth/me")
def get_me(
    current_user=Depends(get_current_session)
):
    return safe_user(current_user)


# ======================================
# 10. ENDPOINT LOGOUT
# ======================================

@app.post("/api/auth/logout")
def logout(
    credentials: HTTPAuthorizationCredentials = Depends(
        bearer_scheme
    )
):
    if credentials is None:
        return {"success": True}

    try:
        payload = jwt.decode(
            credentials.credentials,
            SECRET_KEY,
            algorithms=[ALGORITHM]
        )

    except jwt.InvalidTokenError:
        return {"success": True}

    jti = payload.get("jti")
    expires_at = payload.get("exp")
    user_id = payload.get("sub")

    if jti and expires_at:
        with get_db() as db:

            cursor = db.execute(
                """INSERT INTO revoked_tokens (jti, expires_at)
                   VALUES (%s, %s) ON CONFLICT (jti) DO NOTHING""",
                (jti, int(expires_at))
            )

            is_new = cursor.rowcount == 1

            db.execute(
                "DELETE FROM revoked_tokens WHERE expires_at < %s",
                (int(datetime.now(timezone.utc).timestamp()),)
            )

        # KAFKA : publication uniquement lors
        # de la premiere revocation du token
        if is_new and user_id:
            publish_event("UserLoggedOut", user_id)

    return {"success": True}


# ======================================
# 11. ROOT - TEST SERVEUR
# ======================================

@app.get("/")
def home(request: Request):
    return {
        "service": "MSOA Authentication Service",
        "status": "running",
        "port": request.url.port,
        "communication": [
            "REST",
            "Kafka Event Streaming"
        ],
        "database": "PostgreSQL",
        "kafka_topic": KAFKA_TOPIC
    }
