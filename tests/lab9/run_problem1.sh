#!/usr/bin/env bash
# LAB 9 - Probleme 1 : HPA d'AUTH, charge normale puis vente flash.
# Prerequis : Docker, kubectl, kind, certs/ (gen_certs.sh), docker login.
export MSYS_NO_PATHCONV=1
LAB="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$LAB/../.." && pwd)"; cd "$ROOT"
step() { echo; echo "===== $* ====="; }
run()  { echo "\$ $*"; "$@" 2>&1; }
IMAGE=hibahypen1/auth-service:3.0
KIND="${KIND:-kind}"

# --------- cluster local (kind, un noeud) ---------
{
step "Cluster kind msoa-lab9"
"$KIND" get clusters 2>/dev/null | tr -d "\r" | grep -qx msoa-lab9 || run "$KIND" create cluster --name msoa-lab9 --wait 180s
run kubectl config use-context kind-msoa-lab9
run kubectl get nodes -o wide
} > "$LAB/09_cluster.log"

# --------- metrics-server (source des metriques CPU de l'HPA) ---------
{
step "metrics-server"
run kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
# kubelet de kind : certificat auto-signe
kubectl -n kube-system patch deployment metrics-server --type=json -p \
 '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]' 2>&1
run kubectl -n kube-system rollout status deployment/metrics-server --timeout=300s
for i in $(seq 1 30); do kubectl top nodes >/dev/null 2>&1 && break; sleep 10; done
run kubectl top nodes
} > "$LAB/10_metrics_server.log"

# --------- image et deploiement ---------
{
step "Image $IMAGE"
run docker build -t $IMAGE .
run docker push $IMAGE
step "Secrets (hors depot)"
kubectl create secret generic auth-jwt-key --from-file=jwt_private.pem=certs/jwt_private.pem \
  --dry-run=client -o yaml | kubectl apply -f - 2>&1
kubectl get secret auth-db >/dev/null 2>&1 || \
  kubectl create secret generic auth-db --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)" 2>&1
step "kubectl apply"
run kubectl apply -f k8s/postgres.yaml
run kubectl rollout status deployment/auth-db --timeout=300s
run kubectl apply -f k8s/deployment.yaml -f k8s/service.yaml
run kubectl rollout status deployment/auth-service --timeout=300s
run kubectl apply -f k8s/load-generator.yaml
run kubectl rollout status deployment/load-generator --timeout=300s
run kubectl get deploy,pods,svc -o wide
} > "$LAB/11_apply.log"

set_rate() {
  kubectl set env deployment/load-generator RATE="$1" >/dev/null
  kubectl rollout status deployment/load-generator --timeout=180s >/dev/null
}
pods_cpu() { kubectl top pods -l app=auth-service --no-headers 2>/dev/null | awk '{gsub("m","",$2); s+=$2; n++} END {print s+0, n+0}'; }

# --------- calibration : cout CPU d'un login ---------
[ -n "$SKIP_CALIBRATION" ] && [ -f "$LAB/.rates" ] || {
step "Calibration (3 replicas, sans HPA, 1.5 login/s)"
kubectl delete hpa auth-service --ignore-not-found 2>&1
kubectl scale deployment auth-service --replicas=3 >/dev/null
kubectl rollout status deployment/auth-service --timeout=180s >/dev/null
set_rate 1.5
sleep 100
TOTAL=0
for i in 1 2 3; do
  read s n < <(pods_cpu); echo "mesure $i : $s m au total sur $n Pods"; TOTAL=$((TOTAL + s)); sleep 20
done
COST=$(awk -v t=$TOTAL 'BEGIN {printf "%.4f", t/3/1000/1.5}')
RATE_REG=$(awk -v c=$COST 'BEGIN {printf "%.2f", 3*0.040/c}')
RATE_FLASH=$(awk -v c=$COST 'BEGIN {printf "%.2f", 3*0.180/c}')
echo "cout CPU d'un login = $COST s"
echo "heures normales : 3 x 40m  = 120m -> $RATE_REG login/s"
echo "vente flash     : 3 x 180m = 540m -> $RATE_FLASH login/s"
echo "$RATE_REG $RATE_FLASH" > "$LAB/.rates"
set_rate 0
} > "$LAB/12_calibration.log"
read RATE_REG RATE_FLASH < "$LAB/.rates"

observe() { # duree en secondes
  local end=$(( $(date +%s) + $1 ))
  while [ "$(date +%s)" -lt "$end" ]; do
    echo "--- $(date +%H:%M:%S)"
    kubectl get hpa auth-service --no-headers 2>&1
    kubectl top pods -l app=auth-service --no-headers 2>&1
    sleep 20
  done
}
measure() { # 3 mesures espacees de 15 s -> consommation moyenne par Pod (m)
  local total=0 s n
  for i in 1 2 3; do
    read s n < <(pods_cpu); [ "${n:-0}" -gt 0 ] || n=1
    echo "  mesure $i : $s m sur $n Pods" >&2
    total=$((total + s / n)); sleep 15
  done
  echo $((total / 3))
}
scenario() { # titre, debit initial, consommation visee par Pod (m), log
  {
  step "$1 : objectif $3m par Pod avec 3 replicas"
  kubectl delete hpa auth-service --ignore-not-found 2>&1
  kubectl scale deployment load-generator --replicas=1 >/dev/null
  set_rate 0
  kubectl scale deployment auth-service --replicas=3 >/dev/null
  kubectl rollout status deployment/auth-service --timeout=180s >/dev/null
  sleep 90                      # metriques sans charge residuelle
  local rate=$2
  set_rate "$rate"; sleep 75    # la fenetre de metrics-server reflete la nouvelle charge
  echo "Debit $rate login/s :"
  local per_pod
  per_pod=$(measure)
  # Ajustement unique si l'ecart depasse 15 % (cout d'un login variable selon la charge)
  if awk -v m=$per_pod -v t=$3 'BEGIN {exit !(m < t*0.85 || m > t*1.15)}'; then
    rate=$(awk -v r=$rate -v m=$per_pod -v t=$3 'BEGIN {printf "%.2f", r*t/m}')
    echo "  ecart a l'objectif : debit corrige a $rate login/s"
    set_rate "$rate"; sleep 75
    per_pod=$(measure)
  fi
  awk -v m=$per_pod 'BEGIN {printf "Utilisation mesuree avant l\047HPA (Q1b) : %d m par Pod = %.0f %% de la requete (200m)\n", m, m/2}'
  run kubectl apply -f k8s/hpa.yaml
  echo "\$ kubectl get hpa / kubectl top pods (toutes les 20 s)"
  observe 360
  step "Etat final"
  run kubectl get hpa auth-service
  run kubectl get deployment auth-service
  run kubectl top pods -l app=auth-service
  kubectl describe hpa auth-service 2>&1 | sed -n '/Events:/,$p'
  set_rate 0
  } > "$LAB/$4" 2>&1
}
scenario "Q3 - Heures normales" "$RATE_REG" 40 13_regular_hours.log
scenario "Q3 - Vente flash" "$RATE_FLASH" 180 14_flash_sale.log
kubectl scale deployment load-generator --replicas=0 >/dev/null 2>&1
echo done > "$LAB/.done1"
