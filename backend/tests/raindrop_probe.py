"""Verify the real SDK's trace tree using synthetic data and blocked networks."""
import json
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# Keep local .env credentials and external services out of this subprocess.
os.environ.update(OPENAI_API_KEY="test-key", DATABASE_URL="", DATABASE_URL_POOLED="",
  TRACING_ENABLED="true", RAINDROP_API_KEY="test-raindrop-key", RAINDROP_PROJECT_ID="test-project")

import httpx
import requests
from openai import OpenAI
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from raindrop import Raindrop

from assistant.answer import Assistant
from assistant.conversation import ConversationHistory
from assistant.llm import LanguageModel, SUMMARY_INSTRUCTIONS
from assistant.retrieval import Retriever
from assistant.supplementary import SupplementarySources
from embeddings import Embedder
from tracing import TraceLogger


def blocked(*args, **kwargs):
  raise AssertionError("Unexpected network in Raindrop probe")


posted = []
def delivered(self, method, url, **kwargs):
  posted.append(kwargs.get("json"))
  response = requests.Response()
  response.status_code = 200
  response._content = b'{}'
  return response


def response_data(output, text="hello", response_id="resp_test"):
  return {"id": response_id, "object": "response", "created_at": 0, "status": "completed",
    "model": "test-model", "output": output, "output_text": text,
    "usage": {"input_tokens": 2, "output_tokens": 1, "total_tokens": 3,
      "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}


GOLDEN_TREE = Path(__file__).with_name("golden") / "raindrop_tool_turn.json"
# A fresh uuid4 per answer (tracing.py), so the golden tree leaves its value out.
VOLATILE_ATTRIBUTES = {"traceloop.association.properties.event_id"}
# Hold the run's environment name, which test_tracing.py varies; checked exactly above,
# so the golden tree stores a placeholder in place of the name.
ENVIRONMENT_ATTRIBUTES = {"environment", "deployment.environment.name",
  "ai.telemetry.metadata.environment", "ai.telemetry.metadata.raindrop.properties"}


def span_tree(spans, root, environment):
  """Nested name/kind/status/attributes for root and its descendants, children in start order."""
  children = {}
  for span in spans:
    if span.parent is not None:
      children.setdefault(span.parent.span_id, []).append(span)

  def stable(key, value):
    if key in VOLATILE_ATTRIBUTES:
      return "<varies>"
    if key in ENVIRONMENT_ATTRIBUTES and isinstance(value, str):
      return value.replace(environment, "<environment>")
    return value

  def node(span):
    attributes = {key: stable(key, value) for key, value in sorted(span.attributes.items())}
    return {
      "name": span.name, "kind": span.kind.name, "status": span.status.status_code.name,
      "attributes": {key: list(value) if isinstance(value, tuple) else value for key, value in attributes.items()},
      "children": [node(child) for child in sorted(children.get(span.context.span_id, []),
        key=lambda child: child.start_time)],
    }
  return node(root)


def exercise():
  exporter = InMemorySpanExporter()
  service = TraceLogger()
  # Exercise the same client initialization and label processor as production.
  with patch("raindrop.Raindrop", side_effect=lambda **kwargs:
      Raindrop(**kwargs, exporter=exporter, disable_batch=True)):
    service.open()
  client = service.client
  assert client is not None
  import assistant.answer
  import assistant.llm
  import assistant.retrieval
  import embeddings
  for module in [assistant.answer, assistant.llm, assistant.retrieval, embeddings]:
    module.traces = service

  message = {"type": "message", "id": "msg_test", "role": "assistant", "status": "completed",
    "content": [{"type": "output_text", "text": "hello", "annotations": [], "logprobs": []}]}
  call = {"type": "function_call", "id": "fc_test", "call_id": "call_test",
    "name": "fetch_supplementary_source", "arguments": '{"source_id":"test-source"}',
    "status": "completed"}
  requests_seen = []
  bodies = []

  class SSE(httpx.SyncByteStream):
    closed = False
    def __init__(self, events):
      self.events = events
    def __iter__(self):
      for event in self.events:
        yield f"data: {json.dumps(event)}\n\n".encode()
    def close(self):
      self.closed = True

  def respond(request):
    payload = json.loads(request.content)
    requests_seen.append((request.url.path, payload))
    response_id = f"resp_{len(requests_seen)}"
    if request.url.path.endswith("embeddings"):
      return httpx.Response(200, json={"object": "list", "model": "test-embedding",
        "data": [{"object": "embedding", "embedding": [0.1, 0.2], "index": 0}],
        "usage": {"prompt_tokens": 2, "total_tokens": 2}})
    if not payload.get("stream"):
      return httpx.Response(200, json=response_data([{**message,
        "content": [{"type": "output_text", "text": "summary", "annotations": []}]}], "summary", response_id))
    last_input = payload["input"][-1]
    needs_tool = last_input.get("content", "").endswith("Need more?")
    if needs_tool:
      events = [{"type": "response.output_item.done", "item": call,
        "output_index": 0, "sequence_number": 1},
        {"type": "response.completed", "sequence_number": 2, "response": response_data([call], "", response_id)}]
    else:
      events = [{"type": "response.output_text.delta", "delta": "hello", "item_id": "msg_test",
        "content_index": 0, "output_index": 0, "sequence_number": 1},
        {"type": "response.completed", "sequence_number": 2, "response": response_data([message], response_id=response_id)}]
    body = SSE(events)
    bodies.append(body)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=body)

  # Typed like real database rows: NUMERIC scores are Decimal and DATE is date.
  chunks = [("test-source", 0, "Evidence", "saved passage", Decimal("0.0327868852459016393"), 1, 1)]
  class Database:
    def search_chunks(self, *args, **kwargs):
      assert kwargs["source_ids"] == ("test-source",)
      return chunks
    def get_source_summaries(self, source_ids):
      return [("test-source", "Test source", "Test publisher", date(2026, 10, 23),
        "https://example.test/source", "source summary")]

  with httpx.Client(transport=httpx.MockTransport(respond)) as http:
    with OpenAI(api_key="test-openai-key", http_client=http, max_retries=0) as sdk:
      sources = SupplementarySources({"test-source": {"label": "Test source"}})
      sources.fetch = lambda _: "tool result"
      model = LanguageModel(sdk, "test-model", sources)
      catalog = SimpleNamespace(
        citation_labels={"test-source": "Test source"},
        citation=lambda *args: "[Test source ↗](https://example.test/source)",
      )
      retriever = Retriever(Database(), Embedder(sdk, "test-embedding"), catalog)
      app = Assistant(retriever, model)
      context = retriever.format_context(chunks, Database().get_source_summaries([]))

      def turn(question, session_id="shared-chat", history=None):
        history = history or ConversationHistory(model)
        return service.stream(app.answer_stream(history, question), session_id=session_id, visitor_id="shared-visitor",
          message=question, history=history.as_messages())

      with patch("assistant.answer.build_system_prompt", return_value="system instructions"):
        streams = [turn("question") for _ in range(2)]
        # Resume and close on different threads, as Starlette can do. Two
        # interleaved answers must retain their own parents without leaking one.
        def advance(stream):
          value = next(stream, None)
          assert not trace.get_current_span().get_span_context().is_valid
          return value
        def close(stream):
          stream.close()
          assert not trace.get_current_span().get_span_context().is_valid
        with ThreadPoolExecutor(max_workers=1) as first, ThreadPoolExecutor(max_workers=1) as second:
          for stream in streams:
            assert first.submit(advance, stream).result() == "hello"
          assert second.submit(advance, streams[0]).result() is None
          second.submit(close, streams[1]).result()

        history = ConversationHistory(model)
        history.messages = [{"role": "user", "content": "earlier"},
          {"role": "assistant", "content": "reply"}]
        with patch("assistant.conversation.SUMMARY_TOKEN_THRESHOLD", 0), \
            patch("assistant.conversation.TURNS_TO_KEEP_AFTER_SUMMARY", 1):
          assert list(turn("Need more?", "tool-chat", history)) == ["hello"]
        assert history.messages[0]["content"] == "Summary of the earlier conversation:\nsummary"

      def failing():
        with service.span("Generate answer"):
          with service.span("Failing application step", tool=True):
            yield "partial"
            raise RuntimeError("synthetic failure")
      failed = service.stream(failing(), session_id="other-chat", visitor_id="shared-visitor", message="q", history=[])
      assert next(failed) == "partial"
      try:
        next(failed)
        raise AssertionError("Expected the original stream failure")
      except RuntimeError:
        pass
      assert not trace.get_current_span().get_span_context().is_valid
      assert list(service.stream((text for text in ["prewritten"]), session_id="suggested-chat", visitor_id="shared-visitor",
        message="suggested question", history=[], suggestion_id="suggestion")) == ["prewritten"]

  client.flush()
  spans = exporter.get_finished_spans()
  assert all(b.closed for b in bodies)
  roots = [s for s in spans if s.name == "Assistant turn.task"]
  assert len(roots) == 5, [s.name for s in spans]
  assert len({s.context.trace_id for s in roots}) == 5
  root_ids = {s.context.span_id for s in roots}
  by_name = lambda name: [s for s in spans if s.name == name]
  output_of = lambda span: json.loads(span.attributes["traceloop.entity.output"])

  # Content spans are root children and hold the original, separate values.
  for name, count in [("System prompt.task", 3), ("User prompt.task", 4),
      ("RAG data.task", 3), ("LLM response.task", 4), ("Prewritten response.task", 1)]:
    content_spans = by_name(name)
    assert len(content_spans) == count, (name, [s.name for s in spans])
    assert all(s.parent.span_id in root_ids for s in content_spans)
  assert all(output_of(s) == "system instructions" for s in by_name("System prompt.task"))
  assert sorted(output_of(s) for s in by_name("User prompt.task")) == [
    "Need more?", "question", "question", "suggested question"]
  assert all(output_of(s) == context for s in by_name("RAG data.task"))
  assert sorted(output_of(s) for s in by_name("LLM response.task")) == ["hello", "hello", "hello", "partial"]
  assert output_of(by_name("Prewritten response.task")[0]) == "prewritten"
  response_states = [json.loads(s.attributes["traceloop.entity.input"])["args"][0]["status"]
    for s in by_name("LLM response.task")]
  assert sorted(response_states) == ["cancelled", "completed", "completed", "error"]

  # Labels belong to actual native model spans, preserving usage and model data.
  models = [s for s in spans if s.attributes.get("gen_ai.request.model")]
  assert len(models) == 8, [s.name for s in spans]
  for name, count in [("Create search embedding — test-embedding", 3),
      ("LLM call — test-model", 3), ("LLM follow-up — test-model", 1),
      ("Summarize conversation — test-model", 1)]:
    assert len(by_name(name)) == count, (name, [s.name for s in spans])
  assert {s.context.span_id for s in models} == {s.context.span_id for s in spans
    if " — test-model" in s.name or " — test-embedding" in s.name}
  assert any(s.attributes.get("gen_ai.usage.input_tokens") == 2 for s in models)
  assert all(s.attributes.get("ai.usage.prompt_tokens") == 2 for s in models
    if "gen_ai.usage.input_tokens" in s.attributes)
  for span in [*by_name("LLM call — test-model"), *by_name("LLM follow-up — test-model")]:
    messages = json.loads(span.attributes["ai.prompt.messages"])
    assert "SOURCE SUMMARIES:" not in str(messages)
    assert "SOURCE SUMMARIES:" in span.attributes["gen_ai.input.messages"]
    assert span.attributes["raindrop.presentation.raw_prompt_attribute"] == "gen_ai.input.messages"
  tool_request = next(s for s in by_name("LLM call — test-model")
    if "call_test" in s.attributes.get("ai.response.messages", ""))
  displayed_output = json.loads(tool_request.attributes["ai.response.messages"])
  assert displayed_output[0]["tool_calls"][0]["id"] == "call_test"
  retrieval_ids = {s.context.span_id for s in by_name("Retrieve context.task")}
  generate_ids = {s.context.span_id for s in by_name("Generate answer.task")}
  assert all(s.parent.span_id in retrieval_ids for s in
    [*by_name("Create search embedding — test-embedding"), *by_name("Search source passages (application).tool"),
     *by_name("Load source summaries (application).tool"), *by_name("Build RAG context (application).tool")])
  assert all(s.parent.span_id in generate_ids for s in
    [*by_name("LLM call — test-model"), *by_name("LLM follow-up — test-model")])
  tool = by_name("Fetch supplementary source — Test source.tool")
  assert len(tool) == 1 and tool[0].parent.span_id in generate_ids
  assert output_of(tool[0]) == "tool result"
  assert tool[0].attributes["ai.operationId"] == "ai.toolCall"
  assert tool[0].attributes["ai.toolCall.name"] == "fetch_supplementary_source"
  assert json.loads(tool[0].attributes["ai.toolCall.args"]) == {"source_id": "test-source"}
  assert tool[0].attributes["ai.toolCall.result"] == "tool result"
  assert tool[0].attributes["operation.invoked_by"] == "model"
  assert tool[0].attributes["ai.toolCall.id"] == "call_test"
  for name in ["Search source passages", "Load source summaries", "Build RAG context"]:
    operations = by_name(f"{name} (application).tool")
    assert len(operations) == 3
    assert all(s.attributes["ai.operationId"] == "ai.toolCall" for s in operations)
    assert all(s.attributes["operation.invoked_by"] == "application" for s in operations)
    assert all("ai.toolCall.args" in s.attributes and "ai.toolCall.result" in s.attributes for s in operations)
  failed_tool = by_name("Failing application step.tool")[0]
  assert failed_tool.status.status_code.name == "ERROR"
  assert failed_tool.attributes["error.message"] == "synthetic failure"
  assert "ai.toolCall.result" not in failed_tool.attributes
  # The parent workflow has the readable conversation; native model prompts
  # still contain the complete, unchanged RAG-augmented request.
  for root in roots:
    messages = json.loads(root.attributes["ai.prompt.messages"])
    assert "SOURCE SUMMARIES" not in str(messages)
    if root.context.trace_id in {s.context.trace_id for s in by_name("System prompt.task")}:
      assert messages[0] == {"role": "system", "content": "system instructions"}
    assert messages[-1]["role"] == "user"
    assert root.attributes["ai.operationId"] == "ai.workflow"
    assert root.attributes["ai.response.text"] == output_of(root)
  span_by_id = {s.context.span_id: s for s in spans}
  for span in spans:
    if span.parent:
      parent = span_by_id[span.parent.span_id]
      assert parent.start_time <= span.start_time <= span.end_time <= parent.end_time
  expected_environment = os.getenv("PROBE_EXPECTED_ENVIRONMENT", "development")
  assert all(s.attributes["environment"] == expected_environment for s in spans)
  assert all(s.attributes["deployment.environment.name"] == expected_environment for s in spans)
  assert all(json.loads(s.attributes["ai.telemetry.metadata.raindrop.properties"])["environment"] == expected_environment
    for s in roots)
  assert all(s.context.trace_id in {r.context.trace_id for r in roots} for s in spans)
  assert all(s.attributes.get("raindrop.project_id") == "test-project" for s in spans)
  assert all(s.attributes.get("traceloop.association.properties.user_id") == "visitor:shared-visitor" for s in spans)
  assert {s.attributes.get("traceloop.association.properties.convo_id") for s in roots} == {
    "shared-chat", "tool-chat", "other-chat", "suggested-chat"}
  assert "test-openai-key" not in str([dict(s.attributes) for s in spans])

  # Tracing separation never changes the real provider payload, history, or tools.
  responses = [body for path, body in requests_seen if path.endswith("responses")]
  answer_requests = [body for body in responses if body.get("stream")]
  assert len(answer_requests) == 4
  for body in answer_requests:
    assert body["instructions"] == "system instructions"
    question = next(item for item in reversed(body["input"]) if item.get("role") == "user")
    plain_question = "Need more?" if "Need more?" in question["content"] else "question"
    assert question["role"] == "user"
    assert question["content"] == f"{context}\n\nUSER QUESTION:\n{plain_question}"
    # OpenAI's SDK makes the default message type explicit in follow-up inputs.
    assert question.get("type") in {None, "message"}
  initial_tool = next(body for body in answer_requests if body["input"][-1].get("content", "").endswith("Need more?"))
  assert initial_tool["input"][:2] == [{"role": "user", "content": "earlier"},
    {"role": "assistant", "content": "reply"}]
  assert initial_tool["tools"] == [model.fetch_tool]
  follow_up = answer_requests[-1]
  assert "tools" not in follow_up
  assert follow_up["input"][-1] == {"type": "function_call_output", "call_id": "call_test", "output": "tool result"}
  summary = next(body for body in responses if not body.get("stream"))
  assert summary["instructions"] == SUMMARY_INSTRUCTIONS
  assert summary["input"] == "user: earlier\nassistant: reply"

  assert posted, "Interaction event delivery was not exercised"
  wire = json.dumps(posted)
  assert "shared-chat" in wire and "partial" in wire and "hello" in wire
  for status in ["completed", "cancelled", "error"]:
    assert f'"status": "{status}"' in wire, wire
  assert f'"environment": "{expected_environment}"' in wire

  # The whole span tree of the tool-using turn, pinned to what it was before replay
  # support: names, nesting, sibling order, status, and every stable attribute.
  tool_root = next(r for r in roots if r.attributes.get("traceloop.association.properties.convo_id") == "tool-chat")
  tree = span_tree([s for s in spans if s.context.trace_id == tool_root.context.trace_id], tool_root,
    expected_environment)
  if os.getenv("PROBE_WRITE_GOLDEN") == "1":
    GOLDEN_TREE.write_text(json.dumps(tree, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
  assert tree == json.loads(GOLDEN_TREE.read_text()), json.dumps(tree, indent=2, ensure_ascii=False)

  # Canonical display attributes must honor the SDK's content-capture switch.
  exporter.clear()
  def private_content():
    service.snapshot("System prompt", "private instructions", role="system")
    with service.span("Private step", inputs={"query": "private query"}, tool=True) as span:
      span.record_output("private tool result")
    yield "private response"
  with patch.dict(os.environ, {"TRACELOOP_TRACE_CONTENT": "false"}):
    assert list(service.stream(private_content(), session_id="private-chat", visitor_id="private-visitor",
      message="private question", history=[])) == ["private response"]
  private_spans = exporter.get_finished_spans()
  assert private_spans
  assert all(not any(key in s.attributes for key in ["ai.toolCall.args", "ai.toolCall.result",
    "ai.prompt.messages", "ai.response.text", "ai.response.messages"]) for s in private_spans)
  service.close()
  print(json.dumps({"verified": True, "model_spans": len(models), "root_spans": len(roots)}))


with patch.object(socket.socket, "connect", blocked), patch.object(requests.Session, "request", delivered):
  exercise()
