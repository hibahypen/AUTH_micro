import os
import ssl

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
import httpx

from security.jwt_guard import verify_token

app = FastAPI(
    title="E-Commerce API Gateway",
    version="2.0.0"
)

# ======================================
# 1. CONFIGURATION CORS
# ======================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

# ======================================
# 2. ROUTAGE STATIQUE
# ======================================

# GATEWAY_ROUTES="auth=https://auth-service:8443,orders=http://orders:8000"
DEFAULT_ROUTES = "auth=http://localhost:8087,catalog=http://localhost:8082"

SERVICES = dict(
    item.strip().split("=", 1)
    for item in os.getenv("GATEWAY_ROUTES", DEFAULT_ROUTES).split(",")
    if item.strip()
)

# ======================================
# 3. SECURITE (LAB 9)
# ======================================

# Routes accessibles sans JWT. Tout le reste exige un token valide :
# le Gateway rejette tot les requetes non authentifiees, mais chaque
# microservice revalide le token et applique ses propres regles
# d'autorisation (une requete peut contourner le Gateway).
PUBLIC_ROUTES = {
    ("POST", "auth/login"),
    ("POST", "auth/register"),
    ("POST", "auth/logout"),
    ("POST", "auth/oauth/token"),
}
PUBLIC_GET_PREFIXES = ("products",)


def is_public(method, path):
    if (method, path.rstrip("/")) in PUBLIC_ROUTES:
        return True
    return method == "GET" and path.startswith(PUBLIC_GET_PREFIXES)


def upstream_tls():
    """Certificat client du Gateway pour les services en mTLS."""
    cert = os.getenv("MTLS_CERT_FILE")
    if not cert:
        return True
    context = ssl.create_default_context(cafile=os.environ["MTLS_CA_FILE"])
    context.load_cert_chain(cert, os.environ["MTLS_KEY_FILE"])
    return context


TLS = upstream_tls()

# ======================================
# 4. TEST DU GATEWAY
# ======================================

@app.get("/")
def home():
    return {
        "service": "API Gateway",
        "status": "running",
        "routing": "static",
        "routes": sorted(SERVICES)
    }

# ======================================
# 5. REVERSE PROXY
# ======================================

@app.api_route(
    "/api/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"]
)
async def proxy(request: Request, path: str):

    service_name = path.split("/")[0]

    service_address = SERVICES.get(service_name)

    if service_address is None:
        raise HTTPException(
            status_code=404,
            detail="Unknown microservice"
        )

    if not is_public(request.method, path):
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            return JSONResponse(
                status_code=401,
                content={"message": "Authentication required"},
                headers={"WWW-Authenticate": "Bearer"}
            )
        try:
            verify_token(header[7:])
        except HTTPException as e:
            return JSONResponse(
                status_code=e.status_code,
                content={"message": e.detail},
                headers=e.headers
            )

    target_url = f"{service_address}/api/{path}"

    excluded_headers = {
        "host", "content-length", "connection",
        "transfer-encoding", "keep-alive",
        "upgrade", "te", "trailer",
        "proxy-authorization", "proxy-authenticate"
    }

    # L'en-tete Authorization est transmis tel quel au microservice
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in excluded_headers
    }

    try:
        async with httpx.AsyncClient(timeout=15.0, verify=TLS) as client:

            response = await client.request(
                method=request.method,
                url=target_url,
                params=request.query_params.multi_items(),
                headers=headers,
                content=await request.body()
            )

        response_headers = {
            key: value
            for key, value in response.headers.items()
            if key.lower() not in excluded_headers
            and key.lower() != "content-encoding"
        }

        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=503,
            detail="Microservice unavailable"
        )
