from contextlib import asynccontextmanager
import time
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.routes import auth, agents, conversations, memories, tasks, skills, mcp, approvals, automations, health
from app.api.routes import tool_executions, audit, metrics, access_control
from app.core.database import dispose_database
from app.api.routes.metrics import HTTP_REQUESTS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    await dispose_database()

app = FastAPI(title=settings.app_name, version="2.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list,
    allow_credentials=True, allow_methods=["GET","POST","PUT","PATCH","DELETE","OPTIONS"],
    allow_headers=["Authorization","Content-Type","Idempotency-Key","Last-Event-ID"])

@app.middleware("http")
async def request_metrics(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    route_path = getattr(route, "path", request.url.path)
    HTTP_REQUESTS.labels(request.method, route_path, str(response.status_code)).inc()
    response.headers["X-Process-Time"] = f"{time.perf_counter()-started:.4f}"
    return response

for router in [auth.router, agents.router, conversations.router, memories.router,
    tasks.router, skills.router, mcp.router, approvals.router, automations.router,
    tool_executions.router, audit.router, metrics.router, access_control.router]:
    app.include_router(router, prefix="/api/v1")
app.include_router(health.router)
