"""Participants de test du LAB 9.

Reproduisent les endpoints sensibles d'Orders, Catalog, Payments et
Inventory, avec la validation locale du JWT (security/jwt_guard.py) telle
que chaque microservice de l'equipe doit l'integrer. Donnees en memoire.
"""
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from security.jwt_guard import current_claims, require_role, require_scope

app = FastAPI(title="LAB9 participants")

ORDERS = {}
PRODUCTS = {
    1: {"id": 1, "name": "Clavier", "price": 100.0, "supplierId": None},
    2: {"id": 2, "name": "Souris", "price": 50.0, "supplierId": None},
}
PAYMENTS = [
    {"id": 1, "orderId": 1, "amount": 200.0, "status": "SUCCESS"},
    {"id": 2, "orderId": 2, "amount": 50.0, "status": "REFUNDED"},
]
STOCK = {1: 5, 2: 2}


class OrderIn(BaseModel):
    productId: int
    quantity: int = Field(gt=0)


class PriceIn(BaseModel):
    price: float = Field(gt=0)


class ProductIn(BaseModel):
    name: str = Field(min_length=1)
    price: float = Field(gt=0)


class StockIn(BaseModel):
    quantity: int = Field(ge=0)


@app.get("/")
def home():
    return {"service": "lab9-participants", "status": "running"}


# ---------- Orders : un client ne voit que ses commandes ----------

@app.post("/api/orders", status_code=201)
def create_order(data: OrderIn, claims=Depends(require_role("CUSTOMER", "ADMIN"))):
    order_id = len(ORDERS) + 1
    ORDERS[order_id] = {"id": order_id, "userId": claims["sub"], **data.model_dump()}
    return ORDERS[order_id]


@app.get("/api/orders")
def list_orders(claims=Depends(require_role("CUSTOMER", "ADMIN"))):
    if claims["role"] == "ADMIN":
        return list(ORDERS.values())
    return [o for o in ORDERS.values() if o["userId"] == claims["sub"]]


@app.get("/api/orders/{order_id}")
def get_order(order_id: int, claims=Depends(require_role("CUSTOMER", "ADMIN"))):
    order = ORDERS.get(order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    if claims["role"] != "ADMIN" and order["userId"] != claims["sub"]:
        raise HTTPException(403, "Not your order")
    return order


# ---------- Catalog ----------

@app.get("/api/products")
def list_products():
    return list(PRODUCTS.values())


@app.patch("/api/products/{product_id}/price")
def change_price(product_id: int, data: PriceIn, claims=Depends(require_role("ADMIN"))):
    product = PRODUCTS.get(product_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    product["price"] = data.price
    return product


@app.post("/api/products", status_code=201)
def supplier_create(data: ProductIn, claims=Depends(require_scope("catalog:products:write"))):
    product_id = max(PRODUCTS) + 1
    PRODUCTS[product_id] = {"id": product_id, **data.model_dump(), "supplierId": claims["sub"]}
    return PRODUCTS[product_id]


@app.put("/api/products/{product_id}")
def supplier_update(product_id: int, data: ProductIn, claims=Depends(require_scope("catalog:products:write"))):
    product = PRODUCTS.get(product_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    # Un fournisseur ne modifie que ses propres produits
    if product["supplierId"] != claims["sub"]:
        raise HTTPException(403, "Product belongs to another supplier")
    product.update(data.model_dump())
    return product


# ---------- Payments ----------

@app.get("/api/payments")
def list_payments(claims=Depends(require_scope("payments:read", roles=("ADMIN",)))):
    return PAYMENTS


@app.post("/api/payments/order/{order_id}/refund")
def refund(order_id: int, claims=Depends(require_role("ADMIN"))):
    for payment in PAYMENTS:
        if payment["orderId"] == order_id:
            payment["status"] = "REFUNDED"
            return payment
    raise HTTPException(404, "Payment not found")


# ---------- Inventory ----------

@app.get("/api/stock")
def get_stock(claims=Depends(require_scope("inventory:read", roles=("ADMIN",)))):
    return STOCK


@app.put("/api/stock/{product_id}")
def set_stock(product_id: int, data: StockIn, claims=Depends(require_scope("inventory:write"))):
    if product_id not in STOCK:
        raise HTTPException(404, "Product not found")
    STOCK[product_id] = data.quantity
    return {"productId": product_id, "quantity": data.quantity}
