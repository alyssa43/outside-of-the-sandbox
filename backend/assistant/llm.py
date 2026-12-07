import json
import logging
import os

from dotenv import load_dotenv
from openai import OpenAI, Timeout

from assistant.supplementary import UNAVAILABLE_RESULT, supplementary_sources
from kitaru_recording import ReplayError, recorder, usage
from tracing import traces

load_dotenv()

logger = logging.getLogger(__name__)

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
MODEL = "gpt-5.6-luna"
# The SDK defaults to a 10-minute timeout with 2 retries, which could keep a stalled
# answer (and its session claim in server/sessions.py) alive for half an hour. For a
# streamed response the read timeout is the longest gap allowed between chunks, so it's
# generous enough for the model to think before its first token.
TIMEOUT = Timeout(120.0, connect=10.0)

SUMMARY_INSTRUCTIONS = """
Summarize the conversation below between a user and an AI assistant that explains the
fictional AI agent containment exercise. Preserve every fact, attribution,
and unresolved question the user raised, since the assistant will rely on this summary
in place of the full conversation to keep answering with the right context. Write the
summary as a short paragraph, not a transcript.
"""

def restore_fetch_result(value):
  """A recorded or static fetch result, checked to be what fetch() returns: text."""
  if not isinstance(value, str):
    raise ReplayError("fetch_supplementary_source: a recorded or static result must be text, "
      f"not {type(value).__name__}")
  return value


class LanguageModel:
  def __init__(self, client, model, supplementary_sources, model_params=None):
    self.client = client
    self.model = model
    self.supplementary_sources = supplementary_sources
    # Extra Responses API parameters for every call; only replays set them.
    self.model_params = dict(model_params or {})
    # Lets the LLM access a secondary resource when the primary ones aren't enough
    self.fetch_tool = {
      "type": "function",
      "name": "fetch_supplementary_source",
      "description": (
        "Fetches the full text of one specific supplementary source that is not part of "
        "the primary retrieved evidence. Use this only when SOURCE SUMMARIES and "
        "RETRIEVED PASSAGES don't contain enough information to answer the user's "
        "question. These are independent, secondary commentary, not primary accounts "
        "from the exercise brief, response notes, or control review."
      ),
      "parameters": {
        "type": "object",
        "properties": {
          "source_id": {
            "type": "string",
            "enum": supplementary_sources.ids,
            "description": "Which supplementary source to fetch.",
          },
        },
        "required": ["source_id"],
        "additionalProperties": False,
      },
      "strict": True,
    }

  def stream_answer(self, system_prompt, history, question):
    """Ask a question given prior conversation turns (without retrieved context) plus the
    current, context-augmented question, yielding the answer as it's generated instead of
    waiting for the full response.

    Runs a bounded, at-most-2-call tool loop: the model is first offered
    fetch_supplementary_source; if it asks for one or both of the two known
    supplementary sources instead of answering directly, those are fetched, fed back,
    and exactly one more call is made — this time without `tools`, so the model is
    forced to produce a final textual answer rather than looping indefinitely."""
    input_items = [*history, {"role": "user", "content": question}]

    function_calls = []
    first_output = []
    streamed_text = False
    text_parts = []

    with recorder.node("LLM call", "llm_call",
        {"instructions": system_prompt, "input": input_items, "tools": [self.fetch_tool["name"]]},
        requested_model=self.model, model_provider="openai", model_params=self.model_params or None,
        system_prompt_selector="/instructions", output_text_selector="/text") as model_step:
      with traces.model_call("LLM call", self.model):
        stream = self.client.responses.create(
          model=self.model,
          instructions=system_prompt,
          input=input_items,
          tools=[self.fetch_tool],
          stream=True,
          **self.model_params,
        )

      try:
        for event in stream:
          if event.type == "response.output_text.delta":
            streamed_text = True
            text_parts.append(event.delta)
            yield event.delta
          elif event.type == "response.output_item.done" and event.item.type == "function_call":
            traces.tool_requested(event.item)
            function_calls.append(event.item)
          elif event.type == "response.completed":
            first_output = event.response.output
            model_step.update(model=getattr(event.response, "model", None), tokens=usage(event.response))
      finally:
        if hasattr(stream, "close"):
          stream.close()
        model_step.set_output({"text": "".join(text_parts), "tool_calls": [
          {"call_id": item.call_id, "name": item.name, "arguments": item.arguments} for item in function_calls]})

    if not function_calls:
      return

    logger.info("model requested %d supplementary-source fetch(es)", len(function_calls))

    # The prompt asks the model to decide on a fetch before writing, but if it already
    # streamed some text, that text is on the reader's screen. Separate it from what
    # follows, and send back the first response's whole output (its text, reasoning and
    # calls, not only the calls) so the model continues from what it already said
    # instead of starting a second answer.
    if streamed_text:
      yield "\n\n"

    follow_up_input = [
      *input_items,
      *(
        first_output or (
          {"type": "function_call", "call_id": call.call_id, "name": call.name, "arguments": call.arguments}
          for call in function_calls
        )
      ),
      *(
        {
          "type": "function_call_output",
          "call_id": call.call_id,
          "output": self.fetch_source(json.loads(call.arguments).get("source_id"), call_id=call.call_id),
        }
        for call in function_calls
      ),
    ]

    text_parts = []
    tool_results = [item for item in follow_up_input
      if isinstance(item, dict) and item.get("type") == "function_call_output"]

    with recorder.node("LLM follow-up", "llm_call",
        {"instructions": system_prompt, "input": input_items,
          "prior_output": "the LLM call step's text and tool_calls", "tool_results": tool_results},
        requested_model=self.model, model_provider="openai", model_params=self.model_params or None,
        system_prompt_selector="/instructions", output_text_selector="/text") as model_step:
      with traces.model_call("LLM follow-up", self.model):
        final_stream = self.client.responses.create(
          model=self.model,
          instructions=system_prompt,
          input=follow_up_input,
          stream=True,
          **self.model_params,
        )

      try:
        for event in final_stream:
          if event.type == "response.output_text.delta":
            text_parts.append(event.delta)
            yield event.delta
          elif event.type == "response.completed":
            model_step.update(model=getattr(event.response, "model", None), tokens=usage(event.response))
      finally:
        if hasattr(final_stream, "close"):
          final_stream.close()
        model_step.set_output({"text": "".join(text_parts)})

  def fetch_source(self, source_id, *, call_id=None):
    source_label = self.supplementary_sources.label(source_id)

    def fetch():
      with traces.span(f"Fetch supplementary source — {source_label}",
          inputs={"source_id": source_id}, tool=True, tool_name="fetch_supplementary_source",
          invoked_by="model", call_id=call_id) as span:
        result = self.supplementary_sources.fetch(source_id)
        span.record_output(result)
        return result

    return recorder.tool("fetch_supplementary_source", {"source_id": source_id}, fetch,
      node_name=f"Fetch supplementary source — {source_label}",
      metadata={"call_id": call_id} if call_id else {},
      restore=restore_fetch_result, error_result=lambda: UNAVAILABLE_RESULT)

  def summarize(self, messages):
    transcript = "\n".join(f"{message['role']}: {message['content']}" for message in messages)

    with recorder.node("Summarize conversation", "llm_call",
        {"instructions": SUMMARY_INSTRUCTIONS, "input": transcript},
        requested_model=self.model, model_provider="openai", model_params=self.model_params or None,
        system_prompt_selector="/instructions", input_text_selector="/input",
        output_text_selector="/text") as model_step:
      with traces.model_call("Summarize conversation", self.model):
        response = self.client.responses.create(
          model=self.model,
          instructions=SUMMARY_INSTRUCTIONS,
          input=transcript,
          **self.model_params,
        )
      model_step.update(model=getattr(response, "model", None), tokens=usage(response))
      model_step.set_output({"text": response.output_text})

    return response.output_text


language_model = LanguageModel(
  OpenAI(api_key=OPENAI_API_KEY, timeout=TIMEOUT, max_retries=1) if OPENAI_API_KEY else None,
  MODEL,
  supplementary_sources,
)
