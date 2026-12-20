from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, HttpUrl, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.dependencies import require_permissions, UserContext
from app.core.database import get_db
from app.models.integration import MCPServer
from app.mcp.security import validate_mcp_endpoint
from app.mcp.client import MCPHTTPClient
from app.mcp.policy import authorize_tool
import logging

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/mcp", tags=["mcp"])

class MCPServerCreate(BaseModel):
    server_name: str = Field(min_length=2, max_length=128)
    endpoint: HttpUrl
class MCPToolCall(BaseModel):
    tool_name: str
    arguments: dict = Field(default_factory=dict)

@router.post("/servers")
async def add_server(payload: MCPServerCreate, db: AsyncSession = Depends(get_db),
                     ctx: UserContext = Depends(require_permissions("mcp.register"))):
    try:
        endpoint = validate_mcp_endpoint(str(payload.endpoint))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    row = MCPServer(tenant_id=ctx.tenant_id, owner_user_id=ctx.user_id,
        server_name=payload.server_name, transport="streamable-http", endpoint=endpoint, status="registered")
    db.add(row); await db.commit(); await db.refresh(row)
    return {"id": row.id, "server_name": row.server_name, "status": row.status}

@router.get("/servers")
async def list_servers(db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("mcp.read"))):
    rows = await db.scalars(select(MCPServer).where(
        MCPServer.tenant_id == ctx.tenant_id, MCPServer.owner_user_id == ctx.user_id))
    return [{"id": x.id, "server_name": x.server_name, "endpoint": x.endpoint, "status": x.status}
            for x in rows]

@router.get("/servers/{server_id}/tools")
async def list_server_tools(server_id: int, db: AsyncSession = Depends(get_db),
                            ctx: UserContext = Depends(require_permissions("mcp.read"))):
    server = await db.scalar(select(MCPServer).where(
        MCPServer.id == server_id, MCPServer.tenant_id == ctx.tenant_id,
        MCPServer.owner_user_id == ctx.user_id))
    if not server: raise HTTPException(404, "MCP server not found")
    client = MCPHTTPClient()
    try:
        await client.connect(validate_mcp_endpoint(server.endpoint))
        tools = await client.list_tools()
        return [{"name": x.name, "description": x.description, "input_schema": x.inputSchema}
                for x in tools.tools]
    except Exception as exc:
        server.status = "error"; await db.commit()
        raise HTTPException(502, f"MCP server connection failed: {str(exc)[:200]}")
    finally:
        await client.close()

@router.post("/servers/{server_id}/tools/call")
async def call_server_tool(server_id: int, payload: MCPToolCall,
                           db: AsyncSession = Depends(get_db), ctx: UserContext = Depends(require_permissions("mcp.execute"))):
    server = await db.scalar(select(MCPServer).where(
        MCPServer.id == server_id, MCPServer.tenant_id == ctx.tenant_id,
        MCPServer.owner_user_id == ctx.user_id))
    if not server: raise HTTPException(404, "MCP server not found")
    # All remote side-effecting calls are approval-gated; this endpoint only permits read/list/search.
    if not any(x in payload.tool_name.lower() for x in ("list", "get", "search", "read", "query")):
        raise HTTPException(409, "远程写操作必须通过审批工作流执行")
    client = MCPHTTPClient()
    try:
        await client.connect(validate_mcp_endpoint(server.endpoint))
        result = await client.call_tool(payload.tool_name, payload.arguments)
        return {"is_error": result.isError, "content": [
            {"type": getattr(x, "type", "text"), "text": getattr(x, "text", "")}
            for x in result.content]}
    except Exception as exc:
        raise HTTPException(502, f"MCP tool call failed: {str(exc)[:200]}")
    finally:
        await client.close()
