import logging
import socket
from datetime import date
import threading
import time
import uuid
from types import SimpleNamespace

import pytest
from conftest import FakeOpenAIClient, completed, function_call_done, text_delta
from fastapi.testclient import TestClient

import kitaru_recording
import server.app as app_module
import server.routes.chat as chat_route
from assistant.answer import Assistant
from assistant.llm import LanguageModel
from kitaru_recording import KitaruRecorder, bounded
from server.rate_limit import RateLimiter
from server.sessions import SessionStore

SECRET = "sentinel-kitaru-key-do-not-log"
AGENT_VERSION_ID = uuid.uuid4()


@pytest.fixture
def kitaru_env(monkeypatch):
  monkeypatch.setenv("KITARU_API_URL", "http://kitaru.invalid")
  monkeypatch.setenv("KITARU_API_KEY", SECRET)


class FakeKitaru:
  """In-memory stand-in for the async KitaruAPIClient resources the recorder uses."""

  def __init__(self, fail_on=None, error=None):
    self.fail_on = fail_on
    self.error = error or ConnectionError("unreachable")
    self.created, self.nodes, self.updates = [], [], []
    self.closed = False
    self.agents = SimpleNamespace(iter=self._agents, iter_versions=self._versions)
    self.sessions = SimpleNamespace(create=self._create, ingest_nodes=self._ingest, update=self._update)

  def _maybe_fail(self, operation):
    if self.fail_on == operation:
      raise self.error

  async def _agents(self):
    self._maybe_fail("agents")
    yield SimpleNamespace(name="other-agent", id=uuid.uuid4())
    yield SimpleNamespace(name=kitaru_recording.AGENT_NAME, id=uuid.uuid4())

  async def _versions(self, agent_id):
    yield SimpleNamespace(version=1, id=uuid.uuid4())
    yield SimpleNamespace(version=2, id=AGENT_VERSION_ID)

  async def _create(self, request):
    self._maybe_fail("create")
    self.created.append(request)
    return SimpleNamespace(id=uuid.uuid4())

  async def _ingest(self, session_id, batch):
    self._maybe_fail("ingest")
    self.nodes.extend(batch.nodes)

  async def _update(self, session_id, request):
    self.updates.append(request)

  async def close(self):
    self.closed = True


def make_recorder(fake, **kwargs):
  return KitaruRecorder(client_factory=lambda: fake, shutdown_wait=5, **kwargs)


class FakeRetriever:
  def retrieve(self, query):
    return [("SRC-1", 3, "Timeline", "passage text", 0.03, 1, 2)], "RETRIEVED CONTEXT"


class FakeSources:
  ids = ["SRC-A"]

  def fetch(self, source_id):
    return f"text of {source_id}"

  def label(self, source_id):
    return source_id


def usage_response(output):
  usage = SimpleNamespace(input_tokens=120, output_tokens=30,
    input_tokens_details=SimpleNamespace(cached_tokens=0),
    output_tokens_details=SimpleNamespace(reasoning_tokens=5))
  return SimpleNamespace(type="response.completed",
    response=SimpleNamespace(output=output, model="test-model-2026", usage=usage))


def tool_using_assistant():
  client = FakeOpenAIClient(
    [function_call_done("call_1", "SRC-A"), completed([])],
    [text_delta("Final "), text_delta("answer."), usage_response([])],
  )
  return Assistant(FakeRetriever(), LanguageModel(client, "test-model", FakeSources()))


def record(recorder, stream, message="What happened?", history=None, suggestion_id=None):
  return recorder.stream(stream, conversation_id="conv-1", message=message,
    history=history or [], suggestion_id=suggestion_id)


def test_off_without_configuration_and_still_closes_the_stream():
  recorder = KitaruRecorder(client_factory=lambda: pytest.fail("no client expected"))
  recorder.open()
  assert not recorder.enabled
  closed = []

  def answer():
    try:
      yield "partial"
      yield "rest"
    finally:
      closed.append(True)

  stream = record(recorder, answer())
  assert next(stream) == "partial"
  stream.close()
  assert closed == [True]
  recorder.close()


def test_generated_answer_becomes_one_session_with_its_steps(kitaru_env, fake_history):
  fake = FakeKitaru()
  recorder = make_recorder(fake)
  recorder.open()
  history = fake_history()

  parts = list(record(recorder, tool_using_assistant().answer_stream(history, "What happened?")))
  recorder.close()

  assert "".join(parts) == "Final answer."
  assert history.turns == [("What happened?", "".join(parts))]
  (session,) = fake.created
  assert session.agent_version_id == AGENT_VERSION_ID
  assert session.origin == "recorded"
  assert session.adapter_version == "outside-the-sandbox/2"
  assert session.inputs["question"] == "What happened?"
  assert session.inputs["answer_kind"] == "generated"
  assert session.inputs["prompt_date"] == date.today().isoformat()
  assert session.metadata["answer_kind"] == "generated"
  assert session.metadata["conversation_id"] == "conv-1"

  nodes = {node.name: node for node in fake.nodes}
  assert list(nodes) == ["Assistant turn", "Retrieve context", "LLM call",
    "Fetch supplementary source — SRC-A", "LLM follow-up"]
  assert all(node.status == "completed" for node in fake.nodes)
  root = nodes["Assistant turn"].external_id
  assert all(node.parent_external_id == root for node in fake.nodes[1:])

  retrieve = nodes["Retrieve context"]
  assert retrieve.outputs["context"] == "RETRIEVED CONTEXT"
  assert retrieve.outputs["passages"] == [{"source_id": "SRC-1", "chunk_index": 3,
    "section": "Timeline", "rrf_score": 0.03, "vector_rank": 1.0, "bm25_rank": 2.0}]

  first_call = nodes["LLM call"]
  assert first_call.node_type == "llm_call"
  assert first_call.system_prompt_selector == "/instructions"
  assert first_call.outputs["tool_calls"][0]["call_id"] == "call_1"

  tool = nodes["Fetch supplementary source — SRC-A"]
  assert tool.node_type == "tool_call" and tool.tool_name == "fetch_supplementary_source"
  assert tool.outputs == "text of SRC-A" and tool.metadata == {"call_id": "call_1"}

  follow_up = nodes["LLM follow-up"]
  assert follow_up.outputs == {"text": "Final answer."}
  assert follow_up.model == "test-model-2026"
  assert follow_up.tokens.input_tokens == 120 and follow_up.tokens.reasoning_tokens == 5

  (update,) = fake.updates
  assert update.status == "completed"
  assert update.outputs == {"answer": "".join(parts)}
  assert fake.closed


def test_suggested_answer_through_chat_route(kitaru_env, monkeypatch, fake_history):
  fake = FakeKitaru()
  recorder = make_recorder(fake)
  recorder.open()
  monkeypatch.setattr(chat_route, "recorder", recorder)
  monkeypatch.setattr(chat_route, "database", SimpleNamespace(is_available=lambda: True))
  monkeypatch.setattr(chat_route, "rate_limiter", RateLimiter(max_requests=100, window_seconds=60))
  monkeypatch.setattr(chat_route, "session_store", SessionStore(fake_history, ttl_seconds=60, max_sessions=10))

  response = TestClient(app_module.app).post("/chat", json={"suggestion_id": "what-happened"})
  recorder.close()

  assert response.status_code == 200
  assert response.text.startswith("Agents in OpenAI’s internal cybersecurity evaluations")
  assert "https://huggingface.co/blog/security-incident-july-2026" in response.text
  (session,) = fake.created
  assert session.metadata["answer_kind"] == "suggested"
  assert session.inputs["answer_kind"] == "suggested" and "prompt_date" not in session.inputs
  assert session.metadata["suggestion_id"] == "what-happened"
  assert session.metadata["conversation_id"] == response.headers["X-Session-Id"]
  assert [node.name for node in fake.nodes] == ["Assistant turn"]
  assert fake.updates[0].outputs == {"answer": response.text}


@pytest.mark.parametrize("fail_on", ["agents", "create", "ingest"])
def test_failed_recording_only_logs_a_warning(kitaru_env, fake_history, caplog, fail_on):
  fake = FakeKitaru(fail_on=fail_on)
  recorder = make_recorder(fake)
  recorder.open()

  with caplog.at_level(logging.WARNING, logger="kitaru_recording"):
    parts = list(record(recorder, tool_using_assistant().answer_stream(fake_history(), "Q")))
    recorder.close()

  assert "".join(parts).endswith("Final answer.")
  assert "Kitaru recording failed; the answer was unaffected (ConnectionError)" in caplog.text
  if fail_on == "ingest":
    # The session exists, so it is marked incomplete rather than left in progress.
    assert fake.updates[-1].status == "failed"
    assert "incomplete" in fake.updates[-1].error
  assert SECRET not in caplog.text


def test_sender_keeps_going_after_a_failure(kitaru_env):
  fake = FakeKitaru(fail_on="create")
  recorder = make_recorder(fake)
  recorder.open()
  list(record(recorder, iter(["one"])))
  time.sleep(0.2)
  fake.fail_on = None
  list(record(recorder, iter(["two"])))
  recorder.close()
  assert [session.inputs for session in fake.created] == [
    {"question": "What happened?", "history": [], "answer_kind": "generated"}]


def test_cancelled_stream_is_recorded_as_partial(kitaru_env, fake_history):
  fake = FakeKitaru()
  recorder = make_recorder(fake)
  recorder.open()
  model_client = FakeOpenAIClient([text_delta("Partial "), text_delta("rest"), completed([])])
  assistant = Assistant(FakeRetriever(), LanguageModel(model_client, "test-model", FakeSources()))

  stream = record(recorder, assistant.answer_stream(fake_history(), "Q"))
  assert next(stream) == "Partial "
  stream.close()
  recorder.close()

  (update,) = fake.updates
  assert update.status == "failed" and update.error.startswith("Cancelled")
  assert update.outputs == {"answer": "Partial "}
  assert fake.created[0].metadata["answer_status"] == "cancelled"
  llm_call = next(node for node in fake.nodes if node.name == "LLM call")
  assert llm_call.status == "failed" and llm_call.outputs["text"] == "Partial "


def test_answer_errors_propagate_unchanged(kitaru_env):
  fake = FakeKitaru()
  recorder = make_recorder(fake)
  recorder.open()

  def broken():
    yield "start"
    raise ValueError("model failed")

  with pytest.raises(ValueError, match="model failed"):
    list(record(recorder, broken()))
  recorder.close()

  assert fake.updates[0].status == "failed"
  assert fake.updates[0].error == "Answer failed: ValueError"


def test_full_queue_drops_without_blocking(kitaru_env, caplog):
  release = threading.Event()

  class SlowKitaru(FakeKitaru):
    async def _create(self, request):
      release.wait(5)
      return await super()._create(request)

  fake = SlowKitaru()
  recorder = make_recorder(fake, queue_size=1)
  recorder.open()
  with caplog.at_level(logging.WARNING, logger="kitaru_recording"):
    started = time.monotonic()
    for answer in ["a", "b", "c", "d"]:
      assert list(record(recorder, iter([answer]))) == [answer]
    assert time.monotonic() - started < 1
  release.set()
  recorder.close()
  assert "queue is full" in caplog.text


def test_bounded_caps_strings_collections_and_objects():
  value = bounded({"text": "x" * (kitaru_recording.MAX_STRING + 5), "items": list(range(300)),
    "object": object()})
  assert value["text"].endswith("[truncated 5 chars]")
  assert len(value["items"]) == kitaru_recording.MAX_ITEMS + 1
  assert value["object"] == "[unrecorded object]"


def unused_port():
  with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    return probe.getsockname()[1]


@pytest.fixture
def silent_server():
  """Accepts connections and never replies, like a firewalled or hung Kitaru server."""
  listener = socket.socket()
  listener.bind(("127.0.0.1", 0))
  listener.listen()
  yield listener.getsockname()[1]
  listener.close()


class FakeAssistant:
  def answer_stream(self, history, message):
    yield "Hello"
    yield " world"
    history.record_turn(message, "Hello world")


@pytest.mark.parametrize("server", ["refused", "silent"])
def test_app_starts_quickly_and_answers_when_kitaru_is_unreachable(
    monkeypatch, fake_history, caplog, request, server):
  port = unused_port() if server == "refused" else request.getfixturevalue("silent_server")
  monkeypatch.setenv("KITARU_API_URL", f"http://127.0.0.1:{port}")
  monkeypatch.setenv("KITARU_API_KEY", SECRET)
  monkeypatch.setattr(kitaru_recording, "REQUEST_TIMEOUT_SECONDS", 0.5)
  # The real Kitaru client, the real app lifespan, and the real /chat route.
  recorder = KitaruRecorder(shutdown_wait=1)
  monkeypatch.setattr(app_module, "recorder", recorder)
  monkeypatch.setattr(chat_route, "recorder", recorder)
  monkeypatch.setattr(chat_route, "database", SimpleNamespace(is_available=lambda: True))
  monkeypatch.setattr(chat_route, "rate_limiter", RateLimiter(max_requests=100, window_seconds=60))
  monkeypatch.setattr(chat_route, "session_store", SessionStore(fake_history, ttl_seconds=60, max_sessions=10))
  monkeypatch.setattr(chat_route, "assistant", FakeAssistant())

  with caplog.at_level(logging.WARNING, logger="kitaru_recording"):
    started = time.monotonic()
    with TestClient(app_module.app) as client:
      startup_seconds = time.monotonic() - started
      assert recorder.enabled
      answer_started = time.monotonic()
      response = client.post("/chat", json={"message": "What happened?"})
      answer_seconds = time.monotonic() - answer_started
      if server == "refused":
        deadline = time.monotonic() + 5
        while "Kitaru recording failed" not in caplog.text and time.monotonic() < deadline:
          time.sleep(0.05)
      shutdown_started = time.monotonic()
    shutdown_seconds = time.monotonic() - shutdown_started

  assert startup_seconds < 1
  assert response.status_code == 200 and response.text == "Hello world"
  assert answer_seconds < 1
  assert shutdown_seconds < 3
  if server == "refused":
    assert "Kitaru recording failed; the answer was unaffected (ConnectError)" in caplog.text
  assert SECRET not in caplog.text
