"""Lancement d'AUTH.

Sans AUTH_TLS_CERT_FILE : HTTP simple sur le port 8081.
Avec AUTH_TLS_CERT_FILE : HTTPS sur le port 8443 avec authentification
mutuelle (mTLS). Le client doit presenter un certificat signe par
l'autorite interne (AUTH_TLS_CA_FILE), sinon la connexion TLS est refusee
avant meme d'atteindre l'application.
"""
import os
import ssl

import uvicorn

options = {}
cert = os.getenv("AUTH_TLS_CERT_FILE")

if cert:
    options = {
        "ssl_certfile": cert,
        "ssl_keyfile": os.environ["AUTH_TLS_KEY_FILE"],
        "ssl_ca_certs": os.environ["AUTH_TLS_CA_FILE"],
        "ssl_cert_reqs": ssl.CERT_REQUIRED
    }

port = int(os.getenv("PORT", "8443" if cert else "8081"))

uvicorn.run("main:app", host="0.0.0.0", port=port, **options)
