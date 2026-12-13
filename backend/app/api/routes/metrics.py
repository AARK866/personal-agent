from fastapi import APIRouter, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest, Counter, Histogram
router = APIRouter(tags=["observability"])
HTTP_REQUESTS = Counter("personal_agent_http_requests_total", "HTTP requests", ["method", "path", "status"])
AGENT_RUNS = Counter("personal_agent_runs_total", "Agent executions", ["status"])
AGENT_LATENCY = Histogram("personal_agent_run_duration_seconds", "Agent execution latency")
@router.get("/metrics")
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
