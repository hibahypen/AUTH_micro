"""Saga orchestrateur : passage d'une commande (LAB 8 - Probleme 2).

Etapes (transactions locales des microservices) :
  1. VERIFY_USER     Auth      GET  /api/auth/me                (lecture, rien a compenser)
  2. CREATE_ORDER    Orders    POST /api/orders                 (commande + reservation du stock)
  3. PROCESS_PAYMENT Payments  POST /api/payments
  4. CREATE_SHIPMENT Shipping  POST /api/shipments

Compensations, executees dans l'ordre inverse si une etape echoue :
  CREATE_SHIPMENT -> PATCH /api/shipments/{id}/status  {"status": "CANCELLED"}
  PROCESS_PAYMENT -> POST  /api/payments/order/{orderId}/refund
  CREATE_ORDER    -> POST  /api/orders/{orderId}/cancel   (libere le stock)

L'etat de chaque saga et chaque action sont enregistres dans la base du
service, ce qui permet de suivre et de reprendre une saga.
"""
import json
import os
import time
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import List, Optional
from uuid import uuid4

import httpx
import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from confluent_kafka import Producer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("saga")

AUTH_URL = os.getenv("AUTH_URL", "http://localhost:8081")
ORDERS_URL = os.getenv("ORDERS_URL", "http://localhost:8084")
PAYMENTS_URL = os.getenv("PAYMENTS_URL", "http://localhost:8085")
SHIPPING_URL = os.getenv("SHIPPING_URL", "http://localhost:8086")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://saga:saga_pwd@localhost:5432/saga_db")
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
SAGA_TOPIC = os.getenv("SAGA_TOPIC", "order-saga-events")
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "10"))
COMPENSATION_RETRIES = int(os.getenv("COMPENSATION_RETRIES", "3"))

app = FastAPI(title="Order Saga Orchestrator", version="1.0.0")

producer = Producer({
    "bootstrap.servers": KAFKA_BOOTSTRAP_SERVERS,
    "client.id": "saga-orchestrator",
    "acks": "all",
    "enable.idempotence": True,
    "delivery.timeout.ms": 5000,
})


# ---------- Base de donnees du journal des sagas ----------

@contextmanager
def get_db():
    conn = psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=10)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(retries=30, delay=2):
    for attempt in range(1, retries + 1):
        try:
            with get_db() as db:
                db.execute("""
                    CREATE TABLE IF NOT EXISTS sagas (
                        id TEXT PRIMARY KEY,
                        user_id TEXT,
                        order_id TEXT,
                        status TEXT NOT NULL,
                        failed_step TEXT,
                        error TEXT,
                        created_at TIMESTAMPTZ NOT NULL,
                        updated_at TIMESTAMPTZ NOT NULL
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS saga_steps (
                        id SERIAL PRIMARY KEY,
                        saga_id TEXT NOT NULL REFERENCES sagas(id),
                        step TEXT NOT NULL,
                        action TEXT NOT NULL,
                        status TEXT NOT NULL,
                        detail TEXT,
                        at TIMESTAMPTZ NOT NULL
                    )
                """)
            return
        except psycopg.OperationalError as e:
            if attempt == retries:
                raise
            logger.info("PostgreSQL not ready (%s/%s): %s", attempt, retries, e)
            time.sleep(delay)


@app.on_event("startup")
def on_startup():
    init_db()


def now():
    return datetime.now(timezone.utc)


def save_saga(saga_id, **fields):
    fields["updated_at"] = now()
    cols = ", ".join(f"{k} = %s" for k in fields)
    with get_db() as db:
        db.execute(f"UPDATE sagas SET {cols} WHERE id = %s", (*fields.values(), saga_id))


def log_step(saga_id, step, action, status, detail=""):
    with get_db() as db:
        db.execute(
            "INSERT INTO saga_steps (saga_id, step, action, status, detail, at) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (saga_id, step, action, status, str(detail)[:500], now()),
        )
    logger.info("saga=%s %s %s -> %s %s", saga_id, action, step, status, detail)


def publish(event_type, data):
    event = {
        "event_id": str(uuid4()),
        "event_type": event_type,
        "event_version": 1,
        "source": "saga-orchestrator",
        "timestamp": now().isoformat(),
        "data": data,
    }
    try:
        producer.produce(SAGA_TOPIC, key=data.get("saga_id"), value=json.dumps(event))
        if producer.flush(6):
            logger.error("Kafka delivery not confirmed for %s", event_type)
    except Exception as e:
        logger.error("Kafka error: %s", e)


# ---------- Modeles ----------

class Item(BaseModel):
    productId: int
    quantity: int = Field(gt=0)


class Customer(BaseModel):
    name: str = Field(min_length=1)
    address: str = Field(min_length=1)
    city: str = Field(min_length=1)


class PlaceOrder(BaseModel):
    customer: Customer
    items: List[Item] = Field(min_length=1)
    paymentMethod: str = "CARD"


class StepFailed(Exception):
    def __init__(self, step, status_code, message):
        super().__init__(message)
        self.step = step
        self.status_code = status_code
        self.message = message


def error_message(resp):
    try:
        body = resp.json()
        return body.get("message") or body.get("detail") or json.dumps(body)
    except ValueError:
        return resp.text[:200]


# ---------- Etapes (transactions locales) ----------

def verify_user(client, token):
    try:
        r = client.get(f"{AUTH_URL}/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    except httpx.RequestError as e:
        raise StepFailed("VERIFY_USER", 503, f"Auth unreachable: {e}")
    if r.status_code != 200:
        raise StepFailed("VERIFY_USER", 401, error_message(r))
    return r.json()


def create_order(client, user_id, body):
    try:
        r = client.post(f"{ORDERS_URL}/api/orders", json={
            "userId": user_id,
            "customer": body.customer.model_dump(),
            "items": [i.model_dump() for i in body.items],
        })
    except httpx.RequestError as e:
        raise StepFailed("CREATE_ORDER", 503, f"Orders unreachable: {e}")
    if r.status_code != 201:
        raise StepFailed("CREATE_ORDER", r.status_code, error_message(r))
    return r.json()


def process_payment(client, order_id, method):
    try:
        r = client.post(f"{PAYMENTS_URL}/api/payments", json={"orderId": order_id, "method": method})
    except httpx.RequestError as e:
        raise StepFailed("PROCESS_PAYMENT", 503, f"Payments unreachable: {e}")
    if r.status_code != 201:
        raise StepFailed("PROCESS_PAYMENT", r.status_code, error_message(r))
    payment = r.json()
    if payment.get("status") != "SUCCESS":
        raise StepFailed("PROCESS_PAYMENT", 402, f"Payment {payment.get('status')}")
    return payment


def create_shipment(client, order_id, customer):
    try:
        r = client.post(f"{SHIPPING_URL}/api/shipments", json={
            "orderId": order_id,
            "address": customer.model_dump(),
        })
    except httpx.RequestError as e:
        raise StepFailed("CREATE_SHIPMENT", 503, f"Shipping unreachable: {e}")
    if r.status_code == 409:
        # Deja creee par le flux RabbitMQ declenche par Payments
        r = client.get(f"{SHIPPING_URL}/api/shipments/order/{order_id}")
        if r.status_code == 200:
            return r.json()
    if r.status_code not in (200, 201):
        raise StepFailed("CREATE_SHIPMENT", r.status_code, error_message(r))
    return r.json()


# ---------- Compensations ----------

def compensate_shipment(client, ctx):
    r = client.get(f"{SHIPPING_URL}/api/shipments/order/{ctx['order_id']}")
    if r.status_code == 404:
        return "no shipment"
    r.raise_for_status()
    shipment = r.json()
    if shipment.get("status") == "CANCELLED":
        return "already cancelled"
    r = client.patch(f"{SHIPPING_URL}/api/shipments/{shipment['id']}/status",
                     json={"status": "CANCELLED"})
    r.raise_for_status()
    return f"shipment {shipment['id']} cancelled"


def compensate_payment(client, ctx):
    r = client.post(f"{PAYMENTS_URL}/api/payments/order/{ctx['order_id']}/refund")
    if r.status_code == 404:
        return "nothing to refund"
    r.raise_for_status()
    return f"payment {r.json().get('id', '')} refunded"


def compensate_order(client, ctx):
    r = client.post(f"{ORDERS_URL}/api/orders/{ctx['order_id']}/cancel")
    if r.status_code == 409 and "CANCELLED" in r.text.upper():
        return "already cancelled"
    r.raise_for_status()
    return "order cancelled, stock released"


COMPENSATIONS = {
    "CREATE_SHIPMENT": compensate_shipment,
    "PROCESS_PAYMENT": compensate_payment,
    "CREATE_ORDER": compensate_order,
}


def run_compensations(client, saga_id, done, ctx):
    ok = True
    for step in reversed(done):
        action = COMPENSATIONS.get(step)
        if action is None:
            continue
        for attempt in range(1, COMPENSATION_RETRIES + 1):
            try:
                detail = action(client, ctx)
                log_step(saga_id, step, "COMPENSATE", "OK", detail)
                break
            except Exception as e:
                log_step(saga_id, step, "COMPENSATE", "FAILED", f"attempt {attempt}: {e}")
                if attempt == COMPENSATION_RETRIES:
                    ok = False
                else:
                    time.sleep(1)
    return ok


# ---------- Endpoints ----------

def saga_view(saga_id):
    with get_db() as db:
        saga = db.execute("SELECT * FROM sagas WHERE id = %s", (saga_id,)).fetchone()
        if saga is None:
            return None
        steps = db.execute(
            "SELECT step, action, status, detail, at FROM saga_steps WHERE saga_id = %s ORDER BY id",
            (saga_id,),
        ).fetchall()
    return {
        "sagaId": saga["id"],
        "status": saga["status"],
        "userId": saga["user_id"],
        "orderId": saga["order_id"],
        "failedStep": saga["failed_step"],
        "error": saga["error"],
        "createdAt": saga["created_at"].isoformat(),
        "updatedAt": saga["updated_at"].isoformat(),
        "steps": [{**s, "at": s["at"].isoformat()} for s in steps],
    }


@app.post("/api/sagas/place-order")
def place_order(body: PlaceOrder, authorization: Optional[str] = Header(default=None)):
    token = (authorization or "").removeprefix("Bearer ").strip()
    saga_id = f"saga-{uuid4().hex[:10]}"
    with get_db() as db:
        db.execute(
            "INSERT INTO sagas (id, status, created_at, updated_at) VALUES (%s, %s, %s, %s)",
            (saga_id, "STARTED", now(), now()),
        )

    done, ctx = [], {}
    with httpx.Client(timeout=HTTP_TIMEOUT) as client:
        try:
            user = verify_user(client, token)
            ctx["user_id"] = user["id"]
            save_saga(saga_id, user_id=user["id"])
            log_step(saga_id, "VERIFY_USER", "EXECUTE", "OK", user["id"])

            order = create_order(client, user["id"], body)
            ctx["order_id"] = order["id"]
            ctx["total"] = order.get("total")
            done.append("CREATE_ORDER")
            save_saga(saga_id, order_id=order["id"])
            log_step(saga_id, "CREATE_ORDER", "EXECUTE", "OK", f"{order['id']} total={order.get('total')}")

            payment = process_payment(client, order["id"], body.paymentMethod)
            done.append("PROCESS_PAYMENT")
            log_step(saga_id, "PROCESS_PAYMENT", "EXECUTE", "OK", payment.get("id"))

            shipment = create_shipment(client, order["id"], body.customer)
            done.append("CREATE_SHIPMENT")
            log_step(saga_id, "CREATE_SHIPMENT", "EXECUTE", "OK", shipment.get("id"))

        except StepFailed as failure:
            log_step(saga_id, failure.step, "EXECUTE", "FAILED", failure.message)
            save_saga(saga_id, status="COMPENSATING", failed_step=failure.step, error=failure.message)
            compensated = run_compensations(client, saga_id, done, ctx)
            final = "COMPENSATED" if compensated else "COMPENSATION_FAILED"
            if not done:
                final = "FAILED"
            save_saga(saga_id, status=final)
            publish("OrderSagaFailed", {
                "saga_id": saga_id, "order_id": ctx.get("order_id"), "user_id": ctx.get("user_id"),
                "total": ctx.get("total"), "failed_step": failure.step, "status": final,
            })
            return JSONResponse(status_code=failure.status_code if failure.status_code >= 400 else 409,
                                content=saga_view(saga_id))

    save_saga(saga_id, status="COMPLETED")
    publish("OrderSagaCompleted", {
        "saga_id": saga_id, "order_id": ctx["order_id"], "user_id": ctx["user_id"],
        "total": ctx.get("total"), "status": "COMPLETED",
    })
    return JSONResponse(status_code=201, content=saga_view(saga_id))


@app.get("/api/sagas/{saga_id}")
def get_saga(saga_id: str):
    view = saga_view(saga_id)
    if view is None:
        raise HTTPException(404, "Saga not found")
    return view


@app.get("/api/sagas")
def list_sagas():
    with get_db() as db:
        rows = db.execute("SELECT id FROM sagas ORDER BY created_at DESC LIMIT 100").fetchall()
    return [saga_view(r["id"]) for r in rows]


@app.get("/")
def home():
    return {"service": "Order Saga Orchestrator", "status": "running",
            "participants": {"auth": AUTH_URL, "orders": ORDERS_URL,
                             "payments": PAYMENTS_URL, "shipping": SHIPPING_URL}}
