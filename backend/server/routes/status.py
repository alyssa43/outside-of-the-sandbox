from fastapi import APIRouter, Response

from assistant.llm import language_model
from db.database import database

router = APIRouter()


@router.get("/health")
def health():
  return {"status": "ok"}


@router.get("/health/db")
def health_db(response: Response):
  """Checks the database for real, for monitoring. /health only shows the process is up."""
  if database.ping():
    return {"database": "ok"}

  response.status_code = 503
  return {"database": "unavailable"}


@router.get("/assistant/status")
def assistant_status():
  """Lets the frontend decide whether to show the AI Assistant at all."""
  return {"available": language_model.client is not None and database.is_available()}
