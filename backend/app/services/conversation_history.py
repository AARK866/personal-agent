"""Bounded and scope-filtered conversation history for all chat entry points."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.history_summary import MAX_HISTORY_MESSAGES
from app.models.agent import Message


async def load_conversation_history(
    db: AsyncSession, *, conversation_id: int, tenant_id: int, user_id: int,
) -> list[dict[str, str]]:
    rows = await db.scalars(
        select(Message)
        .where(
            Message.conversation_id == conversation_id,
            Message.tenant_id == tenant_id,
            Message.user_id == user_id,
            Message.role.in_(("user", "assistant")),
        )
        .order_by(Message.id.desc())
        .limit(MAX_HISTORY_MESSAGES)
    )
    return [{"role": m.role, "content": m.content} for m in reversed(list(rows))]
