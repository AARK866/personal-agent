"""Persistence boundary for user inputs and successfully completed replies."""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.events import ExecutionResult
from app.models.agent import Conversation, Message


async def save_user_message(db: AsyncSession, conv: Conversation, content: str) -> int:
    message = Message(
        tenant_id=conv.tenant_id, user_id=conv.user_id, conversation_id=conv.id,
        role="user", content=content,
    )
    db.add(message)
    if conv.title == "新对话":
        conv.title = content[:40]
    conv.updated_at = datetime.now(timezone.utc)
    await db.flush()
    message_id = message.id
    await db.commit()
    return message_id


async def save_assistant_message(
    db: AsyncSession, *, tenant_id: int, user_id: int, conversation_id: int,
    user_message_id: int, result: ExecutionResult,
) -> int:
    # Re-check the conversation scope in the fresh streaming session.
    conv = await db.scalar(select(Conversation).where(
        Conversation.id == conversation_id, Conversation.tenant_id == tenant_id,
        Conversation.user_id == user_id, Conversation.status == "active",
    ))
    if conv is None or result.status != "completed" or not result.answer.strip():
        raise ValueError("Cannot persist completed reply")
    message = Message(
        tenant_id=tenant_id, user_id=user_id, conversation_id=conversation_id,
        role="assistant", content=result.answer,
        metadata_json={"reply_to": user_message_id, "run_id": result.run_id},
    )
    db.add(message)
    conv.updated_at = datetime.now(timezone.utc)
    await db.flush()
    message_id = message.id
    await db.commit()
    return message_id
