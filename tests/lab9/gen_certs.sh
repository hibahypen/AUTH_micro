#!/usr/bin/env bash
# LAB 9 - Cles et certificats (dossier certs/, jamais versionne)
#  - jwt_private.pem : cle RSA de signature des JWT (AUTH uniquement)
#  - ca.crt/ca.key   : autorite de certification interne (racine de confiance)
#  - auth-service    : certificat serveur (SAN = nom DNS du service)
#  - api-gateway, orders-service : certificats clients (une identite par service)
#  - rogue-*         : CA et certificat client NON approuves (test Q10c)
set -euo pipefail
export MSYS_NO_PATHCONV=1
OUT="${1:-certs}"; mkdir -p "$OUT"; cd "$OUT"
[ -f ca.crt ] && { echo "certs deja generes dans $OUT"; exit 0; }

openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out jwt_private.pem 2>/dev/null

ca() { # nom, sujet
  openssl req -x509 -newkey rsa:2048 -nodes -days 365 -sha256 \
    -keyout "$1.key" -out "$1.crt" -subj "$2" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
}
leaf() { # nom, CN, usage, SAN, ca
  openssl req -newkey rsa:2048 -nodes -keyout "$1.key" -out "$1.csr" \
    -subj "/O=MSOA/CN=$2" 2>/dev/null
  printf "basicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=%s\nsubjectAltName=%s\n" "$3" "$4" > "$1.ext"
  openssl x509 -req -in "$1.csr" -CA "$5.crt" -CAkey "$5.key" -CAcreateserial \
    -days 90 -sha256 -extfile "$1.ext" -out "$1.crt" 2>/dev/null
  rm -f "$1.csr" "$1.ext"
}

ca ca "/O=MSOA/CN=MSOA Internal CA"
leaf auth-service   auth-service   serverAuth "DNS:auth-service,DNS:localhost,IP:127.0.0.1" ca
leaf api-gateway    api-gateway    clientAuth "DNS:api-gateway" ca
leaf orders-service orders-service clientAuth "DNS:orders-service" ca

ca rogue-ca "/O=Unknown/CN=Rogue CA"
leaf rogue-client   orders-service clientAuth "DNS:orders-service" rogue-ca

chmod 644 *.key *.pem   # lisibles par l'utilisateur non-root des conteneurs
for c in auth-service api-gateway orders-service rogue-client; do
  echo "$c : $(openssl x509 -in $c.crt -noout -subject -issuer | tr '\n' ' ')"
done
