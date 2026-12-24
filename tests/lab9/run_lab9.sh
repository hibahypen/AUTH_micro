#!/usr/bin/env bash
# LAB 9 - Problemes 2, 3 et 4 (Docker Compose), sous Git Bash.
LAB="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$LAB/../.." && pwd)"; cd "$ROOT"
DC="env MSYS_NO_PATHCONV=1 docker compose -f compose.lab9.yaml"
PY="$ROOT/.venv/Scripts/python.exe"; [ -x "$PY" ] || PY=python3
WROOT="$(cygpath -m "$ROOT" 2>/dev/null || echo "$ROOT")"
export CERTS="$WROOT/certs" GATEWAY=http://localhost:8095 DIRECT=http://localhost:8096 \
       AUTH_TLS=https://localhost:8443 DATABASE_URL=postgresql://auth:auth_pwd@localhost:5433/auth_db
step() { echo; echo "===== $* ====="; }

[ -f certs/ca.crt ] || bash "$LAB/gen_certs.sh" certs
"$PY" -m pip install -q httpx==0.29.0 "PyJWT[crypto]==2.15.1" cryptography==51.0.1 "psycopg[binary]==3.3.10" >/dev/null 2>&1

{
step "docker compose -f compose.lab9.yaml up -d --build"
$DC up -d --build 2>&1 | grep -vE "^#|^ *[0-9.]+s|transferring|DONE|CACHED|naming|exporting|writing" | tail -15
# Pret quand le Gateway joint AUTH en mTLS (401 = identifiants inconnus)
for i in $(seq 1 60); do
  CODE=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
    -d '{"email":"nobody@example.com","password":"x"}' localhost:8095/api/auth/login)
  [ "$CODE" = 401 ] && break
  sleep 3
done
echo "Gateway -> AUTH : HTTP $CODE"
$DC ps --format "table {{.Service}}\t{{.State}}\t{{.Ports}}" 2>&1
} > "$LAB/20_stack.log"

{ echo "Probleme 2 - JWT (Q5 et Q7)"; "$PY" "$LAB/security_tests.py" jwt 2>&1; } > "$LAB/21_jwt.log"

{
echo "Probleme 3 - mTLS entre le Gateway (client) et AUTH (serveur), Q10"
step "Depuis le reseau des conteneurs (curl)"
NET=msoa-lab9_default
C="env MSYS_NO_PATHCONV=1 docker run --rm --network $NET -v $WROOT/certs:/c:ro curlimages/curl:8.11.1 -sS --max-time 10 --cacert /c/ca.crt"
echo "a. certificat valide (api-gateway)"
$C --cert /c/api-gateway.crt --key /c/api-gateway.key https://auth-service:8443/ 2>&1; echo " [exit $?]"
echo "b. aucun certificat"
$C https://auth-service:8443/ 2>&1; echo " [exit $?]"
echo "c. certificat non approuve (Rogue CA)"
$C --cert /c/rogue-client.crt --key /c/rogue-client.key https://auth-service:8443/ 2>&1; echo " [exit $?]"
echo "HTTP en clair vers le port mTLS"
env MSYS_NO_PATHCONV=1 docker run --rm --network $NET curlimages/curl:8.11.1 -sS --max-time 10 http://auth-service:8443/ 2>&1; echo " [exit $?]"
step "Depuis la machine hote (Python ssl)"
"$PY" "$LAB/security_tests.py" mtls 2>&1
step "Le Gateway et les services obtiennent la cle publique via mTLS"
$DC logs auth-service 2>&1 | grep "jwks.json" | tail -3
} > "$LAB/22_mtls.log"

{ echo "Probleme 4 - OAuth 2.0 client credentials (Q12)"; "$PY" "$LAB/security_tests.py" oauth 2>&1; } > "$LAB/23_oauth.log"

rm -f "$LAB/.state.json"; echo done > "$LAB/.done2"
