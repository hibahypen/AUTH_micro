"""Tableau de bord centralise (LAB 8 - Probleme 3, CQRS).

Cote ecriture : chaque microservice garde sa propre base et publie un
evenement Kafka apres chaque ecriture reussie.
Cote lecture : ce service consomme ces evenements et tient a jour sa
propre base (Read Model), interrogee par GET /api/dashboard. Aucune
requete n'est envoyee aux bases des autres microservices.

Topics et evenements consommes :
  auth-events        UserRegistered, UserLoggedIn, UserLoggedOut         (Auth)
  order-saga-events  OrderSagaCompleted, OrderSagaFailed                  (Saga)
  shipping-events    ShipmentCreated, ShipmentStatusUpdated, ShipmentCancelled (Shipping)
  ecommerce.events   ProductConsulted                                     (Catalog)
"""
import json
import os
import threading
import time
import logging
from contextlib import contextmanager
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI
from confluent_kafka import Consumer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("dashboard")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://dashboard:dashboard_pwd@localhost:5432/dashboard_db")
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
TOPICS = os.getenv("KAFKA_TOPICS", "auth-events,order-saga-events,shipping-events,ecommerce.events").split(",")
GROUP_ID = os.getenv("KAFKA_GROUP_ID", "dashboard-read-model")

app = FastAPI(title="Dashboard Service (CQRS Read Model)", version="1.0.0")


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


SCHEMA = [
    """CREATE TABLE IF NOT EXISTS processed_events (
           event_id TEXT PRIMARY KEY,
           processed_at TIMESTAMPTZ NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS users_view (
           user_id TEXT PRIMARY KEY,
           role TEXT,
           registered_at TIMESTAMPTZ,
           last_login_at TIMESTAMPTZ,
           logins INTEGER NOT NULL DEFAULT 0,
           open_sessions INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS orders_view (
           saga_id TEXT PRIMARY KEY,
           order_id TEXT,
           user_id TEXT,
           total NUMERIC(12, 2),
           status TEXT NOT NULL,
           failed_step TEXT,
           updated_at TIMESTAMPTZ NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS shipments_view (
           shipment_id TEXT PRIMARY KEY,
           order_id TEXT,
           city TEXT,
           status TEXT NOT NULL,
           updated_at TIMESTAMPTZ NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS products_view (
           product_id TEXT PRIMARY KEY,
           consultations INTEGER NOT NULL DEFAULT 0,
           last_consulted_at TIMESTAMPTZ)""",
]


def init_db(retries=30, delay=2):
    for attempt in range(1, retries + 1):
        try:
            with get_db() as db:
                for statement in SCHEMA:
                    db.execute(statement)
            return
        except psycopg.OperationalError as e:
            if attempt == retries:
                raise
            logger.info("PostgreSQL not ready (%s/%s): %s", attempt, retries, e)
            time.sleep(delay)


def parse_ts(value):
    if not value:
        return datetime.now(timezone.utc)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def apply_event(db, event):
    """Met a jour le Read Model pour un evenement. Retourne False s'il etait deja traite."""
    event_id = event.get("event_id") or event.get("eventId")
    event_type = event.get("event_type") or event.get("eventType")
    data = event.get("data") or {}
    ts = parse_ts(event.get("timestamp"))

    # Idempotence : Kafka garantit "au moins une fois", un evenement peut revenir
    if event_id:
        cur = db.execute(
            "INSERT INTO processed_events VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (event_id, datetime.now(timezone.utc)),
        )
        if cur.rowcount == 0:
            return False

    if event_type == "UserRegistered":
        db.execute(
            """INSERT INTO users_view (user_id, role, registered_at) VALUES (%s, %s, %s)
               ON CONFLICT (user_id) DO UPDATE SET role = EXCLUDED.role,
               registered_at = COALESCE(users_view.registered_at, EXCLUDED.registered_at)""",
            (data["user_id"], data.get("role", "CUSTOMER"), ts),
        )
    elif event_type == "UserLoggedIn":
        db.execute(
            """INSERT INTO users_view (user_id, last_login_at, logins, open_sessions)
               VALUES (%s, %s, 1, 1)
               ON CONFLICT (user_id) DO UPDATE SET last_login_at = EXCLUDED.last_login_at,
               logins = users_view.logins + 1, open_sessions = users_view.open_sessions + 1""",
            (data["user_id"], ts),
        )
    elif event_type == "UserLoggedOut":
        db.execute(
            "UPDATE users_view SET open_sessions = GREATEST(open_sessions - 1, 0) WHERE user_id = %s",
            (data["user_id"],),
        )
    elif event_type in ("OrderSagaCompleted", "OrderSagaFailed"):
        db.execute(
            """INSERT INTO orders_view (saga_id, order_id, user_id, total, status, failed_step, updated_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (saga_id) DO UPDATE SET status = EXCLUDED.status,
               failed_step = EXCLUDED.failed_step, updated_at = EXCLUDED.updated_at""",
            (data["saga_id"], data.get("order_id"), data.get("user_id"), data.get("total"),
             data.get("status"), data.get("failed_step"), ts),
        )
    elif event_type in ("ShipmentCreated", "ShipmentStatusUpdated", "ShipmentCancelled"):
        db.execute(
            """INSERT INTO shipments_view (shipment_id, order_id, city, status, updated_at)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (shipment_id) DO UPDATE SET status = EXCLUDED.status,
               updated_at = EXCLUDED.updated_at""",
            (data["shipmentId"], data.get("orderId"), data.get("city"), data.get("status"), ts),
        )
    elif event_type == "ProductConsulted":
        product_id = str(event.get("productId") or data.get("productId"))
        db.execute(
            """INSERT INTO products_view (product_id, consultations, last_consulted_at)
               VALUES (%s, 1, %s)
               ON CONFLICT (product_id) DO UPDATE SET
               consultations = products_view.consultations + 1, last_consulted_at = EXCLUDED.last_consulted_at""",
            (product_id, ts),
        )
    else:
        logger.info("Ignored event type %s", event_type)
    return True


def consume_forever():
    consumer = Consumer({
        "bootstrap.servers": KAFKA_BOOTSTRAP_SERVERS,
        "group.id": GROUP_ID,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
    })
    consumer.subscribe(TOPICS)
    logger.info("Read Model consumer started on %s", TOPICS)
    while True:
        msg = consumer.poll(1.0)
        if msg is None:
            continue
        if msg.error():
            logger.warning("Kafka: %s", msg.error())
            continue
        try:
            event = json.loads(msg.value())
            with get_db() as db:
                applied = apply_event(db, event)
            logger.info("%s %s from %s", "Applied" if applied else "Duplicate",
                        event.get("event_type") or event.get("eventType"), msg.topic())
        except Exception as e:
            logger.error("Cannot apply event from %s: %s", msg.topic(), e)
        # Offset enregistre apres la mise a jour du Read Model
        consumer.commit(message=msg, asynchronous=False)


@app.on_event("startup")
def on_startup():
    init_db()
    threading.Thread(target=consume_forever, daemon=True).start()


@app.get("/api/dashboard")
def dashboard():
    with get_db() as db:
        users = db.execute(
            """SELECT COUNT(*) FILTER (WHERE registered_at IS NOT NULL) AS registered,
                      COALESCE(SUM(logins), 0) AS logins,
                      COALESCE(SUM(open_sessions), 0) AS open_sessions
               FROM users_view"""
        ).fetchone()
        orders = db.execute(
            """SELECT COUNT(*) AS total,
                      COUNT(*) FILTER (WHERE status = 'COMPLETED') AS completed,
                      COUNT(*) FILTER (WHERE status IN ('COMPENSATED', 'COMPENSATION_FAILED')) AS compensated,
                      COUNT(*) FILTER (WHERE status = 'FAILED') AS failed,
                      COALESCE(SUM(total) FILTER (WHERE status = 'COMPLETED'), 0) AS revenue
               FROM orders_view"""
        ).fetchone()
        shipments = db.execute(
            "SELECT status, COUNT(*) AS n FROM shipments_view GROUP BY status ORDER BY status"
        ).fetchall()
        products = db.execute(
            "SELECT product_id, consultations FROM products_view ORDER BY consultations DESC LIMIT 5"
        ).fetchall()
        last = db.execute("SELECT MAX(processed_at) AS at FROM processed_events").fetchone()

    return {
        "users": {
            "registered": users["registered"],
            "logins": int(users["logins"]),
            "openSessions": int(users["open_sessions"]),
        },
        "orders": {
            "total": orders["total"],
            "completed": orders["completed"],
            "compensated": orders["compensated"],
            "failed": orders["failed"],
            "revenue": float(orders["revenue"]),
        },
        "shipments": {
            "total": sum(r["n"] for r in shipments),
            "byStatus": {r["status"]: r["n"] for r in shipments},
        },
        "topProducts": [
            {"productId": r["product_id"], "consultations": r["consultations"]} for r in products
        ],
        "lastEventAt": last["at"].isoformat() if last["at"] else None,
    }


@app.get("/")
def home():
    return {"service": "Dashboard Service", "status": "running", "topics": TOPICS}
