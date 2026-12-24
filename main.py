import os
import json
import base64
import hashlib
import secrets
import threading
import time
import urllib.request
from pathlib import Path
from uuid import uuid4
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Depends, Request, Form
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field
from pwdlib import PasswordHash
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import psycopg
from psycopg.rows import dict_row

# ======================================
# 1. CONFIGURATION
# ======================================

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# Kafka Producer
from events import publish_event, TOPIC as KAFKA_TOPIC

# LAB 9 : JWT signe en RS256 (cle asymetrique).
# AUTH est le seul a detenir la cle privee ; les autres microservices
# verifient la signature avec la cle publique publiee sur
# /.well-known/jwks.json, sans appeler AUTH a chaque requete.
ALGORITHM = "RS256"
JWT_ISSUER = os.getenv("AUTH_JWT_ISSUER", "msoa-auth")
JWT_AUDIENCE = os.getenv("AUTH_JWT_AUDIENCE", "msoa-ecommerce")

# Externalized Configuration (LAB 5 - Q6) :
# toutes les valeurs susceptibles de changer viennent de
# l'environnement (.env), avec des valeurs par defaut locales.
TOKEN_DURATION_MINUTES = int(os.getenv("AUTH_TOKEN_MINUTES", "15"))
CLIENT_TOKEN_MINUTES = int(os.getenv("AUTH_CLIENT_TOKEN_MINUTES", "10"))

ROLES = {"CUSTOMER", "ADMIN"}

# Scopes OAuth 2.0 proposes aux partenaires externes (LAB 9 - Q11)
SUPPORTED_SCOPES = {
    "payments:read",
    "inventory:read",
    "inventory:write",
    "catalog:products:write"
}


def load_private_key():
    """Cle privee lue dans un fichier monte (Secret Kubernetes,
    volume Docker). Sans fichier, une cle temporaire est generee :
    acceptable en developpement avec une seule instance, jamais
    avec plusieurs replicas (chacun signerait avec une cle differente)."""
    path = os.getenv("AUTH_JWT_PRIVATE_KEY_FILE")

    if path:
        with open(path, "rb") as f:
            return serialization.load_pem_private_key(
                f.read(), password=None
            )

    print("AUTH_JWT_PRIVATE_KEY_FILE absent : cle RSA temporaire")
    return rsa.generate_private_key(
        public_exponent=65537, key_size=2048
    )


PRIVATE_KEY = load_private_key()
PUBLIC_KEY = PRIVATE_KEY.public_key()

_public_der = PUBLIC_KEY.public_bytes(
    serialization.Encoding.DER,
    serialization.PublicFormat.SubjectPublicKeyInfo
)
KEY_ID = hashlib.sha256(_public_der).hexdigest()[:16]

_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(PUBLIC_KEY))
JWKS = {
    "keys": [
        {**_jwk, "kid": KEY_ID, "use": "sig", "alg": ALGORITHM}
    ]
}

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

                # LAB 9 : clients OAuth 2.0 (partenaires externes)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS oauth_clients (
                        client_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        secret_hash TEXT NOT NULL,
                        scopes TEXT NOT NULL,
                        created_at BIGINT NOT NULL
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


class RoleUpdate(BaseModel):
    role: str


class ClientRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[str] = Field(min_length=1)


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


def sign(claims, minutes):
    now = datetime.now(timezone.utc)

    payload = {
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "jti": str(uuid4()),
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
        **claims
    }

    return jwt.encode(
        payload,
        PRIVATE_KEY,
        algorithm=ALGORITHM,
        headers={"kid": KEY_ID}
    )


def create_token(user):
    # Claims necessaires a l'autorisation dans les autres services :
    # sub (identite) et role (permissions). Pas d'email ni de nom.
    return sign(
        {"sub": user["id"], "role": user["role"]},
        TOKEN_DURATION_MINUTES
    )


def decode_token(token):
    # Verifications : signature RS256 (algorithme impose), exp, iat,
    # emetteur et audience ; claims obligatoires presents.
    return jwt.decode(
        token,
        PUBLIC_KEY,
        algorithms=[ALGORITHM],
        audience=JWT_AUDIENCE,
        issuer=JWT_ISSUER,
        leeway=30,
        options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]}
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
        payload = decode_token(credentials.credentials)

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


def require_admin(current_user=Depends(get_current_session)):
    # 401 : identite inconnue ; 403 : identite connue, droits insuffisants
    if current_user["role"] != "ADMIN":
        raise HTTPException(
            status_code=403,
            detail="Administrator role required"
        )

    return current_user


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

    token = create_token(user)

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
        payload = decode_token(credentials.credentials)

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
# 11. ADMINISTRATION DES UTILISATEURS (ADMIN)
# ======================================

@app.get("/api/auth/users")
def list_users(admin=Depends(require_admin)):
    with get_db() as db:
        rows = db.execute(
            "SELECT * FROM users ORDER BY email"
        ).fetchall()

    return [safe_user(row) for row in rows]


@app.patch("/api/auth/users/{user_id}/role")
def update_role(
    user_id: str,
    data: RoleUpdate,
    admin=Depends(require_admin)
):
    role = data.role.strip().upper()

    if role not in ROLES:
        raise HTTPException(
            status_code=400,
            detail="Role must be CUSTOMER or ADMIN"
        )

    with get_db() as db:
        updated = db.execute(
            "UPDATE users SET role = %s WHERE id = %s",
            (role, user_id)
        ).rowcount

    if not updated:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    # Le nouveau role s'applique aux prochains tokens (15 min max)
    return safe_user(find_user_by_id(user_id))


# ======================================
# 12. CLE PUBLIQUE (JWKS)
# ======================================

@app.get("/.well-known/jwks.json")
def jwks():
    return JWKS


# ======================================
# 13. OAUTH 2.0 - CLIENT CREDENTIALS
# ======================================

def oauth_error(status, error, description):
    headers = {"Cache-Control": "no-store"}

    if status == 401:
        headers["WWW-Authenticate"] = 'Basic realm="oauth"'

    return JSONResponse(
        status_code=status,
        content={"error": error, "error_description": description},
        headers=headers
    )


@app.post("/api/auth/oauth/clients", status_code=201)
def create_client(data: ClientRequest, admin=Depends(require_admin)):
    scopes = sorted(set(data.scopes))
    unknown = [s for s in scopes if s not in SUPPORTED_SCOPES]

    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown scopes: {', '.join(unknown)}"
        )

    client_id = f"partner-{uuid4().hex[:12]}"
    client_secret = secrets.token_urlsafe(32)

    with get_db() as db:
        db.execute(
            """INSERT INTO oauth_clients
               (client_id, name, secret_hash, scopes, created_at)
               VALUES (%s, %s, %s, %s, %s)""",
            (
                client_id,
                data.name.strip(),
                password_hasher.hash(client_secret),
                " ".join(scopes),
                int(time.time())
            )
        )

    # Le secret n'est montre qu'une seule fois ; seul son hachage est stocke
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "name": data.name.strip(),
        "scopes": scopes
    }


@app.post("/api/auth/oauth/token")
def oauth_token(
    request: Request,
    grant_type: str = Form(None),
    scope: str = Form(None),
    client_id: str = Form(None),
    client_secret: str = Form(None)
):
    # Authentification du client : HTTP Basic (client_secret_basic)
    # ou champs du formulaire (client_secret_post), RFC 6749 section 2.3
    header = request.headers.get("authorization", "")

    if header.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(header[6:]).decode()
            client_id, client_secret = decoded.split(":", 1)
        except (ValueError, UnicodeDecodeError):
            return oauth_error(401, "invalid_client", "Malformed credentials")

    if grant_type != "client_credentials":
        return oauth_error(
            400, "unsupported_grant_type",
            "Only client_credentials is supported"
        )

    if not client_id or not client_secret:
        return oauth_error(401, "invalid_client", "Client authentication required")

    with get_db() as db:
        client = db.execute(
            "SELECT * FROM oauth_clients WHERE client_id = %s",
            (client_id,)
        ).fetchone()

    if client is None or not password_hasher.verify(
        client_secret, client["secret_hash"]
    ):
        return oauth_error(401, "invalid_client", "Unknown client or wrong secret")

    allowed = set(client["scopes"].split())
    requested = set(scope.split()) if scope else allowed

    if not requested <= allowed:
        return oauth_error(
            400, "invalid_scope",
            f"Scopes not granted to this client: {' '.join(sorted(requested - allowed))}"
        )

    granted = " ".join(sorted(requested))

    # Token d'application : pas de role utilisateur, seulement des scopes
    token = sign(
        {"sub": client_id, "client_id": client_id, "scope": granted},
        CLIENT_TOKEN_MINUTES
    )

    return JSONResponse(
        content={
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": CLIENT_TOKEN_MINUTES * 60,
            "scope": granted
        },
        headers={"Cache-Control": "no-store"}
    )


# ======================================
# 14. ROOT - TEST SERVEUR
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
        "jwt": ALGORITHM,
        "tls": request.url.scheme == "https",
        "kafka_topic": KAFKA_TOPIC
    }
