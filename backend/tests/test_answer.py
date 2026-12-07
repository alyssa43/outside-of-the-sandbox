import pytest

from assistant.answer import Assistant


class FakeRetriever:
  def __init__(self):
    self.queries = []

  def retrieve(self, query):
    self.queries.append(query)
    return ["chunk"], "RETRIEVED CONTEXT"


class FakeLanguageModel:
  def __init__(self, parts):
    self.parts = parts
    self.calls = []

  def stream_answer(self, system_prompt, history, question):
    self.calls.append((history, question))
    yield from self.parts


def test_streams_the_answer_and_records_the_plain_turn(fake_history):
  model = FakeLanguageModel(["An ", "answer."])
  assistant = Assistant(FakeRetriever(), model)
  history = fake_history()

  assert list(assistant.answer_stream(history, "What happened?")) == ["An ", "answer."]

  # The model sees the retrieved context, but history keeps only the plain question.
  _, question = model.calls[0]
  assert "RETRIEVED CONTEXT" in question and question.endswith("What happened?")
  assert history.turns == [("What happened?", "An answer.")]


def test_search_includes_earlier_questions(fake_history):
  retriever = FakeRetriever()
  assistant = Assistant(retriever, FakeLanguageModel(["ok"]))
  history = fake_history([{"role": "user", "content": "Who was involved?"}, {"role": "assistant", "content": "..."}])

  list(assistant.answer_stream(history, "And then?"))

  assert retriever.queries == ["Who was involved?\nAnd then?"]


def test_nothing_is_recorded_if_the_stream_fails(fake_history):
  class FailingModel:
    def stream_answer(self, *args):
      yield "partial"
      raise RuntimeError("stream dropped")

  history = fake_history()
  stream = Assistant(FakeRetriever(), FailingModel()).answer_stream(history, "q")

  with pytest.raises(RuntimeError):
    list(stream)

  assert history.turns == []
