"""Participants de test du Saga (LAB 8 - Probleme 2).

Reproduisent les contrats REST des services Orders, Payments et Shipping de
l'equipe (memes routes, memes corps JSON, memes codes HTTP) pour tester
l'orchestrateur sans deployer toute la plateforme. Un meme code sert les
trois services ; chaque conteneur ne recoit que les appels de son role.
"""
import os
import uuid

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

ORDERS_URL = os.getenv("ORDERS_URL", "http://localhost:8084")

app = FastAPI(title="Saga test participants")


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    return JSONResponse(status_code=exc.status_code, content={"error": "error", "message": exc.detail})


# ---------- Orders (stock gere localement, comme la reservation Inventory) ----------
PRODUCTS = {1: {"name": "Clavier", "price": 100.0}, 2: {"name": "Souris", "price": 50.0}}
STOCK = {1: 5, 2: 2}
ORDERS = {}


@app.get("/api/stock")
def stock():
    return STOCK


@app.post("/api/orders", status_code=201)
def create_order(body: dict):
    items = body.get("items") or []
    for it in items:
        if it["productId"] not in PRODUCTS:
            raise HTTPException(404, "Product not found")
        if STOCK[it["productId"]] < it["quantity"]:
            raise HTTPException(409, "Insufficient stock")
    for it in items:
        STOCK[it["productId"]] -= it["quantity"]
    order_id = f"order-{uuid.uuid4().hex[:8]}"
    ORDERS[order_id] = {
        "id": order_id, "userId": body["userId"], "customer": body["customer"],
        "items": items, "status": "PENDING_PAYMENT",
        "total": sum(PRODUCTS[i["productId"]]["price"] * i["quantity"] for i in items),
    }
    return ORDERS[order_id]


@app.get("/api/orders/{order_id}")
def get_order(order_id: str):
    if order_id not in ORDERS:
        raise HTTPException(404, "Order not found")
    return ORDERS[order_id]


class Status(BaseModel):
    status: str


@app.patch("/api/orders/{order_id}/status")
def set_status(order_id: str, body: Status):
    order = get_order(order_id)
    order["status"] = body.status.upper()
    return order


@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str):
    order = get_order(order_id)
    if order["status"] == "CANCELLED":
        raise HTTPException(409, "Order in status CANCELLED cannot be cancelled")
    for it in order["items"]:
        STOCK[it["productId"]] += it["quantity"]
    order["status"] = "CANCELLED"
    return order


# ---------- Payments ----------
PAYMENTS = {}


@app.post("/api/payments", status_code=201)
def create_payment(body: dict):
    order = httpx.get(f"{ORDERS_URL}/api/orders/{body['orderId']}", timeout=5)
    if order.status_code != 200:
        raise HTTPException(404, "Order not found")
    status = "FAILED" if body.get("method") == "CARD_DECLINED" else "SUCCESS"
    payment = {"id": f"pay-{uuid.uuid4().hex[:12]}", "orderId": body["orderId"],
               "amount": order.json()["total"], "method": body.get("method"), "status": status}
    PAYMENTS[body["orderId"]] = payment
    if status == "SUCCESS":
        httpx.patch(f"{ORDERS_URL}/api/orders/{body['orderId']}/status", json={"status": "PAID"}, timeout=5)
    return payment


@app.post("/api/payments/order/{order_id}/refund")
def refund(order_id: str):
    payment = PAYMENTS.get(order_id)
    if not payment or payment["status"] != "SUCCESS":
        raise HTTPException(404, f"No successful payment to refund for order {order_id}")
    payment["status"] = "REFUNDED"
    return payment


@app.get("/api/payments/order/{order_id}")
def get_payment(order_id: str):
    if order_id not in PAYMENTS:
        raise HTTPException(404, "Payment not found")
    return PAYMENTS[order_id]


# ---------- Shipping ----------
SHIPMENTS = {}


@app.post("/api/shipments", status_code=201)
def create_shipment(body: dict):
    if body["orderId"] in SHIPMENTS:
        raise HTTPException(409, "Shipment already exists for this order")
    shipment = {"id": f"ship-{uuid.uuid4().hex[:8]}", "orderId": body["orderId"],
                **body["address"], "trackingNumber": uuid.uuid4().hex[:10].upper(),
                "status": "PREPARING"}
    SHIPMENTS[body["orderId"]] = shipment
    return shipment


@app.get("/api/shipments/order/{order_id}")
def get_shipment(order_id: str):
    if order_id not in SHIPMENTS:
        raise HTTPException(404, "Shipment not found")
    return SHIPMENTS[order_id]


@app.patch("/api/shipments/{shipment_id}/status")
def ship_status(shipment_id: str, body: Status):
    for s in SHIPMENTS.values():
        if s["id"] == shipment_id:
            s["status"] = body.status.upper()
            return s
    raise HTTPException(404, "Shipment not found")
