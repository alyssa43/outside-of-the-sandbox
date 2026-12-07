import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

import server.routes.chat as chat_route
from assistant.suggested import suggested_answers
from server.app import app
from server.rate_limit import RateLimiter
from server.routes.chat import ChatRequest, chat
from server.sessions import SessionStore


class FakeAssistant:
  def __init__(self, parts=("Hello", " world"), error=None):
    self.parts = parts
    self.error = error
    self.questions = []

  def answer_stream(self, history, message):
    self.questions.append(message)
    yield from self.parts
    if self.error:
      raise self.error
    history.record_turn(message, "".join(self.parts))


@pytest.fixture
def fakes(monkeypatch, fake_history):
  """Replaces every singleton /chat depends on, fresh for each test."""
  state = SimpleNamespace(
    database=SimpleNamespace(is_available=lambda: True),
    rate_limiter=RateLimiter(max_requests=100, window_seconds=60),
    session_store=SessionStore(fake_history, ttl_seconds=60, max_sessions=10),
    assistant=FakeAssistant(),
  )
  for name in ["database", "rate_limiter", "session_store", "assistant"]:
    monkeypatch.setattr(chat_route, name, getattr(state, name))
  return state


# Not used as a context manager, so the app's lifespan (which opens the database pool)
# never runs.
client = TestClient(app)


def history_of(fakes, session_id):
  return fakes.session_store._sessions[session_id].history


@pytest.mark.parametrize("body", [{"message": ""}, {"message": "   \n "}, {}])
def test_empty_message_is_rejected(fakes, body):
  assert client.post("/chat", json=body).status_code == 400


def test_unknown_suggestion_is_rejected(fakes):
  assert client.post("/chat", json={"suggestion_id": "nope"}).status_code == 400


def test_overlong_message_is_rejected(fakes):
  response = client.post("/chat", json={"message": "x" * (chat_route.MAX_MESSAGE_LENGTH + 1)})
  assert response.status_code == 422


def test_unavailable_database_returns_503(fakes, monkeypatch):
  monkeypatch.setattr(chat_route, "database", SimpleNamespace(is_available=lambda: False))
  assert client.post("/chat", json={"message": "hi"}).status_code == 503
  assert fakes.assistant.questions == []


def test_rate_limited_client_gets_429(fakes, monkeypatch):
  monkeypatch.setattr(chat_route, "rate_limiter", RateLimiter(max_requests=1, window_seconds=60))

  assert client.post("/chat", json={"message": "hi"}).status_code == 200
  assert client.post("/chat", json={"message": "hi"}).status_code == 429


def test_session_already_answering_gets_409(fakes):
  claim = fakes.session_store.claim()

  response = client.post("/chat", json={"message": "hi", "session_id": claim.session_id,
    "visitor_id": claim.visitor_id})
  assert response.status_code == 409


def test_full_session_store_returns_503(fakes, monkeypatch, fake_history):
  full_store = SessionStore(fake_history, ttl_seconds=60, max_sessions=1)
  full_store.claim(str(uuid.uuid4()))
  monkeypatch.setattr(chat_route, "session_store", full_store)

  response = client.post("/chat", json={"message": "hi"})

  assert response.status_code == 503
  assert "busy" in response.json()["detail"]
  assert fakes.assistant.questions == []


def test_streams_the_answer_and_returns_a_session_id(fakes):
  response = client.post("/chat", json={"message": "  What happened?  "})

  assert response.status_code == 200
  assert response.text == "Hello world"
  session_id = response.headers["X-Session-Id"]
  assert uuid.UUID(session_id)
  assert uuid.UUID(response.headers["X-Visitor-Id"])
  assert response.headers["X-Visitor-Id"] != session_id
  assert fakes.assistant.questions == ["What happened?"]
  assert history_of(fakes, session_id).turns == [("What happened?", "Hello world")]


def test_follow_up_reuses_the_session(fakes):
  first = client.post("/chat", json={"message": "one"})
  session_id = first.headers["X-Session-Id"]

  second = client.post("/chat", json={"message": "two", "session_id": session_id,
    "visitor_id": first.headers["X-Visitor-Id"]})

  assert second.headers["X-Session-Id"] == session_id
  assert second.headers["X-Visitor-Id"] == first.headers["X-Visitor-Id"]
  assert [q for q, _ in history_of(fakes, session_id).turns] == ["one", "two"]


def test_forged_session_id_gets_a_fresh_one(fakes):
  response = client.post("/chat", json={"message": "hi", "session_id": "../../etc/passwd"})
  assert uuid.UUID(response.headers["X-Session-Id"])


def test_suggested_answer_streams_and_is_recorded(fakes):
  suggestion = suggested_answers.get("what-happened")

  response = client.post("/chat", json={"suggestion_id": "what-happened"})

  assert response.text == suggestion["answer"]
  history = history_of(fakes, response.headers["X-Session-Id"])
  assert history.turns == [(suggestion["question"], suggestion["answer"])]
  assert fakes.assistant.questions == []


def test_error_mid_stream_sends_an_apology_and_releases_the_claim(fakes, monkeypatch):
  monkeypatch.setattr(chat_route, "assistant", FakeAssistant(parts=("Partial",), error=RuntimeError("boom")))

  response = client.post("/chat", json={"message": "hi"})

  assert response.text.startswith("Partial")
  assert "Sorry, something went wrong" in response.text
  assert fakes.session_store.claim(response.headers["X-Session-Id"]) is not None


def test_claim_is_released_when_the_client_leaves_before_the_first_chunk(fakes):
  # Called directly: TestClient can't disconnect before the stream starts.
  request = SimpleNamespace(client=SimpleNamespace(host="1.2.3.4"))
  response = chat(ChatRequest(message="hi"), request)
  session_id = response.headers["X-Session-Id"]
  assert fakes.session_store.claim(session_id) is None

  # The stream is never iterated, so its finally never runs: the background task alone
  # has to release the claim.
  response.background.func(*response.background.args)

  assert fakes.session_store.claim(session_id) is not None


def test_failed_send_closes_the_answer_stream_and_releases_claim(fakes, monkeypatch):
  closed = []
  def answer(history, message):
    try:
      yield "partial"
      yield "rest"
    finally:
      closed.append(True)
  monkeypatch.setattr(fakes.assistant, "answer_stream", answer)
  response = chat(ChatRequest(message="hi"), SimpleNamespace(client=None))

  async def send(message):
    if message["type"] == "http.response.body":
      raise OSError("Client disconnected")

  async def receive():
    return {"type": "http.disconnect"}

  with pytest.raises(ClientDisconnect):
    asyncio.run(response({"type": "http", "asgi": {"spec_version": "2.4"}}, receive, send))

  assert closed == [True]
  assert fakes.session_store.claim(response.headers["X-Session-Id"]) is not None


def test_separate_conversations_share_the_visitor_in_raindrop(fakes, monkeypatch):
  captured = []
  def capture(stream, **identity):
    captured.append(identity)
    return stream
  monkeypatch.setattr(chat_route.traces, "stream", capture)
  first = client.post("/chat", json={"message": "first conversation"})
  visitor_id = first.headers["X-Visitor-Id"]
  second = client.post("/chat", json={"message": "after Clear", "visitor_id": visitor_id})

  assert second.headers["X-Visitor-Id"] == visitor_id
  assert second.headers["X-Session-Id"] != first.headers["X-Session-Id"]
  assert [turn["visitor_id"] for turn in captured] == [visitor_id, visitor_id]
  assert [turn["session_id"] for turn in captured] == [
    first.headers["X-Session-Id"], second.headers["X-Session-Id"]]


def test_server_restart_rotates_the_conversation_and_retains_the_visitor(fakes, monkeypatch, fake_history):
  first = client.post("/chat", json={"message": "before restart"})
  old_session_id, visitor_id = first.headers["X-Session-Id"], first.headers["X-Visitor-Id"]
  restarted = SessionStore(fake_history, ttl_seconds=60, max_sessions=10)
  monkeypatch.setattr(chat_route, "session_store", restarted)

  second = client.post("/chat", json={"message": "after restart", "session_id": old_session_id,
    "visitor_id": visitor_id})
  new_session_id = second.headers["X-Session-Id"]
  assert second.status_code == 200
  assert new_session_id != old_session_id
  assert second.headers["X-Visitor-Id"] == visitor_id
  assert restarted._sessions[new_session_id].history.turns == [("after restart", "Hello world")]


def test_expired_history_rotates_the_conversation_and_retains_the_visitor(fakes):
  first = client.post("/chat", json={"message": "before expiry"})
  old_session_id, visitor_id = first.headers["X-Session-Id"], first.headers["X-Visitor-Id"]
  fakes.session_store._sessions[old_session_id].last_used -= 61

  second = client.post("/chat", json={"message": "after expiry", "session_id": old_session_id,
    "visitor_id": visitor_id})
  assert second.headers["X-Session-Id"] != old_session_id
  assert second.headers["X-Visitor-Id"] == visitor_id
  assert history_of(fakes, second.headers["X-Session-Id"]).turns == [("after expiry", "Hello world")]


def test_legacy_requests_without_a_visitor_id_keep_the_live_conversations_visitor(fakes):
  first = client.post("/chat", json={"message": "one"})
  second = client.post("/chat", json={"message": "two", "session_id": first.headers["X-Session-Id"]})
  assert second.headers["X-Visitor-Id"] == first.headers["X-Visitor-Id"]
  assert second.headers["X-Session-Id"] == first.headers["X-Session-Id"]


def test_invalid_visitor_id_is_replaced_with_a_uuid(fakes):
  response = client.post("/chat", json={"message": "hi", "visitor_id": "not-a-uuid"})
  assert uuid.UUID(response.headers["X-Visitor-Id"])


def test_identity_headers_are_readable_from_the_frontend_origin(fakes):
  response = client.post("/chat", json={"message": "hi"}, headers={"Origin": "http://localhost:5173"})
  exposed = {name.strip().lower() for name in response.headers["access-control-expose-headers"].split(",")}
  assert {"x-session-id", "x-visitor-id"} <= exposed
