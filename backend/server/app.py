import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from db.database import database
from kitaru_recording import recorder
from server.probe_logging import ProbeRequestLoggingMiddleware
from server.routes import chat, status
from tracing import traces

load_dotenv()

logging.basicConfig(
  level=logging.INFO,
  format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

# The deployed frontend's origin(s), comma-separated, e.g. "https://app.example.com".
# Falls back to the local Vite dev server so nothing breaks for local development.
ALLOWED_ORIGINS = [
  origin.strip()
  for origin in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
  if origin.strip()
]


@asynccontextmanager
async def lifespan(app):
  # The assistant can't answer anything without the database, so open the pool at
  # startup rather than on a user's first question. If it can't, the server still starts
  # and the frontend hides the assistant (see /assistant/status).
  database.open_or_disable()
  traces.open()
  recorder.open()
  try:
    yield
  finally:
    recorder.close()
    traces.close()
    # Close pooled connections cleanly on shutdown instead of leaving them to time out.
    database.close()


app = FastAPI(title="Outside of the Sandbox API", lifespan=lifespan)

app.add_middleware(
  CORSMiddleware,
  allow_origins=ALLOWED_ORIGINS,
  allow_methods=["GET", "POST"],
  allow_headers=["Content-Type"],
  # Let the browser retain the canonical conversation and anonymous visitor IDs.
  expose_headers=["X-Session-Id", "X-Visitor-Id"],
)

app.add_middleware(
  ProbeRequestLoggingMiddleware,
  enabled=os.getenv("PROBE_REQUEST_LOGGING", "false").strip().lower() in {"1", "true", "yes", "on"},
)

app.include_router(status.router)  # GET /health, GET /assistant/status
app.include_router(chat.router)    # POST /chat
