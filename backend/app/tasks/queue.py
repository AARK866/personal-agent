from celery import Celery
from celery.schedules import crontab
from app.core.config import settings

celery_app = Celery("personal_agent", broker=settings.celery_broker_url,
                    backend=settings.celery_result_backend,
                    include=["app.tasks.jobs"])
celery_app.conf.update(
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    task_track_started=True, task_serializer="json", result_serializer="json",
    accept_content=["json"], timezone="UTC", enable_utc=True,
    task_routes={"app.tasks.jobs.*": {"queue": "agent"}},
    beat_schedule={"dispatch-due-automations": {
        "task": "app.tasks.jobs.dispatch_due_automations", "schedule": 30.0
    }},
)
