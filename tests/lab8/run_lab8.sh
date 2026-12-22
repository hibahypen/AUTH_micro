#!/usr/bin/env bash
# LAB 8 - execution et validation (Git Bash, depuis la racine du depot)
#   bash tests/lab8/run_lab8.sh
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"; cd "$ROOT"
OUT="$ROOT/tests/lab8"; BODY="$(mktemp)"
# MSYS_NO_PATHCONV : Git Bash ne doit pas reecrire les chemins Linux passes aux conteneurs
DC="env MSYS_NO_PATHCONV=1 docker compose -f compose.lab8.yaml"
WROOT="$(cygpath -m "$ROOT" 2>/dev/null || echo "$ROOT")"
PY="${PY:-$ROOT/.venv/Scripts/python.exe}"
AUTH=http://localhost:8091; SAGA=http://localhost:8092; DASH=http://localhost:8093

step() { echo; echo "===== $* ====="; }
call() {
  local args=(-s --max-time 60 -o "$BODY" -w "%{http_code}" -X "$1" "$2")
  [ -n "$3" ] && args+=(-H "Content-Type: application/json" -d "$3")
  [ -n "$4" ] && args+=(-H "Authorization: Bearer $4")
  local code; code=$(curl "${args[@]}")
  echo "$code $(sed -E 's/"token":"[^"]+"/"token":"<JWT>"/' "$BODY")"
}
wait_http() { for _ in $(seq 1 90); do curl -s -o /dev/null "$1" && return 0; sleep 2; done; return 1; }
psql_auth() { $DC exec -T auth-db psql -U auth -d auth_db -tAc "$1"; }

# ---------- Probleme 1 ----------
{
step "Q6 - Image PostgreSQL et conteneur avec volume persistant"
docker pull postgres:16 2>&1 | tail -1
$DC up -d auth-db 2>&1 | tail -2
for _ in $(seq 1 30); do $DC exec -T auth-db pg_isready -U auth -d auth_db >/dev/null 2>&1 && break; sleep 2; done
$DC ps auth-db --format 'table {{.Service}}\t{{.Image}}\t{{.Status}}'
docker volume ls --format '{{.Name}}' | grep auth_pgdata
docker inspect "$($DC ps -q auth-db)" --format 'Montage : {{range .Mounts}}{{.Name}} -> {{.Destination}}{{end}}'

step "Q7 - Migration SQLite -> PostgreSQL (auth.db)"
$DC build auth-service 2>&1 | tail -1
echo "SQLite : $(env MSYS_NO_PATHCONV=1 docker run --rm -v "$WROOT/auth.db:/db/auth.db:ro" --entrypoint python hibahypen1/auth-service:2.0 -c "import sqlite3;c=sqlite3.connect('/db/auth.db');print(c.execute('select count(*) from users').fetchone()[0],'utilisateurs,',c.execute('select count(*) from revoked_tokens').fetchone()[0],'jeton(s) revoque(s)')")"
$DC --profile migration run --rm auth-migrate 2>&1 | grep -v "^ Container\|Creating\|Created\|Starting\|Started\|Waiting\|Healthy"
echo "Relance (idempotence) :"
$DC --profile migration run --rm auth-migrate 2>&1 | grep "PostgreSQL :"
echo "Contenu de la table users :"
psql_auth "SELECT id, name, email, role FROM users ORDER BY email"

step "Persistance : suppression puis recreation du conteneur auth-db"
$DC rm -sf auth-db >/dev/null 2>&1
$DC up -d auth-db >/dev/null 2>&1
for _ in $(seq 1 30); do $DC exec -T auth-db pg_isready -U auth -d auth_db >/dev/null 2>&1 && break; sleep 2; done
sleep 2
echo "Utilisateurs apres recreation : $(psql_auth 'SELECT COUNT(*) FROM users')"
} > "$OUT/01_postgresql_migration.log" 2>&1

{
step "Q8 - AUTH sur PostgreSQL : endpoints inchanges"
$DC up -d auth-service 2>&1 | tail -1
wait_http "$AUTH/"
echo "GET /                       -> $(call GET $AUTH/)"
echo "Login utilisateur migre     -> $(call POST $AUTH/api/auth/login '{"email":"testkafka01@example.com","password":"Test123456"}')"
EMAIL="lab8_$(date +%s)@example.com"
echo "POST register               -> $(call POST $AUTH/api/auth/register "{\"name\":\"Lab8 Test\",\"email\":\"$EMAIL\",\"password\":\"Test123456\"}")"
echo "POST register (doublon)     -> $(call POST $AUTH/api/auth/register "{\"name\":\"Lab8 Test\",\"email\":\"$EMAIL\",\"password\":\"Test123456\"}")"
TOKEN=$(curl -s -X POST $AUTH/api/auth/login -H "Content-Type: application/json" -d "{\"email\":\"$EMAIL\",\"password\":\"Test123456\"}" | sed -E 's/.*"token":"([^"]+)".*/\1/')
echo "POST login (mauvais mdp)    -> $(call POST $AUTH/api/auth/login "{\"email\":\"$EMAIL\",\"password\":\"Wrong12345\"}")"
echo "GET me                      -> $(call GET $AUTH/api/auth/me "" "$TOKEN")"
echo "POST logout                 -> $(call POST $AUTH/api/auth/logout "" "$TOKEN")"
echo "GET me (token revoque)      -> $(call GET $AUTH/api/auth/me "" "$TOKEN")"
echo "Lignes PostgreSQL : users=$(psql_auth 'SELECT COUNT(*) FROM users') revoked_tokens=$(psql_auth 'SELECT COUNT(*) FROM revoked_tokens')"
} > "$OUT/02_auth_endpoints.log" 2>&1

# ---------- Probleme 2 ----------
{
step "Q11 - Saga orchestree : demarrage"
$DC up -d --build saga-orchestrator test-orders test-payments test-shipping 2>&1 | tail -1
wait_http "$SAGA/"
EMAIL="saga_$(date +%s)@example.com"
call POST $AUTH/api/auth/register "{\"name\":\"Client Saga\",\"email\":\"$EMAIL\",\"password\":\"Test123456\"}" >/dev/null
TOKEN=$(curl -s -X POST $AUTH/api/auth/login -H "Content-Type: application/json" -d "{\"email\":\"$EMAIL\",\"password\":\"Test123456\"}" | sed -E 's/.*"token":"([^"]+)".*/\1/')
C='"customer":{"name":"Hiba Ouafi","address":"Bd Driss El Harti","city":"Casablanca"}'
saga() {
  echo; echo "--- $1"
  echo "Stock avant : $($DC exec -T test-orders python -c "import urllib.request;print(urllib.request.urlopen('http://localhost:8000/api/stock').read().decode())")"
  local code; code=$(curl -s --max-time 120 -o "$BODY" -w "%{http_code}" -X POST $SAGA/api/sagas/place-order -H "Content-Type: application/json" -H "Authorization: Bearer $3" -d "$2")
  echo "HTTP $code"
  "$PY" -c "
import json,sys
d=json.load(open(sys.argv[1]))
print('saga', d['sagaId'], '->', d['status'], '| etape en echec :', d.get('failedStep'))
for s in d['steps']: print('  ', s['action'].ljust(10), s['step'].ljust(16), s['status'].ljust(6), (s['detail'] or '')[:70])
" "$BODY"
  echo "Stock apres : $($DC exec -T test-orders python -c "import urllib.request;print(urllib.request.urlopen('http://localhost:8000/api/stock').read().decode())")"
}
saga "Scenario 1 : commande normale" "{$C,\"items\":[{\"productId\":1,\"quantity\":2}],\"paymentMethod\":\"CARD\"}" "$TOKEN"
saga "Scenario 2 : stock insuffisant (echec de la 1re transaction locale)" "{$C,\"items\":[{\"productId\":2,\"quantity\":9}],\"paymentMethod\":\"CARD\"}" "$TOKEN"
saga "Scenario 3 : paiement refuse" "{$C,\"items\":[{\"productId\":1,\"quantity\":1}],\"paymentMethod\":\"CARD_DECLINED\"}" "$TOKEN"
$DC stop test-shipping >/dev/null 2>&1
saga "Scenario 4 : Shipping indisponible apres paiement" "{$C,\"items\":[{\"productId\":1,\"quantity\":1}],\"paymentMethod\":\"CARD\"}" "$TOKEN"
$DC start test-shipping >/dev/null 2>&1
saga "Scenario 5 : jeton invalide" "{$C,\"items\":[{\"productId\":1,\"quantity\":1}],\"paymentMethod\":\"CARD\"}" "jeton-invalide"
step "Journal des sagas (saga_db)"
$DC exec -T saga-db psql -U saga -d saga_db -c "SELECT id, status, failed_step, order_id FROM sagas ORDER BY created_at"
} > "$OUT/03_saga.log" 2>&1

# ---------- Probleme 3 ----------
{
step "Q13 - Evenements publies par AUTH apres chaque ecriture"
$DC exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic auth-events --from-beginning --timeout-ms 8000 2>/dev/null | "$PY" -c "
import sys,json
for l in sys.stdin:
    e=json.loads(l); print(e['event_type'].ljust(15), json.dumps(e['data']))"
step "Evenements des sagas (order-saga-events)"
$DC exec -T kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic order-saga-events --from-beginning --timeout-ms 8000 2>/dev/null | "$PY" -c "
import sys,json
for l in sys.stdin:
    e=json.loads(l); d=e['data']; print(e['event_type'].ljust(19), d['saga_id'], d['status'], d.get('failed_step') or '')"
step "Evenements au format de Shipping et Catalog (services de l'equipe)"
T=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '%s\n' \
 "{\"eventId\":\"evt-sh-1\",\"eventType\":\"ShipmentCreated\",\"timestamp\":\"$T\",\"data\":{\"shipmentId\":\"ship-demo-1\",\"orderId\":\"order-demo-1\",\"city\":\"Casablanca\",\"status\":\"PREPARING\"}}" \
 "{\"eventId\":\"evt-sh-2\",\"eventType\":\"ShipmentStatusUpdated\",\"timestamp\":\"$T\",\"data\":{\"shipmentId\":\"ship-demo-1\",\"orderId\":\"order-demo-1\",\"city\":\"Casablanca\",\"status\":\"SHIPPED\"}}" \
 "{\"eventId\":\"evt-sh-3\",\"eventType\":\"ShipmentCreated\",\"timestamp\":\"$T\",\"data\":{\"shipmentId\":\"ship-demo-2\",\"orderId\":\"order-demo-2\",\"city\":\"Rabat\",\"status\":\"PREPARING\"}}" \
 | $DC exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server kafka:9092 --topic shipping-events
printf '%s\n' \
 "{\"eventId\":\"evt-pc-1\",\"eventType\":\"ProductConsulted\",\"source\":\"catalog\",\"productId\":1,\"timestamp\":\"$T\"}" \
 "{\"eventId\":\"evt-pc-2\",\"eventType\":\"ProductConsulted\",\"source\":\"catalog\",\"productId\":1,\"timestamp\":\"$T\"}" \
 "{\"eventId\":\"evt-pc-3\",\"eventType\":\"ProductConsulted\",\"source\":\"catalog\",\"productId\":2,\"timestamp\":\"$T\"}" \
 | $DC exec -T kafka /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server kafka:9092 --topic ecommerce.events
echo "3 evenements shipping-events et 3 evenements ecommerce.events publies"

step "Q14 - Service dashboard : Read Model + consommateur Kafka"
$DC up -d --build dashboard-service 2>&1 | tail -1
wait_http "$DASH/"
sleep 15
echo "GET /api/dashboard :"
curl -s $DASH/api/dashboard | "$PY" -m json.tool
step "Read Model (dashboard_db)"
$DC exec -T dashboard-db psql -U dashboard -d dashboard_db -c "SELECT 'users_view' AS table_name, COUNT(*) FROM users_view UNION ALL SELECT 'orders_view', COUNT(*) FROM orders_view UNION ALL SELECT 'shipments_view', COUNT(*) FROM shipments_view UNION ALL SELECT 'products_view', COUNT(*) FROM products_view UNION ALL SELECT 'processed_events', COUNT(*) FROM processed_events"

step "Mise a jour en continu : nouvelle inscription et nouvelle commande"
E2="dash_$(date +%s)@example.com"
call POST $AUTH/api/auth/register "{\"name\":\"Client Dashboard\",\"email\":\"$E2\",\"password\":\"Test123456\"}" >/dev/null
T2=$(curl -s -X POST $AUTH/api/auth/login -H "Content-Type: application/json" -d "{\"email\":\"$E2\",\"password\":\"Test123456\"}" | sed -E 's/.*"token":"([^"]+)".*/\1/')
curl -s -o /dev/null -X POST $SAGA/api/sagas/place-order -H "Content-Type: application/json" -H "Authorization: Bearer $T2" -d "{\"customer\":{\"name\":\"Client Dashboard\",\"address\":\"Rue 2\",\"city\":\"Rabat\"},\"items\":[{\"productId\":2,\"quantity\":1}],\"paymentMethod\":\"CARD\"}"
sleep 8
curl -s $DASH/api/dashboard | "$PY" -c "import sys,json;d=json.load(sys.stdin);print('users =', d['users']);print('orders =', d['orders'])"

step "Rejeu : redemarrage du dashboard (aucun double comptage)"
$DC restart dashboard-service >/dev/null 2>&1
wait_http "$DASH/"; sleep 8
curl -s $DASH/api/dashboard | "$PY" -c "import sys,json;d=json.load(sys.stdin);print('users =', d['users']);print('orders =', d['orders'])"
} > "$OUT/04_cqrs_dashboard.log" 2>&1

# ---------- Publication des images ----------
{
step "Images publiees sur Docker Hub"
for img in hibahypen1/auth-service:2.0 hibahypen1/order-saga-orchestrator:1.0 hibahypen1/dashboard-service:1.0; do
  docker push "$img" 2>&1 | grep -E "digest|denied|error" | sed "s#^#$img : #"
done
} > "$OUT/05_images.log" 2>&1
echo DONE > "$OUT/.done"
