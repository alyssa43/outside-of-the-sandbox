from types import SimpleNamespace

from conftest import FakeOpenAIClient, completed, function_call_done, text_delta

from assistant.llm import LanguageModel
from assistant.supplementary import supplementary_sources


class FakeSupplementarySources:
  ids = ["SRC-A", "SRC-B"]

  def __init__(self):
    self.fetched = []

  def fetch(self, source_id):
    self.fetched.append(source_id)
    return f"text of {source_id}"

  def label(self, source_id):
    return source_id


def make_model(client):
  sources = FakeSupplementarySources()
  return LanguageModel(client, "test-model", sources), sources


def test_plain_answer_streams_in_one_call():
  client = FakeOpenAIClient([text_delta("Hello"), text_delta(" there"), completed(["msg"])])
  model, sources = make_model(client)

  assert list(model.stream_answer("system", [], "question")) == ["Hello", " there"]
  assert len(client.calls) == 1
  assert client.calls[0]["tools"][0]["name"] == "fetch_supplementary_source"
  assert sources.fetched == []


def test_history_comes_before_the_question():
  client = FakeOpenAIClient([completed([])])
  model, _ = make_model(client)
  history = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "reply"}]

  list(model.stream_answer("system", history, "now"))

  assert client.calls[0]["input"] == [*history, {"role": "user", "content": "now"}]


def test_tool_call_fetches_the_requested_source_and_forces_a_final_answer():
  call = function_call_done("call_1", "SRC-B")
  client = FakeOpenAIClient(
    [call, completed(["first-output"])],
    [text_delta("Final answer")],
  )
  model, sources = make_model(client)

  assert list(model.stream_answer("system", [], "question")) == ["Final answer"]

  assert sources.fetched == ["SRC-B"]
  follow_up = client.calls[1]
  assert "tools" not in follow_up
  # The first response's full output is sent back, followed by the fetched text.
  assert follow_up["input"][-2:] == [
    "first-output",
    {"type": "function_call_output", "call_id": "call_1", "output": "text of SRC-B"},
  ]


def test_function_calls_are_rebuilt_when_the_first_output_is_missing():
  client = FakeOpenAIClient([function_call_done("call_1", "SRC-A")], [])
  model, _ = make_model(client)

  list(model.stream_answer("system", [], "question"))

  function_call = client.calls[1]["input"][-2]
  assert function_call == {
    "type": "function_call",
    "call_id": "call_1",
    "name": "fetch_supplementary_source",
    "arguments": '{"source_id": "SRC-A"}',
  }


def test_text_before_a_tool_call_is_separated_from_the_continuation():
  client = FakeOpenAIClient(
    [text_delta("Let me check."), function_call_done("call_1", "SRC-A"), completed(["out"])],
    [text_delta("Here it is.")],
  )
  model, _ = make_model(client)

  assert "".join(model.stream_answer("system", [], "question")) == "Let me check.\n\nHere it is."


def test_summarize_returns_the_output_text():
  client = FakeOpenAIClient(SimpleNamespace(output_text="short summary"))
  model, _ = make_model(client)

  summary = model.summarize([{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}])

  assert summary == "short summary"
  assert client.calls[0]["input"] == "user: hi\nassistant: hello"


def test_tool_only_offers_the_known_supplementary_sources():
  model = LanguageModel(FakeOpenAIClient(), "test-model", supplementary_sources)
  enum = model.fetch_tool["parameters"]["properties"]["source_id"]["enum"]

  assert enum == supplementary_sources.ids
