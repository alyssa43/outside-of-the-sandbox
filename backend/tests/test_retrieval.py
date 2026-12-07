from datetime import date

from assistant.answer import Assistant
from assistant.retrieval import Retriever
from sources import catalog

RESPONSE_URL = "https://example.com/openai-findings"

# Rows shaped like search_chunks(): source_id, chunk_index, section, content, rrf_score, vector_rank, bm25_rank
CHUNKS = [
  ("openai-findings", 3, "Timeline > Detection", "Monitoring flagged the traffic.", 0.03, 1, 2),
  ("hugging-face-disclosure", 0, "Summary", "The company reported unauthorized access.", 0.02, 2, None),
  ("openai-findings", 7, "Response", "Evaluations were stopped.", 0.01, None, 1),
]

# Rows shaped like get_source_summaries(): source_id, title, publisher, date_published, url, summary
SUMMARIES = [
  ("hugging-face-disclosure", "Hugging Face disclosure", "Scenario team", date(2026, 7, 16), "https://example.com/hugging-face-disclosure", "The impact account."),
  ("openai-findings", "OpenAI investigation", "Scenario team", date(2026, 8, 26), RESPONSE_URL, "The response account."),
]


class FakeDatabase:
  def __init__(self):
    self.searches = []
    self.summary_requests = []

  def search_chunks(self, query_text, query_embedding, **kwargs):
    self.searches.append((query_text, query_embedding, kwargs))
    return CHUNKS

  def get_source_summaries(self, source_ids):
    self.summary_requests.append(source_ids)
    return SUMMARIES


class FakeEmbedder:
  model = "test-embedding"

  def __init__(self):
    self.inputs = []

  def embed(self, texts):
    self.inputs.append(texts)
    return [[0.1, 0.2, 0.3]]


class RecordingLanguageModel:
  def __init__(self):
    self.questions = []

  def stream_answer(self, system_prompt, history, question):
    self.questions.append(question)
    yield "Answer."


def make_retriever():
  return Retriever(FakeDatabase(), FakeEmbedder(), catalog)


def test_search_embeds_the_query_and_runs_the_hybrid_search():
  retriever = make_retriever()

  chunks = retriever.search("What happened?", top_n=5)

  assert chunks == CHUNKS
  assert retriever.embedder.inputs == [["What happened?"]]
  query_text, query_embedding, options = retriever.database.searches[0]
  assert (query_text, query_embedding) == ("What happened?", [0.1, 0.2, 0.3])
  assert options == {"source_ids": tuple(catalog.citation_labels), "top_n": 5, "candidates": 30, "k": 60}


def test_context_lists_each_source_once_with_its_citation():
  retriever = make_retriever()

  context = retriever.build_context(CHUNKS)

  assert sorted(retriever.database.summary_requests[0]) == ["hugging-face-disclosure", "openai-findings"]
  assert context.startswith("SOURCE SUMMARIES:\n[hugging-face-disclosure] Hugging Face disclosure (Scenario team, published 2026-07-16)")
  assert f"Citation to use for this source: [OpenAI investigation ↗]({RESPONSE_URL})\nThe response account." in context


def test_context_includes_every_passage_in_rank_order():
  context = make_retriever().build_context(CHUNKS)

  passages = context.split("RETRIEVED PASSAGES:\n")[1]
  assert passages == (
    "[openai-findings, chunk 3] Timeline > Detection\nMonitoring flagged the traffic.\n\n"
    "[hugging-face-disclosure, chunk 0] Summary\nThe company reported unauthorized access.\n\n"
    "[openai-findings, chunk 7] Response\nEvaluations were stopped."
  )


def test_assistant_sends_retrieved_context_to_the_model_but_not_to_history(fake_history):
  retriever = make_retriever()
  model = RecordingLanguageModel()
  history = fake_history([{"role": "user", "content": "Who was involved?"}, {"role": "assistant", "content": "..."}])

  list(Assistant(retriever, model).answer_stream(history, "How was it detected?"))

  assert retriever.embedder.inputs == [["Who was involved?\nHow was it detected?"]]
  question = model.questions[0]
  assert question.startswith("SOURCE SUMMARIES:")
  assert "RETRIEVED PASSAGES:" in question and "Monitoring flagged the traffic." in question
  assert question.endswith("\n\nUSER QUESTION:\nHow was it detected?")
  assert history.turns == [("How was it detected?", "Answer.")]
