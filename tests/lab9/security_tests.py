"""LAB 9 - Verification de la securite (Problemes 2, 3 et 4).

Usage : python security_tests.py jwt|mtls|oauth
Variables : GATEWAY (Gateway), DIRECT (microservices sans passer par le
Gateway), AUTH_TLS (AUTH en mTLS), CERTS (dossier des certificats),
DATABASE_URL (base d'AUTH, pour creer le premier administrateur).
"""
import base64
import json
import os
import socket
import ssl
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import jwt
import psycopg
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

GATEWAY = os.getenv("GATEWAY", "http://localhost:8095")
DIRECT = os.getenv("DIRECT", "http://localhost:8096")
AUTH_TLS = os.getenv("AUTH_TLS", "https://localhost:8443")
CERTS = os.getenv("CERTS", "certs")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://auth:auth_pwd@localhost:5433/auth_db")
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".state.json")

results = []


def tls(client="api-gateway", ca="ca"):
    context = ssl.create_default_context(cafile=os.path.join(CERTS, f"{ca}.crt"))
    if client:
        context.load_cert_chain(os.path.join(CERTS, f"{client}.crt"), os.path.join(CERTS, f"{client}.key"))
    return context


def call(method, url, token=None, **kw):
    headers = kw.pop("headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = httpx.request(method, url, headers=headers, timeout=30, **kw)
    try:
        body = r.json()
    except ValueError:
        body = r.text
    return r.status_code, body


def short(body):
    if isinstance(body, dict):
        for k in ("message", "detail", "error"):
            if k in body:
                return f"{k}={body[k]}"
        return ", ".join(list(body)[:4])
    if isinstance(body, list):
        return f"{len(body)} element(s)"
    return str(body)[:60]


def check(label, expected, code, body):
    ok = code == expected
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}  {label:<58} attendu {expected}  obtenu {code}  ({short(body)})")


def summary():
    print(f"\n{sum(results)}/{len(results)} verifications reussies")
    return 0 if all(results) else 1


# ---------------------------------------------------------------- JWT

def admin_setup():
    """Un client et un administrateur (le premier ADMIN est promu en base
    par l'exploitant ; ensuite PATCH /api/auth/users/{id}/role suffit)."""
    tag = uuid.uuid4().hex[:6]
    users = {}
    for who in ("customer", "admin"):
        email = f"lab9_{who}_{tag}@example.com"
        code, body = call("POST", f"{GATEWAY}/api/auth/register",
                          json={"name": f"Lab9 {who}", "email": email, "password": "Test123456"})
        assert code == 201, (code, body)
        users[who] = {"id": body["id"], "email": email}
    with psycopg.connect(DATABASE_URL) as db:
        db.execute("UPDATE users SET role = 'ADMIN' WHERE id = %s", (users["admin"]["id"],))
    for who in users:
        code, body = call("POST", f"{GATEWAY}/api/auth/login",
                          json={"email": users[who]["email"], "password": "Test123456"})
        assert code == 200, (code, body)
        users[who]["token"] = body["token"]
    json.dump(users, open(STATE, "w"))
    return users


def private_key():
    with open(os.path.join(CERTS, "jwt_private.pem"), "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


def jwt_tests():
    users = admin_setup()
    customer, admin = users["customer"]["token"], users["admin"]["token"]

    print("== Q5 - JWT emis par AUTH (POST /api/auth/login) ==")
    print("  en-tete :", jwt.get_unverified_header(customer))
    claims = jwt.decode(customer, options={"verify_signature": False})
    print("  claims  :", {k: claims[k] for k in sorted(claims)})
    print("  validite:", claims["exp"] - claims["iat"], "secondes")
    jwks = httpx.get(f"{AUTH_TLS}/.well-known/jwks.json", verify=tls()).json()
    print("  JWKS    :", [{k: v for k, v in key.items() if k != "n"} for key in jwks["keys"]])

    # Tokens invalides
    head, payload, sig = customer.split(".")
    forged_payload = json.loads(base64.urlsafe_b64decode(payload + "=="))
    forged_payload["role"] = "ADMIN"
    tampered = ".".join([head, base64.urlsafe_b64encode(json.dumps(forged_payload).encode()).decode().rstrip("="), sig])
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = jwt.get_unverified_header(customer)["kid"]
    now = datetime.now(timezone.utc)
    base = {"iss": "msoa-auth", "aud": "msoa-ecommerce", "sub": users["admin"]["id"],
            "role": "ADMIN", "jti": str(uuid.uuid4())}
    foreign = jwt.encode({**base, "iat": now, "exp": now + timedelta(minutes=15)},
                         other_key, algorithm="RS256", headers={"kid": kid})
    expired = jwt.encode({**base, "iat": now - timedelta(minutes=30), "exp": now - timedelta(minutes=15)},
                         private_key(), algorithm="RS256", headers={"kid": kid})
    alg_none = jwt.encode({**base, "iat": now, "exp": now + timedelta(minutes=15)}, None, algorithm="none")

    # Creation d'une commande par le client (pour les tests de propriete)
    code, order = call("POST", f"{GATEWAY}/api/orders", customer, json={"productId": 1, "quantity": 1})
    assert code == 201, (code, order)

    targets = [
        ("GET   /api/orders", "GET", "/api/orders", None),
        ("PATCH /api/products/1/price", "PATCH", "/api/products/1/price", {"price": 1.0}),
        ("GET   /api/payments", "GET", "/api/payments", None),
        ("GET   /api/auth/users", "GET", "/api/auth/users", None),
    ]

    def run(scenario, token, expect):
        print(f"\n== Q7{scenario} ==")
        for label, method, path, body in targets:
            exp = expect(path)
            code, resp = call(method, f"{GATEWAY}{path}", token, json=body)
            check(f"Gateway : {label}", exp, code, resp)
            if path.startswith("/api/auth"):
                code, resp = auth_direct(method, path, token)
                check(f"Direct AUTH (mTLS) : {label}", exp, code, resp)
            else:
                code, resp = call(method, f"{DIRECT}{path}", token, json=body)
                check(f"Direct service : {label}", exp, code, resp)

    run("a - sans JWT", None, lambda p: 401)
    for name, tok in [("signature modifiee (role ADMIN ajoute)", tampered),
                      ("signe par une autre cle", foreign),
                      ("expire", expired),
                      ("alg=none", alg_none)]:
        run(f"b - JWT invalide : {name}", tok, lambda p: 401)
    run("c - JWT valide, role CUSTOMER", customer,
        lambda p: 200 if p == "/api/orders" else 403)
    run("d - JWT valide, role ADMIN", admin, lambda p: 200)

    print("\n== Q7c/d - propriete des ressources ==")
    code, body = call("GET", f"{GATEWAY}/api/orders/{order['id']}", customer)
    check("client : sa propre commande", 200, code, body)
    code, body = call("GET", f"{DIRECT}/api/orders", admin)
    check("admin : toutes les commandes", 200, code, body)
    code, body = call("POST", f"{GATEWAY}/api/auth/register",
                      json={"name": "Other", "email": f"other_{uuid.uuid4().hex[:6]}@example.com", "password": "Test123456"})
    code, body = call("POST", f"{GATEWAY}/api/auth/login", json={"email": body["email"], "password": "Test123456"})
    check("autre client : commande d'un tiers", 403, *call("GET", f"{GATEWAY}/api/orders/{order['id']}", body["token"]))
    code, body = call("GET", f"{GATEWAY}/api/auth/me", customer)
    check("client : GET /api/auth/me", 200, code, body)

    print("\n== Revocation (logout) ==")
    call("POST", f"{GATEWAY}/api/auth/logout", customer)
    check("token revoque : GET /api/auth/me (verifie par AUTH)", 401, *call("GET", f"{GATEWAY}/api/auth/me", customer))
    check("token revoque : GET /api/orders (validation locale)", 200, *call("GET", f"{GATEWAY}/api/orders", customer))
    return summary()


def auth_direct(method, path, token):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    r = httpx.request(method, f"{AUTH_TLS}{path}", headers=headers, timeout=30, verify=tls())
    return r.status_code, r.json()


# ---------------------------------------------------------------- mTLS

def mtls_tests():
    ca = os.path.join(CERTS, "ca.crt")
    cases = [
        ("a - certificat client valide (api-gateway, signe par la CA interne)",
         (os.path.join(CERTS, "api-gateway.crt"), os.path.join(CERTS, "api-gateway.key"))),
        ("b - aucun certificat client", None),
        ("c - certificat non approuve (CN=orders-service, signe par Rogue CA)",
         (os.path.join(CERTS, "rogue-client.crt"), os.path.join(CERTS, "rogue-client.key"))),
    ]
    for label, cert in cases:
        print(f"\n== Q10{label} ==")
        context = ssl.create_default_context(cafile=ca)
        if cert:
            context.load_cert_chain(*cert)
        host, port = AUTH_TLS.split("://")[1].split(":")
        try:
            with socket.create_connection((host, int(port)), timeout=10) as raw, \
                    context.wrap_socket(raw, server_hostname=host) as conn:
                try:
                    conn.sendall(f"GET / HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
                except OSError:
                    conn.recv(1)  # le serveur a ferme : lire l'alerte TLS qu'il a envoyee
                data = b""
                while chunk := conn.recv(4096):
                    data += chunk
                if not data:
                    raise ConnectionError("connexion fermee par le serveur, aucune reponse")
                peer = dict(x[0] for x in conn.getpeercert()["subject"])
                print(f"  {conn.version()} {conn.cipher()[0]}, serveur CN={peer['commonName']}")
                print(f"  {data.split(b'\r\n')[0].decode()} {data.split(b'\r\n\r\n', 1)[1].decode()}")
            outcome = "accepte"
        except (ssl.SSLError, ConnectionError, OSError, ValueError) as e:
            print(f"  connexion refusee : AUTH ferme la connexion pendant la poignee de main TLS,"
                  f" aucune requete HTTP n'atteint l'application ({type(e).__name__}: {e})")
            outcome = "refuse"
        expected = "accepte" if label.startswith("a") else "refuse"
        results.append(outcome == expected)
        print(f"  {'PASS' if outcome == expected else 'FAIL'}  attendu {expected}, obtenu {outcome}")

    print("\n== Serveur presente par AUTH ==")
    context = ssl.create_default_context(cafile=os.path.join(CERTS, "rogue-ca.crt"))
    context.load_cert_chain(os.path.join(CERTS, "api-gateway.crt"), os.path.join(CERTS, "api-gateway.key"))
    try:
        httpx.get(f"{AUTH_TLS}/", verify=context, timeout=10)
        print("  FAIL  un client qui ne fait pas confiance a la CA interne a accepte AUTH")
        results.append(False)
    except httpx.ConnectError as e:
        print(f"  PASS  le client refuse un serveur signe par une autre CA : {e}")
        results.append(True)

    print("\n== HTTP en clair sur le port mTLS ==")
    try:
        r = httpx.get(AUTH_TLS.replace("https://", "http://") + "/", timeout=10)
        print(f"  HTTP {r.status_code}")
        results.append(r.status_code >= 400)
    except httpx.HTTPError as e:
        print(f"  refuse : {type(e).__name__}")
        results.append(True)
    return summary()


# ---------------------------------------------------------------- OAuth 2.0

def token_request(client, scope=None, secret=None, grant="client_credentials", basic=True):
    data = {"grant_type": grant}
    if scope:
        data["scope"] = scope
    secret = secret or client["client_secret"]
    if basic:
        auth = base64.b64encode(f"{client['client_id']}:{secret}".encode()).decode()
        return call("POST", f"{GATEWAY}/api/auth/oauth/token", data=data,
                    headers={"Authorization": f"Basic {auth}"})
    data.update(client_id=client["client_id"], client_secret=secret)
    return call("POST", f"{GATEWAY}/api/auth/oauth/token", data=data)


def oauth_tests():
    users = json.load(open(STATE)) if os.path.exists(STATE) else admin_setup()
    code, body = call("POST", f"{GATEWAY}/api/auth/login",
                      json={"email": users["admin"]["email"], "password": "Test123456"})
    admin = body["token"]
    code, body = call("POST", f"{GATEWAY}/api/auth/login",
                      json={"email": users["customer"]["email"], "password": "Test123456"})
    customer = body["token"]

    print("== Enregistrement des clients (ADMIN) ==")
    clients = {}
    for name, scopes in [("accounting", ["payments:read"]),
                         ("inventory-system", ["inventory:read", "inventory:write"]),
                         ("supplier-acme", ["catalog:products:write"])]:
        code, body = call("POST", f"{GATEWAY}/api/auth/oauth/clients", admin,
                          json={"name": name, "scopes": scopes})
        check(f"enregistrement {name} {scopes}", 201, code, body)
        clients[name] = body
        print(f"         client_id={body['client_id']}  client_secret=<affiche une seule fois>")
    check("un CUSTOMER enregistre un client", 403,
          *call("POST", f"{GATEWAY}/api/auth/oauth/clients", customer, json={"name": "x", "scopes": ["payments:read"]}))
    check("scope inconnu", 400,
          *call("POST", f"{GATEWAY}/api/auth/oauth/clients", admin, json={"name": "x", "scopes": ["users:delete"]}))

    print("\n== Demande de token (POST /api/auth/oauth/token) ==")
    acc = clients["accounting"]
    code, body = token_request(acc)
    check("accounting, client_secret_basic", 200, code, body)
    tokens = {"accounting": body["access_token"]}
    print("         reponse :", {k: (v if k != "access_token" else "<JWT>") for k, v in body.items()})
    print("         claims  :", jwt.decode(body["access_token"], options={"verify_signature": False}))
    check("accounting, client_secret_post", 200, *token_request(acc, basic=False))
    check("mauvais secret", 401, *token_request(acc, secret="wrong"))
    check("scope non accorde (accounting demande inventory:write)", 400, *token_request(acc, scope="inventory:write"))
    check("grant_type=password", 400, *token_request(acc, grant="password"))
    code, body = token_request(clients["inventory-system"])
    check("inventory-system", 200, code, body)
    tokens["inventory"] = body["access_token"]
    code, body = token_request(clients["inventory-system"], scope="inventory:read")
    check("inventory-system, scope reduit a inventory:read", 200, code, body)
    tokens["inventory-read"] = body["access_token"]
    code, body = token_request(clients["supplier-acme"])
    check("supplier-acme", 200, code, body)
    tokens["supplier"] = body["access_token"]
    other_supplier = call("POST", f"{GATEWAY}/api/auth/oauth/clients", admin,
                          json={"name": "supplier-other", "scopes": ["catalog:products:write"]})[1]
    tokens["other-supplier"] = token_request(other_supplier)[1]["access_token"]

    print("\n== Q12 - Comptable (payments:read) ==")
    check("GET  /api/payments", 200, *call("GET", f"{GATEWAY}/api/payments", tokens["accounting"]))
    check("POST /api/payments/order/1/refund", 403, *call("POST", f"{GATEWAY}/api/payments/order/1/refund", tokens["accounting"]))
    check("GET  /api/stock", 403, *call("GET", f"{GATEWAY}/api/stock", tokens["accounting"]))
    check("GET  /api/orders", 403, *call("GET", f"{GATEWAY}/api/orders", tokens["accounting"]))
    check("GET  /api/auth/me (token d'application, pas un utilisateur)", 401, *call("GET", f"{GATEWAY}/api/auth/me", tokens["accounting"]))

    print("\n== Q12 - Systeme d'inventaire (inventory:read inventory:write) ==")
    check("GET  /api/stock", 200, *call("GET", f"{GATEWAY}/api/stock", tokens["inventory"]))
    check("PUT  /api/stock/1 {quantity: 12}", 200, *call("PUT", f"{GATEWAY}/api/stock/1", tokens["inventory"], json={"quantity": 12}))
    check("PUT  /api/stock/1 avec le token reduit a inventory:read", 403, *call("PUT", f"{GATEWAY}/api/stock/1", tokens["inventory-read"], json={"quantity": 0}))
    check("GET  /api/payments", 403, *call("GET", f"{GATEWAY}/api/payments", tokens["inventory"]))
    check("PATCH /api/products/1/price", 403, *call("PATCH", f"{GATEWAY}/api/products/1/price", tokens["inventory"], json={"price": 1}))

    print("\n== Q12 - Fournisseur (catalog:products:write, ses produits seulement) ==")
    code, product = call("POST", f"{GATEWAY}/api/products", tokens["supplier"], json={"name": "Ecran ACME", "price": 900})
    check("POST /api/products", 201, code, product)
    check(f"PUT  /api/products/{product['id']} (son produit)", 200,
          *call("PUT", f"{GATEWAY}/api/products/{product['id']}", tokens["supplier"], json={"name": "Ecran ACME 27", "price": 850}))
    check(f"PUT  /api/products/{product['id']} par un autre fournisseur", 403,
          *call("PUT", f"{GATEWAY}/api/products/{product['id']}", tokens["other-supplier"], json={"name": "x", "price": 1}))
    check("PUT  /api/products/1 (produit de la plateforme)", 403,
          *call("PUT", f"{GATEWAY}/api/products/1", tokens["supplier"], json={"name": "x", "price": 1}))
    check("GET  /api/payments", 403, *call("GET", f"{GATEWAY}/api/payments", tokens["supplier"]))

    print("\n== Sans passer par le Gateway ==")
    check("comptable : GET /api/payments (direct)", 200, *call("GET", f"{DIRECT}/api/payments", tokens["accounting"]))
    check("comptable : PUT /api/stock/1 (direct)", 403, *call("PUT", f"{DIRECT}/api/stock/1", tokens["accounting"], json={"quantity": 0}))
    check("sans token : GET /api/stock (direct)", 401, *call("GET", f"{DIRECT}/api/stock"))
    return summary()


if __name__ == "__main__":
    sys.exit({"jwt": jwt_tests, "mtls": mtls_tests, "oauth": oauth_tests}[sys.argv[1]]())
