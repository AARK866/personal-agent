"""SSE framing, terminal event guarantees, and disconnect-aware transport."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing

from anyio import CancelScope
from starlette.responses import StreamingResponse

from app.agents.events import ExecutionResult, TokenEvent, public_execution_failure

logger = logging.getLogger(__name__)
SSE_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}


def sse_event(event: str, data: dict) -> str:
    """Serialize one SSE event; JSON escaping prevents newline frame injection."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_turn(
    events: AsyncGenerator[TokenEvent | ExecutionResult, None],
    *, conversation_id: int, user_message_id: int,
    persist: Callable[[ExecutionResult], Awaitable[int]],
    after_commit: Callable[[ExecutionResult], Awaitable[None]] | None = None,
) -> AsyncGenerator[str, None]:
    """Only acknowledge a completed reply after its database commit succeeds.

    A cancelled/failed run never persists a partial assistant message.
    Cancellation after commit cannot undo a successfully stored answer.
    """
    result = None
    parts: list[str] = []
    try:
        async with aclosing(events):
            async for event in events:
                if result is not None:
                    raise RuntimeError("Unexpected event after final result")
                if isinstance(event, TokenEvent):
                    if event.content:
                        parts.append(event.content)
                        yield sse_event("token", {"content": event.content})
                elif isinstance(event, ExecutionResult):
                    result = event
                else:
                    raise RuntimeError("Invalid runtime event")
        if result is None or result.status != "completed" or not result.answer.strip():
            raise RuntimeError("Runtime did not complete")
        if parts and "".join(parts) != result.answer:
            raise RuntimeError("Runtime stream mismatch")
        if not parts:
            yield sse_event("token", {"content": result.answer})
        assistant_message_id = await persist(result)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("Streaming Agent execution failed: %s", type(exc).__name__)
        _, code, message = public_execution_failure(exc)
        yield sse_event("error", {
            "code": code, "message": message,
            "user_message_id": user_message_id,
        })
        yield sse_event("done", {"status": "failed"})
        return

    yield sse_event("completed", {
        "conversation_id": conversation_id, "run_id": result.run_id,
        "user_message_id": user_message_id, "assistant_message_id": assistant_message_id,
    })
    if after_commit is not None:
        try:
            await after_commit(result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Optional memory processing must not turn a stored reply into a failure.
            logger.warning("Post-commit chat processing failed: %s", type(exc).__name__)
    yield sse_event("done", {"status": "completed"})


class DisconnectAwareStreamingResponse(StreamingResponse):
    """Watch receive even before the first token, and close suspended generators.

    Standard streaming sends can fail or be cancelled while the generator is
    suspended at a yield. Explicit closure releases the graph in that case.
    Intended for finite HTTP SSE streams whose request body was already read.
    """

    async def stream_response(self, send):
        try:
            await super().stream_response(send)
        finally:
            with CancelScope(shield=True):
                close = getattr(self.body_iterator, "aclose", None)
                if close is not None:
                    await close()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await super().__call__(scope, receive, send)
        sender = asyncio.create_task(self.stream_response(send))
        listener = asyncio.create_task(self.listen_for_disconnect(receive))
        try:
            finished, _ = await asyncio.wait(
                {sender, listener}, return_when=asyncio.FIRST_COMPLETED,
            )
            if sender in finished:
                try:
                    await sender
                except OSError:
                    # A closed ASGI send channel is also a disconnect.
                    pass
            if listener in finished:
                await listener
        finally:
            with CancelScope(shield=True):
                for task in (sender, listener):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(sender, listener, return_exceptions=True)
        if self.background is not None:
            await self.background()
