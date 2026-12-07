import os

# Set before any app module is imported. Several modules call load_dotenv() at import
# time; PYTHON_DOTENV_DISABLED stops python-dotenv from reading backend/.env at all, and
# the values below keep real credentials out even if it were read: empty database URLs
# mean nothing can connect, and OpenAI() only needs a non-empty key to construct.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["OPENAI_API_KEY"] = "test-key"
os.environ["DATABASE_URL"] = ""
os.environ["DATABASE_URL_POOLED"] = ""
os.environ["TRACING_ENABLED"] = "false"
os.environ["RAINDROP_API_KEY"] = ""
os.environ["PROBE_REQUEST_LOGGING"] = "false"
os.environ["KITARU_API_URL"] = ""
os.environ["KITARU_API_KEY"] = ""

from types import SimpleNamespace

import pytest
import requests


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
  """Fails any test that reaches requests.get without faking it first."""
  def blocked(*args, **kwargs):
    raise AssertionError(f"Unexpected network request in a test: {args}")

  monkeypatch.setattr(requests, "get", blocked)


@pytest.fixture(autouse=True)
def instant_suggested_answers(monkeypatch):
  """Suggested answers pause between words to read like a live response; tests don't wait."""
  import assistant.suggested

  monkeypatch.setattr(assistant.suggested, "START_DELAY_SECONDS", 0)
  monkeypatch.setattr(assistant.suggested, "WORD_DELAY_SECONDS", 0)


class FakeHistory:
  """Stands in for ConversationHistory: records turns, never summarizes."""

  def __init__(self, messages=None):
    self.messages = list(messages or [])
    self.turns = []

  def record_turn(self, question, answer):
    self.turns.append((question, answer))
    self.messages += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]

  def user_questions(self):
    return [message["content"] for message in self.messages if message["role"] == "user"]

  def as_messages(self):
    return list(self.messages)


@pytest.fixture
def fake_history():
  return FakeHistory


# Builders for the OpenAI Responses API stream events LanguageModel reads.
def text_delta(delta):
  return SimpleNamespace(type="response.output_text.delta", delta=delta)


def function_call_done(call_id, source_id):
  item = SimpleNamespace(
    type="function_call",
    call_id=call_id,
    name="fetch_supplementary_source",
    arguments=f'{{"source_id": "{source_id}"}}',
  )
  return SimpleNamespace(type="response.output_item.done", item=item)


def completed(output):
  return SimpleNamespace(type="response.completed", response=SimpleNamespace(output=output))


class FakeOpenAIClient:
  """Returns the queued results from responses.create() in order and records each call's kwargs."""

  def __init__(self, *results):
    self._results = list(results)
    self.calls = []
    self.responses = SimpleNamespace(create=self._create)

  def _create(self, **kwargs):
    self.calls.append(kwargs)
    return self._results.pop(0)
