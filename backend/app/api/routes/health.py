from fastapi import APIRouter, HTTPException
from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import settings
from app.core.database import engine

router = APIRouter(tags=["health"])


@router.get("/health")
async def health():
    """Check whether the API's required data services are reachable."""
    checks = {"database": "ok", "redis": "ok"}

    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        checks["database"] = "error"

    client = None
    try:
        client = Redis.from_url(settings.redis_url)
        await client.ping()
    except Exception:
        checks["redis"] = "error"
    finally:
        # Always release the Redis connection, including when ping fails.
        if client is not None:
            try:
                await client.aclose()
            except Exception:
                checks["redis"] = "error"

    healthy = all(status == "ok" for status in checks.values())
    return {
        "status": "healthy" if healthy else "degraded",
        "checks": checks,
    }


@router.get("/ready")
async def ready():
    """Return 503 until the database and Redis are both reachable."""
    result = await health()
    if result["status"] != "healthy":
        raise HTTPException(status_code=503, detail=result)
    return result
