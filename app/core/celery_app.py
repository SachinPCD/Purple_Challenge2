from celery import Celery
from app.core.config import settings

# Initialize Celery app with Redis as both broker and result backend
celery_app = Celery(
    "apex_retail_jobs",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL
)

# Standard Celery configurations for production scaling
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_default_queue="video_processing"
)
