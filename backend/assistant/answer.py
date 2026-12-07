from contextlib import closing
from datetime import date
from decimal import Decimal

from assistant.conversation import ConversationHistory
from assistant.llm import language_model
from assistant.prompt import SYSTEM_PROMPT, build_system_prompt
from assistant.retrieval import retriever
from kitaru_recording import recorder
from tracing import traces


def passage_reference(chunk):
  """Which source passage a retrieved chunk is; its text is already in the context."""
  if isinstance(chunk, (tuple, list)) and len(chunk) >= 3:
    source_id, chunk_index, section = chunk[:3]
    reference = {"source_id": source_id, "chunk_index": chunk_index, "section": section}
    for name, value in zip(["rrf_score", "vector_rank", "bm25_rank"], chunk[4:7]):
      reference[name] = float(value) if isinstance(value, (int, float, Decimal)) else None
    return reference
  return {"chunk": chunk if isinstance(chunk, str) else type(chunk).__name__}

class Assistant:
  def __init__(self, retriever, language_model, instructions=SYSTEM_PROMPT, prompt_date=None):
    self.retriever = retriever
    self.language_model = language_model
    # Replays set these: an overridden system prompt text, and the original session's date.
    self.instructions = instructions
    self.prompt_date = prompt_date

  def new_history(self):
    return ConversationHistory(self.language_model)

  def answer_stream(self, history, message):
    """Searches the sources for the question, streams the model's answer, then records
    the turn in history."""
    prompt_date = self.prompt_date or date.today()
    recorder.note_input("prompt_date", prompt_date.isoformat())
    system_prompt = build_system_prompt(prompt_date, self.instructions)
    traces.snapshot("System prompt", system_prompt, role="system")
    traces.snapshot("User prompt", message)

    search_query = "\n".join(history.user_questions() + [message])
    with recorder.node("Retrieve context", "span", {"query": search_query},
        input_text_selector="/query", output_text_selector="/context") as step:
      with traces.span("Retrieve context", inputs={"query": search_query}):
        chunks, context = self.retriever.retrieve(search_query)
      step.set_output({"passages": [passage_reference(chunk) for chunk in chunks], "context": context})
    traces.snapshot("RAG data", context, inputs={"chunks": chunks})

    question_with_context = f"{context}\n\nUSER QUESTION:\n{message}"

    answer_parts = []
    with traces.span("Generate answer"):
      with closing(self.language_model.stream_answer(system_prompt, history.as_messages(), question_with_context)) as stream:
        for delta in stream:
          answer_parts.append(delta)
          yield delta

    # Store the plain question/answer (without retrieved context) so past turns stay
    # cheap to keep around as "memory" for future questions.
    history.record_turn(message, "".join(answer_parts))


assistant = Assistant(retriever, language_model)
