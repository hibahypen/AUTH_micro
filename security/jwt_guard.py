"""Validation locale des JWT emis par le microservice AUTH (LAB 9).

Module commun a copier dans chaque microservice (et utilise par le
Gateway). La cle publique est telechargee une fois depuis le JWKS d'AUTH
puis gardee en cache : chaque requete est verifiee localement, sans
appel a AUTH. Une cle inconnue (nouveau "kid" apres rotation) declenche
un nouveau telechargement.

Utilisation dans FastAPI :

    from security.jwt_guard import current_claims, require_role, require_scope

    @app.get("/api/orders")
    def orders(claims=Depends(current_claims)): ...

    @app.patch("/api/products/{id}/price")
    def price(id: int, claims=Depends(require_role("ADMIN"))): ...

    @app.get("/api/payments")
    def payments(claims=Depends(require_scope("payments:read", roles=("ADMIN",)))): ...
"""
import os
import ssl

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

JWKS_URL = os.getenv(
    "JWT_JWKS_URL", "http://auth-service:8081/.well-known/jwks.json"
)
ISSUER = os.getenv("JWT_ISSUER", "msoa-auth")
AUDIENCE = os.getenv("JWT_AUDIENCE", "msoa-ecommerce")
ALGORITHMS = ["RS256"]


def mtls_context():
    """Contexte TLS client quand AUTH exige un certificat (mTLS)."""
    cert = os.getenv("MTLS_CERT_FILE")
    if not cert:
        return None
    context = ssl.create_default_context(cafile=os.environ["MTLS_CA_FILE"])
    context.load_cert_chain(cert, os.environ["MTLS_KEY_FILE"])
    return context


_jwks = jwt.PyJWKClient(
    JWKS_URL,
    cache_keys=True,
    lifespan=3600,
    timeout=5,
    ssl_context=mtls_context()
)
_bearer = HTTPBearer(auto_error=False)


def unauthorized(detail):
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"}
    )


def verify_token(token):
    """Signature RS256, exp/iat, emetteur, audience, claims obligatoires."""
    try:
        key = _jwks.get_signing_key_from_jwt(token).key
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(status_code=503, detail="Signing keys unavailable")
    except (jwt.PyJWKClientError, jwt.DecodeError, jwt.InvalidTokenError):
        raise unauthorized("Invalid token")

    try:
        return jwt.decode(
            token,
            key,
            algorithms=ALGORITHMS,
            audience=AUDIENCE,
            issuer=ISSUER,
            leeway=30,
            options={"require": ["exp", "iat", "sub", "jti", "iss", "aud"]}
        )
    except jwt.ExpiredSignatureError:
        raise unauthorized("Token expired")
    except jwt.InvalidTokenError:
        raise unauthorized("Invalid token")


def current_claims(
    credentials: HTTPAuthorizationCredentials = Depends(_bearer)
):
    if credentials is None:
        raise unauthorized("Authentication required")
    return verify_token(credentials.credentials)


def require_role(*roles):
    """Token d'utilisateur portant l'un des roles demandes."""
    def check(claims=Depends(current_claims)):
        if claims.get("role") not in roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return claims
    return check


def require_scope(scope, roles=()):
    """Token d'application (OAuth 2.0) portant le scope demande,
    ou token d'utilisateur portant l'un des roles indiques."""
    def check(claims=Depends(current_claims)):
        if scope in claims.get("scope", "").split():
            return claims
        if roles and claims.get("role") in roles:
            return claims
        raise HTTPException(
            status_code=403,
            detail=f"Scope '{scope}' required",
            headers={"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{scope}"'}
        )
    return check
