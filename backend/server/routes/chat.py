import logging

from anyio import CancelScope
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from assistant.answer import assistant
from assistant.llm import language_model
from assistant.suggested import suggested_answers
from db.database import database
from kitaru_recording import recorder
from server.rate_limit import rate_limiter
from server.sessions import SessionStoreFull, normalize_session_id, session_store
from tracing import traces

logger = logging.getLogger(__name__)

MAX_MESSAGE_LENGTH = 4_000  # characters; generous for a question, caps cost per request

router = APIRouter()


class ChatStreamingResponse(StreamingResponse):
  async def __call__(self, scope, receive, send):
    try:
      await super().__call__(scope, receive, send)
    finally:
      # Starlette skips background tasks if sending to a disconnected client
      # raises. Always close the trace and release the claim; cleanup is idempotent.
      with CancelScope(shield=True):
        await self.background()


class ChatRequest(BaseModel):
  message: str = Field("", max_length=MAX_MESSAGE_LENGTH)
  # Set instead of `message` when a suggested question is clicked (see assistant/suggested.py).
  suggestion_id: str | None = None
  session_id: str | None = None
  visitor_id: str | None = None


@router.post("/chat")
def chat(request: ChatRequest, http_request: Request):
  # The frontend hides the assistant when it's disabled; this covers direct requests.
  if language_model.client is None or not database.is_available():
    raise HTTPException(status_code=503, detail="The AI Assistant is currently unavailable.")

  client_ip = http_request.client.host if http_request.client else "unknown"
  if rate_limiter.is_limited(client_ip):
    raise HTTPException(status_code=429, detail="Too many requests. Please wait a moment and try again.")

  message = request.message.strip()
  suggestion = None

  if request.suggestion_id is not None:
    suggestion = suggested_answers.get(request.suggestion_id)
    if suggestion is None:
      raise HTTPException(status_code=400, detail="Unknown suggestion_id")
  elif not message:
    raise HTTPException(status_code=400, detail="message must not be empty")

  try:
    claim = session_store.claim(normalize_session_id(request.session_id),
      visitor_id=normalize_session_id(request.visitor_id))
  except SessionStoreFull:
    raise HTTPException(status_code=503, detail="The AI Assistant is busy right now. Please try again in a moment.")

  # The frontend waits for each answer to finish; this covers direct requests.
  if claim is None:
    raise HTTPException(status_code=409, detail="Please wait for the current answer to finish.")

  session_id, visitor_id = claim.session_id, claim.visitor_id
  history, claim_token = claim.history, claim.token

  if suggestion is not None:
    answer_stream = suggested_answers.stream(history, suggestion)
  else:
    answer_stream = assistant.answer_stream(history, message)

  answer_stream = recorder.stream(
    answer_stream, conversation_id=session_id,
    message=suggestion["question"] if suggestion else message,
    history=history.as_messages(), suggestion_id=request.suggestion_id,
  )

  answer_stream = traces.stream(
    answer_stream, session_id=session_id, visitor_id=visitor_id,
    message=suggestion["question"] if suggestion else message,
    history=history.as_messages(), suggestion_id=request.suggestion_id,
  )

  def cleanup():
    try:
      answer_stream.close()
    finally:
      session_store.release(session_id, claim_token)

  def generate():
    try:
      yield from answer_stream
    except Exception:
      logger.exception("Error while answering chat message for session %s", session_id)
      yield "\n\nSorry, something went wrong while answering that question. Please try again."
    finally:
      cleanup()

  return ChatStreamingResponse(
    generate(),
    media_type="text/plain",
    headers={"X-Session-Id": session_id, "X-Visitor-Id": visitor_id},
    # A generator that never starts (client gone before the first chunk) never runs
    # its finally, so release here too. Harmless if generate() already released.
    background=BackgroundTask(cleanup),
  )
