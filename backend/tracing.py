"""Optional Raindrop tracing. No traces or conversations are written to Postgres."""
import json
import logging
import os
from contextlib import closing, contextmanager
from contextvars import ContextVar, copy_context
from uuid import uuid4

from dotenv import load_dotenv
from opentelemetry import trace
from opentelemetry.sdk.trace import SpanProcessor

load_dotenv()
logger = logging.getLogger(__name__)
_model_call_label = ContextVar("model_call_label", default=None)
_turn_properties = ContextVar("turn_properties", default=None)
_turn_span = ContextVar("turn_span", default=None)
_turn_display = ContextVar("turn_display", default=None)


def trace_environment():
  value = (os.getenv("TRACE_ENVIRONMENT") or "development").strip().lower()
  return {"local": "development", "dev": "development", "live": "production",
    "prod": "production"}.get(value, value or "development")


class ModelCallLabels(SpanProcessor):
  """Label real model calls and carry the turn's environment onto every span."""
  def on_start(self, span, parent_context=None):
    properties = _turn_properties.get()
    if properties:
      span.set_attributes({
        "environment": properties["environment"],
        "deployment.environment.name": properties["environment"],
        "ai.telemetry.metadata.environment": properties["environment"],
        "app.version": properties["app_version"],
      })
    label = _model_call_label.get()
    if label and span.name in {"openai.response", "openai.embeddings"}:
      purpose, model = label
      span.set_attribute("operation.purpose", purpose)
      span.update_name(f"{purpose} — {model}")


def present_model_span(span):
  """Raindrop's SDK-supported export callback; keep native fields untouched.

  The pinned SDK unfreezes _attributes for this callback before exporting.
  Presentation aliases mirror native usage and give answer messages the plain
  question; the complete provider input remains in gen_ai.input.messages.
  """
  attributes = getattr(span, "_attributes", None)
  if attributes is None or not attributes.get("gen_ai.request.model"):
    return
  for native, alias in [("gen_ai.usage.input_tokens", "ai.usage.prompt_tokens"),
      ("gen_ai.usage.output_tokens", "ai.usage.completion_tokens")]:
    value = attributes.get(native)
    if value is not None:
      attributes[alias] = value
  purpose = attributes.get("operation.purpose")
  if purpose not in {"LLM call", "LLM follow-up", "Summarize conversation"}:
    return
  attributes["ai.operationId"] = "ai.generateText"
  attributes["ai.model.id"] = attributes["gen_ai.request.model"]
  display = _turn_display.get()
  if display is None or purpose == "Summarize conversation":
    return
  for native, alias in [("gen_ai.input.messages", "ai.prompt.messages"),
      ("gen_ai.output.messages", "ai.response.messages")]:
    raw = attributes.get(native)
    if not raw:
      continue
    try:
      originals = json.loads(raw)
      messages = []
      for original in originals:
        message = {"role": original["role"]}
        text = []
        calls = []
        for part in original.get("parts", []):
          if part.get("type") == "text":
            text.append(part.get("content", ""))
          elif part.get("type") == "tool_call":
            call_id = display["call_ids"].get(part.get("id"), part.get("id"))
            calls.append({"id": call_id, "type": "function", "function": {
              "name": part.get("name"), "arguments": json.dumps(part.get("arguments", {}))}})
          elif part.get("type") == "tool_call_response":
            message["tool_call_id"] = part.get("id")
            text.append(part.get("response", ""))
        if text:
          message["content"] = "\n".join(text)
        if calls:
          message["tool_calls"] = calls
        messages.append(message)
      if alias == "ai.prompt.messages":
        for message in reversed(messages):
          if message["role"] == "user":
            message["content"] = display["question"]
            break
        attributes["raindrop.presentation.normalized_prompt"] = True
        attributes["raindrop.presentation.raw_prompt_attribute"] = native
      attributes[alias] = json.dumps(messages, ensure_ascii=False)
    except (ValueError, TypeError, KeyError):
      # Truncated content should retain its native trace rather than failing export.
      continue


def recorded_payload(span, field):
  """Read the SDK's already bounded, content-gated copy of a payload."""
  value = (getattr(span, "attributes", None) or {}).get(f"traceloop.entity.{field}")
  if value is None:
    return None
  try:
    return json.loads(value)
  except (ValueError, TypeError):
    return value  # A truncated SDK field may no longer be valid JSON.


def display_payload(value):
  return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


class RecordedSpan:
  """Keep SDK payloads and the demo's Raindrop presentation fields in sync."""
  def __init__(self, sdk_span, otel_span, *, tool=False, workflow=False):
    self.sdk_span = sdk_span
    self.otel_span = otel_span
    self.tool = tool
    self.workflow = workflow
    self.user_prompt = None

  def record_input(self, value):
    self.sdk_span.record_input(value)
    captured = recorded_payload(self.otel_span, "input")
    if captured is None:
      return
    if self.tool:
      args = captured["args"][0] if isinstance(captured, dict) and captured.get("args") else captured
      self.otel_span.set_attribute("ai.toolCall.args", display_payload(args))
    elif self.workflow and isinstance(captured, dict) and captured.get("args"):
      current_input = captured["args"][0]
      if isinstance(current_input, dict):
        self.user_prompt = current_input.get("message")
        self.show_system_prompt(None)

  def show_system_prompt(self, system_prompt):
    if self.user_prompt is None:
      return
    messages = [{"role": "user", "content": self.user_prompt}]
    if system_prompt is not None:
      messages.insert(0, {"role": "system", "content": system_prompt})
    self.otel_span.set_attribute("ai.prompt.messages", json.dumps(messages, ensure_ascii=False))

  def record_output(self, value):
    self.sdk_span.record_output(value)
    captured = recorded_payload(self.otel_span, "output")
    if captured is None:
      return
    if self.tool:
      self.otel_span.set_attribute("ai.toolCall.result", display_payload(captured))
    elif self.workflow:
      self.otel_span.set_attributes({"ai.response.text": display_payload(captured),
        "ai.response.messages": json.dumps([{"role": "assistant", "content": captured}], ensure_ascii=False)})


class NoopSpan:
  def record_output(self, value):
    pass

class TraceLogger:
  def __init__(self):
    self.client = None

  def open(self):
    if self.client is not None or os.getenv("TRACING_ENABLED", "false").lower() != "true":
      return
    key = os.getenv("RAINDROP_API_KEY")
    if not key:
      logger.warning("RAINDROP_API_KEY is missing; tracing is disabled")
      return
    try:
      from raindrop import Raindrop
      from raindrop.analytics import Instruments

      self.client = Raindrop(
        api_key=key,
        project_id=os.getenv("RAINDROP_PROJECT_ID") or None,
        tracing_enabled=True,
        instruments={Instruments.OPENAI},
        local_workshop_url=None,
        app_git=False,
        span_postprocess_callback=present_model_span,
      )
      trace.get_tracer_provider().add_span_processor(ModelCallLabels())
    except Exception as error:
      logger.warning("Raindrop initialization failed (%s); tracing is disabled", type(error).__name__)

  def close(self):
    if self.client is not None:
      try:
        self.client.shutdown()
      except Exception as error:
        logger.warning("Raindrop shutdown failed (%s)", type(error).__name__)
      finally:
        self.client = None

  @contextmanager
  def span(self, name, inputs=None, *, tool=False, tool_name=None, invoked_by="application", call_id=None, workflow=False):
    if self.client is None:
      yield NoopSpan()
      return
    scope = self.client.tool_span(name) if tool else self.client.task_span(name)
    with scope as sdk_span:
      otel_span = trace.get_current_span()
      span = RecordedSpan(sdk_span, otel_span, tool=tool, workflow=workflow)
      if tool:
        otel_span.set_attributes({"ai.operationId": "ai.toolCall", "ai.toolCall.name": tool_name or name,
          "operation.invoked_by": invoked_by})
        if call_id is not None:
          otel_span.set_attribute("ai.toolCall.id", call_id)
      elif workflow:
        otel_span.set_attribute("ai.operationId", "ai.workflow")
        properties = _turn_properties.get()
        if properties:
          otel_span.set_attribute("ai.telemetry.metadata.raindrop.properties", json.dumps(properties))
      if inputs is not None:
        span.record_input(inputs)
      try:
        yield span
      except Exception as error:
        otel_span.set_attributes({"error.type": type(error).__name__, "error.message": str(error)})
        raise

  def snapshot(self, name, value, *, inputs=None, role=None):
    """A short content span; execution timing belongs to the operation spans."""
    with self.span(name, inputs=inputs) as span:
      span.record_output(value)
      root = _turn_span.get()
      if role == "system" and root is not None and isinstance(span, RecordedSpan):
        root.show_system_prompt(recorded_payload(span.otel_span, "output"))

  @contextmanager
  def model_call(self, purpose, model):
    token = _model_call_label.set((purpose, model))
    try:
      yield
    finally:
      _model_call_label.reset(token)

  def tool_requested(self, call):
    display = _turn_display.get()
    item_id = getattr(call, "id", None)
    if display is not None and item_id:
      display["call_ids"][item_id] = call.call_id

  def stream(self, stream, *, session_id, visitor_id, message, history, suggestion_id=None):
    """One interaction per answer, grouped into a conversation by session ID."""
    def capture():
      if self.client is None:
        with closing(stream):
          yield from stream
        return
      properties = {
        "environment": trace_environment(),
        "answer_kind": "suggested" if suggestion_id else "generated",
        "suggestion_id": suggestion_id or "",
        "app_version": os.getenv("APP_VERSION", ""),
      }
      properties_token = _turn_properties.set(properties)
      display_token = _turn_display.set({"question": message, "call_ids": {}})
      try:
        interaction = self.client.begin(
          user_id=f"visitor:{visitor_id}", event="assistant.turn", event_id=str(uuid4()),
          convo_id=session_id, input=message, properties=properties,
        )
        parts = []
        status = "cancelled"
        try:
          with self.span("Assistant turn", inputs={"message": message, "history": history}, workflow=True) as span:
            root_token = _turn_span.set(span)
            try:
              if suggestion_id:
                self.snapshot("User prompt", message)
              try:
                # Close suspended child spans before recording the final output.
                with closing(stream):
                  for delta in stream:
                    parts.append(delta)
                    yield delta
                status = "completed"
              except Exception as error:
                status = "error"
                properties["error_type"] = type(error).__name__
                raise
              finally:
                output = "".join(parts)
                span.record_output(output)
                self.snapshot("Prewritten response" if suggestion_id else "LLM response",
                  output, inputs={"status": status})
            finally:
              _turn_span.reset(root_token)
        finally:
          interaction.finish(output="".join(parts), properties={**properties, "status": status})
      finally:
        _turn_display.reset(display_token)
        _turn_properties.reset(properties_token)

    # Starlette may advance a synchronous stream on different worker threads.
    # Keep each answer's SDK context intact, and out of other requests' contexts.
    context = copy_context()
    recording = capture()
    try:
      while True:
        try:
          delta = context.run(next, recording)
        except StopIteration:
          return
        yield delta
    finally:
      context.run(recording.close)


traces = TraceLogger()
