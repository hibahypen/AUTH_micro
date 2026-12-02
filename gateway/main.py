from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import Response
from fastapi.middleware.cors import CORSMiddleware
import httpx

app = FastAPI(
    title="E-Commerce API Gateway",
    version="1.0.0"
)

# ======================================
# 1. CONFIGURATION CORS
# ======================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:5174"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"]
)

# ======================================
# 2. ROUTAGE STATIQUE
# ======================================

SERVICES = {
    "auth": "http://localhost:8087",
    "catalog": "http://localhost:8082"
}

# ======================================
# 3. TEST DU GATEWAY
# ======================================

@app.get("/")
def home():
    return {
        "service": "API Gateway",
        "status": "running",
        "routing": "static"
    }

# ======================================
# 4. REVERSE PROXY
# ======================================

@app.api_route(
    "/api/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"]
)
async def proxy(request: Request, path: str):

    service_name = path.split("/")[0]

    service_address = SERVICES.get(service_name)

    if service_address is None:
        raise HTTPException(
            status_code=404,
            detail="Unknown microservice"
        )

    target_url = f"{service_address}/api/{path}"

    excluded_headers = {
        "host", "content-length", "connection",
        "transfer-encoding", "keep-alive",
        "upgrade", "te", "trailer",
        "proxy-authorization", "proxy-authenticate"
    }

    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in excluded_headers
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:

            response = await client.request(
                method=request.method,
                url=target_url,
                params=request.query_params.multi_items(),
                headers=headers,
                content=await request.body()
            )

        response_headers = {
            key: value
            for key, value in response.headers.items()
            if key.lower() not in excluded_headers
            and key.lower() != "content-encoding"
        }

        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=503,
            detail="Microservice unavailable"
        )