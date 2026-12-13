import asyncio
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from app.tasks.queue import celery_app

@celery_app.task(bind=True, name="app.tasks.jobs.execute_agent_task",
                 autoretry_for=(Exception,), retry_backoff=True, retry_jitter=True, max_retries=3)
def execute_agent_task(self, task_id: int):
    return asyncio.run(_execute_agent_task(task_id))

async def _execute_agent_task(task_id: int):
    from app.core.database import SessionLocal
    from app.models.task import Task, TaskEvent
    from app.models.agent import Agent
    from app.agents.graph import get_agent_graph
    async with SessionLocal() as db:
        task = await db.scalar(select(Task).where(Task.id == task_id).with_for_update())
        if not task:
            return {"task_id": task_id, "status": "not_found"}
        if task.status == "completed":
            return {"task_id": task_id, "status": "completed", "idempotent": True}
        task.status = "running"
        db.add(TaskEvent(task_id=task.id, event_type="started", event_data={"worker_id": self_worker()}))
        await db.commit()
        try:
            agent = await db.scalar(select(Agent).where(
                Agent.id == task.agent_id, Agent.tenant_id == task.tenant_id,
                Agent.owner_user_id == task.user_id, Agent.status == "active"))
            graph = await get_agent_graph()
            result = await graph.ainvoke({
                "tenant_id": task.tenant_id, "user_id": task.user_id,
                "conversation_id": 0, "user_input": task.input_data.get("prompt", task.task_name),
                "system_prompt": agent.system_prompt if agent else "你是一个可靠的个人助理。",
                "history": [], "execution_status": "running"
            }, config={"configurable": {"thread_id": f"task-{task.id}"}})
            task.status = "completed"
            task.result_data = {"answer": result.get("final_result", "")}
            db.add(TaskEvent(task_id=task.id, event_type="completed", event_data={"result": task.result_data}))
            await db.commit()
            return {"task_id": task.id, "status": task.status}
        except Exception as exc:
            task.status = "failed"
            task.retry_count += 1
            task.error_message = str(exc)[:2000]
            db.add(TaskEvent(task_id=task.id, event_type="failed", event_data={"error": task.error_message}))
            await db.commit()
            raise

def self_worker():
    import os
    return os.getenv("HOSTNAME", "celery-worker")

@celery_app.task(name="app.tasks.jobs.dispatch_due_automations")
def dispatch_due_automations():
    return asyncio.run(_dispatch_due_automations())

async def _dispatch_due_automations():
    from app.core.database import SessionLocal
    from app.models.advanced import Automation
    from app.models.task import Task
    from sqlalchemy import select
    now = datetime.now(timezone.utc)
    count = 0
    created_task_ids = []
    async with SessionLocal() as db:
        rows = list((await db.scalars(select(Automation).where(
            Automation.enabled.is_(True), Automation.next_run_at <= now
        ).with_for_update(skip_locked=True).limit(100))).all())
        for item in rows:
            data = item.task_template or {}
            task = Task(tenant_id=item.tenant_id, user_id=item.user_id,
                task_name=item.name, task_type="automation", input_data=data,
                idempotency_key=f"automation-{item.id}-{int(item.next_run_at.timestamp())}")
            db.add(task)
            await db.flush()
            created_task_ids.append(task.id)
            item.last_run_at = now
            item.next_run_at = now + timedelta(seconds=max(60, item.interval_seconds))
            count += 1
        await db.commit()
    # Dispatch only after transaction commit to avoid workers racing uncommitted rows.
    from app.tasks.jobs import execute_agent_task
    for task_id in created_task_ids:
        execute_agent_task.delay(task_id)
    return {"dispatched": count}
