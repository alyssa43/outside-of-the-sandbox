"""Optional Kitaru recording, independent of tracing.py and Raindrop.

Each /chat answer becomes one Kitaru session. Steps are collected in memory while the
answer streams, then a background thread sends the finished session. Recording fails
open: a missing configuration, an unreachable server, a full queue, or a failed request
only logs a warning and never changes the answer the user receives.

The same steps drive replays (kitaru_replay.py): inside a replay, each tool call goes
through the replay's tool policy instead of always running live.
"""
import asyncio
import json
import logging
import os
import queue
import threading
import time
from contextlib import closing, contextmanager
from contextvars import ContextVar, copy_context
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

AGENT_NAME = "outside-the-sandbox-assistant"
# v2 records search as a search_documents tool call and puts prompt_date and answer_kind
# in the session inputs, which is what a replay needs. v1 sessions can't be replayed.
AGENT_VERSION = 2
FRAMEWORK = "custom-fastapi-openai"
ADAPTER_VERSION = "outside-the-sandbox/2"
REQUEST_TIMEOUT_SECONDS = 5.0
QUEUE_SIZE = 100
SHUTDOWN_WAIT_SECONDS = 5.0
NODE_BATCH_SIZE = 500

MAX_STRING = 60_000
MAX_ITEMS = 200
MAX_DEPTH = 8

_current_turn = ContextVar("kitaru_turn", default=None)
_current_replay = ContextVar("kitaru_replay", default=None)
_STOP = object()


def now():
  return datetime.now(timezone.utc)


def bounded(value, depth=0, cut=None):
  """A JSON-safe copy with capped strings, collections, and depth; never str(object).
  Anything shortened or left out is noted in `cut` when a list is passed."""
  if value is None or isinstance(value, (bool, int, float)):
    return value
  if isinstance(value, str):
    if len(value) <= MAX_STRING:
      return value
    _note_cut(cut)
    return value[:MAX_STRING] + f"… [truncated {len(value) - MAX_STRING} chars]"
  if depth >= MAX_DEPTH:
    _note_cut(cut)
    return "[omitted: too deep]"
  if isinstance(value, dict):
    items = list(value.items())
    result = {str(key): bounded(item, depth + 1, cut) for key, item in items[:MAX_ITEMS]}
    if len(items) > MAX_ITEMS:
      _note_cut(cut)
      result["…"] = f"[{len(items) - MAX_ITEMS} more keys omitted]"
    return result
  if isinstance(value, (list, tuple)):
    result = [bounded(item, depth + 1, cut) for item in value[:MAX_ITEMS]]
    if len(value) > MAX_ITEMS:
      _note_cut(cut)
      result.append(f"[{len(value) - MAX_ITEMS} more items omitted]")
    return result
  _note_cut(cut)
  return f"[unrecorded {type(value).__name__}]"


def _note_cut(cut):
  if cut is not None:
    cut.append(True)


def bounded_copy(value):
  """bounded(value), and whether anything had to be shortened or left out."""
  cut = []
  return bounded(value, cut=cut), bool(cut)


def usage(response):
  """Token counts from an OpenAI response's usage, if the response carries one."""
  data = getattr(response, "usage", None)
  if data is None:
    return None
  tokens = {
    "input_tokens": getattr(data, "input_tokens", None),
    "output_tokens": getattr(data, "output_tokens", None),
    "cached_input_tokens": getattr(getattr(data, "input_tokens_details", None), "cached_tokens", None),
    "reasoning_tokens": getattr(getattr(data, "output_tokens_details", None), "reasoning_tokens", None),
  }
  tokens = {key: value for key, value in tokens.items() if isinstance(value, int)}
  return tokens or None


class Node:
  """One recorded step. Fields mirror Kitaru's session node create request."""
  def __init__(self, turn, external_id, parent, node_type, name, inputs, fields):
    self.turn = turn
    recorded_inputs, cut = bounded_copy(inputs)
    self.data = {
      "external_id": external_id, "parent_external_id": parent, "node_type": node_type,
      "name": name, "status": "in_progress", "started_at": now(), "inputs": recorded_inputs,
      # Kitaru never reuses a tool result whose recording was shortened.
      "outputs": None, "attributes": {"inputs_bounded": True} if cut else {}, **fields,
    }

  @property
  def external_id(self):
    return self.data["external_id"]

  def update(self, **fields):
    self.data.update(fields)

  def set_output(self, value):
    self.data["outputs"], cut = bounded_copy(value)
    if cut:
      self.mark_output_incomplete()

  def mark_output_incomplete(self):
    """Flags the output as not fully recorded, so Kitaru never reuses it in a replay."""
    self.data["attributes"] = {**self.data["attributes"], "outputs_bounded": True}

  def finish(self, *, status="completed", error=None):
    if self.data["status"] == "in_progress":
      self.data.update(status=status, error=error, ended_at=now())


class NullNode:
  external_id = None

  def update(self, **fields):
    pass

  def set_output(self, value):
    pass

  def mark_output_incomplete(self):
    pass


class Turn:
  """In-memory record of one answer; only touched by that answer's stream."""
  def __init__(self, *, conversation_id, message, history, suggestion_id):
    self.started_at = now()
    self.conversation_id = conversation_id
    self.suggestion_id = suggestion_id
    self.inputs = {"question": message, "history": history,
      "answer_kind": "suggested" if suggestion_id else "generated"}
    self.nodes = []
    self.stack = []
    self.root = self.start("Assistant turn", "span", self.inputs, parent=None,
      input_text_selector="/question")

  def set_input(self, name, value):
    """Adds an input only known once the answer starts, such as the prompt date."""
    self.inputs[name] = value
    self.root.data["inputs"] = bounded(self.inputs)

  def start(self, name, node_type, inputs, parent="current", **fields):
    if parent == "current":
      parent = self.stack[-1].external_id if self.stack else self.root.external_id
    node = Node(self, f"n{len(self.nodes)}", parent, node_type, name, inputs, fields)
    self.nodes.append(node)
    return node

  def finish(self, answer, status, error_type=None):
    error = None
    if status == "error":
      error = f"Answer failed: {error_type}"
    elif status == "cancelled":
      error = "Cancelled: the stream closed before the answer finished"
    for node in self.nodes[1:]:
      node.finish(status="failed", error=error or "Step did not finish")  # only unfinished steps
    self.root.data.update(status="completed" if status == "completed" else "failed", error=error,
      ended_at=now(), outputs=bounded({"answer": answer}), output_text_selector="/answer")
    return {
      "origin": "recorded",
      "started_at": self.started_at,
      "ended_at": self.root.data["ended_at"],
      "status": "completed" if status == "completed" else "failed",
      "error": error,
      "name": bounded(self.inputs["question"] or "")[:120],
      "inputs": bounded(self.inputs),
      "outputs": bounded({"answer": answer}),
      "metadata": {
        "conversation_id": self.conversation_id,
        "answer_kind": "suggested" if self.suggestion_id else "generated",
        "suggestion_id": self.suggestion_id or "",
        "answer_status": status,
        "environment": os.getenv("KITARU_ENVIRONMENT") or "development",
      },
      "nodes": [dict(node.data) for node in self.nodes],
    }


def default_client_factory():
  from kitaru.client.api_client import KitaruAPIClient

  return KitaruAPIClient(timeout=REQUEST_TIMEOUT_SECONDS, retries=1)


class KitaruRecorder:
  def __init__(self, client_factory=default_client_factory, agent_name=AGENT_NAME,
      agent_version=AGENT_VERSION, queue_size=QUEUE_SIZE, shutdown_wait=SHUTDOWN_WAIT_SECONDS):
    self.client_factory = client_factory
    self.agent_name = agent_name
    self.agent_version = agent_version
    self.queue_size = queue_size
    self.shutdown_wait = shutdown_wait
    self.queue = None
    self.thread = None

  @property
  def enabled(self):
    return self.thread is not None

  def open(self):
    """Starts the sender thread. Makes no network call, so startup never waits on Kitaru."""
    if self.thread is not None:
      return
    if not (os.getenv("KITARU_API_URL") and os.getenv("KITARU_API_KEY")):
      logger.info("KITARU_API_URL or KITARU_API_KEY is not set; Kitaru recording is off")
      return
    self.queue = queue.Queue(maxsize=self.queue_size)
    self.thread = threading.Thread(target=self._run, name="kitaru-recorder", daemon=True)
    self.thread.start()

  def close(self):
    """Gives queued sessions a bounded time to send; never blocks shutdown longer."""
    thread, self.thread = self.thread, None
    if thread is None:
      return
    deadline = time.monotonic() + self.shutdown_wait
    try:
      self.queue.put(_STOP, timeout=self.shutdown_wait)
    except queue.Full:
      pass
    thread.join(max(0, deadline - time.monotonic()))
    if thread.is_alive():
      logger.warning("Kitaru recorder did not finish within %.0fs; unsent sessions were dropped",
        self.shutdown_wait)

  def submit(self, session):
    if self.thread is None:
      return
    try:
      self.queue.put_nowait(session)
    except queue.Full:
      logger.warning("Kitaru recording queue is full; dropped one session")

  # Recording calls used by the answer code path. All are no-ops outside a recorded turn.

  @contextmanager
  def node(self, name, node_type, inputs=None, parent="current", **fields):
    turn = _current_turn.get()
    node = None
    if turn is not None:
      try:
        node = turn.start(name, node_type, inputs, parent=parent, **fields)
      except Exception as error:
        logger.warning("Kitaru recording skipped a step (%s)", type(error).__name__)
    if node is None:
      yield NullNode()
      return
    turn.stack.append(node)
    try:
      yield node
    except GeneratorExit:
      node.finish(status="failed", error="Cancelled before the step finished")
      raise
    except Exception as error:
      node.finish(status="failed", error=type(error).__name__)
      raise
    else:
      node.finish()
    finally:
      turn.stack.remove(node)

  def tool(self, name, inputs, run, *, node_name, error_result, record=None, restore=None, metadata=None):
    """Runs one tool call as a recorded step and returns its result.

    Outside a replay, `run()` always runs live, exactly as before. Inside one, the replay's
    tool policy decides between the live call, a recorded or static result (rebuilt by
    `restore`), and the app's own failure behavior (`error_result`). `record` turns the
    result into the JSON recorded as the step's output."""
    replay = _current_replay.get()
    metadata = dict(metadata or {})
    with self.node(node_name, "tool_call", inputs, tool_name=name, metadata=metadata) as step:
      if replay is None:
        result = run()
      else:
        def note(details):
          step.update(metadata={**metadata, **{f"replay_{key}": value for key, value in details.items()}})
        result = replay.call_tool(name, bounded(inputs), run, restore or (lambda value: value),
          error_result, note)
      try:
        step.set_output(record(result) if record else result)
      except Exception as error:
        if replay is not None:
          raise
        # A missing output must read as cut off, never as an empty result to reuse.
        step.mark_output_incomplete()
        logger.warning("Kitaru recording skipped a tool result (%s)", type(error).__name__)
      return result

  def note_input(self, name, value):
    """Adds an input to the current turn's session, if a turn is being recorded."""
    turn = _current_turn.get()
    if turn is None:
      return
    try:
      turn.set_input(name, value)
    except Exception as error:
      logger.warning("Kitaru recording skipped an input (%s)", type(error).__name__)

  def stream(self, answer_stream, *, conversation_id, message, history, suggestion_id=None):
    """Wraps one answer's stream; yields exactly what the answer stream yields."""
    if self.thread is None:
      with closing(answer_stream):
        yield from answer_stream
      return

    turn = None
    try:
      turn = Turn(conversation_id=conversation_id, message=message, history=history,
        suggestion_id=suggestion_id)
    except Exception as error:
      logger.warning("Kitaru recording could not start a turn (%s)", type(error).__name__)
    if turn is None:
      with closing(answer_stream):
        yield from answer_stream
      return

    yield from self.capture(answer_stream, turn, self.submit)

  def capture(self, answer_stream, turn, finish, replay=None):
    """Records `turn` while yielding the answer stream, then hands the finished session to
    `finish`. A replay context makes the turn's tool calls follow its tool policy."""
    # Starlette may advance a synchronous stream on different threads; keep this
    # answer's turn in one context so the recording calls below it can find it.
    context = copy_context()
    context.run(_current_turn.set, turn)
    if replay is not None:
      context.run(_current_replay.set, replay)
    parts = []
    status = "cancelled"
    error_type = None
    try:
      while True:
        try:
          delta = context.run(next, answer_stream)
        except StopIteration:
          status = "completed"
          return
        except Exception as error:
          status, error_type = "error", type(error).__name__
          raise
        parts.append(delta)
        yield delta
    finally:
      try:
        if hasattr(answer_stream, "close"):
          context.run(answer_stream.close)
      finally:
        try:
          finish(turn.finish("".join(parts), status, error_type))
        except Exception as error:
          logger.warning("Kitaru recording could not finish a turn (%s)", type(error).__name__)

  # Sender thread

  def _run(self):
    loop = asyncio.new_event_loop()
    client = None
    agent_version_id = None
    try:
      while True:
        session = self.queue.get()
        if session is _STOP:
          return
        try:
          if client is None:
            client = self.client_factory()
          if agent_version_id is None:
            agent_version_id = loop.run_until_complete(self._resolve_agent_version(client))
          loop.run_until_complete(send_session(client, agent_version_id, session))
        except Exception as error:
          logger.warning("Kitaru recording failed; the answer was unaffected (%s)", describe(error))
    finally:
      if client is not None:
        try:
          loop.run_until_complete(client.close())
        except Exception:
          pass
      loop.close()

  async def _resolve_agent_version(self, client):
    async for agent in client.agents.iter():
      if agent.name == self.agent_name:
        async for version in client.agents.iter_versions(agent.id):
          if version.version == self.agent_version:
            return version.id
        raise LookupError(f"agent version {self.agent_name}@{self.agent_version} not found")
    raise LookupError(f"agent {self.agent_name} not found")

async def send_session(client, agent_version_id, session):
  """Creates the session, its steps, and its final state. Raises on any failed write,
  after trying to mark an already created session as incomplete."""
  from kitaru.api_models.v1.session import SessionCreateRequest, SessionUpdateRequest
  from kitaru.api_models.v1.session_node import SessionNodeBatchRequest, SessionNodeCreateRequest

  created = await client.sessions.create(SessionCreateRequest(
    agent_version_id=agent_version_id, origin=session["origin"], status="in_progress",
    name=session["name"], inputs=session["inputs"], outputs=None,
    input_text_selector="/question", started_at=session["started_at"],
    metadata=session["metadata"], framework=FRAMEWORK, adapter_version=ADAPTER_VERSION,
  ))
  try:
    nodes = [SessionNodeCreateRequest(**node) for node in session["nodes"]]
    for start in range(0, len(nodes), NODE_BATCH_SIZE):
      await client.sessions.ingest_nodes(created.id,
        SessionNodeBatchRequest(nodes=nodes[start:start + NODE_BATCH_SIZE]))
    await client.sessions.update(created.id, SessionUpdateRequest(
      status=session["status"], error=session["error"], outputs=session["outputs"],
      output_text_selector="/answer", ended_at=session["ended_at"],
    ))
  except Exception:
    try:
      await client.sessions.update(created.id, SessionUpdateRequest(
        status="failed", error="Kitaru recording incomplete: not every step was saved",
        ended_at=session["ended_at"]))
    except Exception:
      pass
    raise
  return created.id


def describe(error):
  status = getattr(error, "status_code", None)
  return f"{type(error).__name__} {status}" if status else type(error).__name__


# Replay


class ReplayError(Exception):
  """A replay that can't run as configured. Raised before any model call when the
  configuration is wrong, or at the tool call a policy can't serve."""


def canonical(value):
  return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def matches_subset(pattern, value):
  """Every key of a pattern object is present with a matching value; anything else must
  be exactly equal (so true never matches 1)."""
  if isinstance(pattern, dict):
    return isinstance(value, dict) and all(
      key in value and matches_subset(item, value[key]) for key, item in pattern.items())
  return canonical(pattern) == canonical(value)


class ReplayContext:
  """One replay's tool policy and the state it needs while the replay runs.

  `lookup(tool_name, cache_key, occurrence)` returns Kitaru's ToolLookupResponse."""
  def __init__(self, tool_policy, lookup):
    self.tool_policy = tool_policy
    self.lookup = lookup
    self.occurrences = {}  # cache key -> next baseline occurrence to ask for
    self.outcomes = []

  def config_for(self, name):
    return self.tool_policy.tools.get(name, self.tool_policy.default)

  def call_tool(self, name, inputs, run, restore, error_result, note):
    config = self.config_for(name)
    details = {"tool": name, "policy": config.type}
    self.outcomes.append(details)

    def serve(outcome, action, **extra):
      details.update(outcome=outcome, **extra)
      note({key: value for key, value in details.items() if key != "tool"})
      return action()

    if config.type == "passthrough":
      return serve("live", run)

    if config.type == "static":
      for index, case in enumerate(config.cases):
        if case.match is None or (matches_subset(case.match, inputs) if case.match_mode == "subset"
            else canonical(case.match) == canonical(inputs)):
          return serve("static", lambda: restore(case.result), case=index)
      return self._miss(config, name, run, error_result, serve)

    if config.type == "history":
      from kitaru.cache_keys import compute_tool_cache_key

      key = compute_tool_cache_key(name, inputs)
      if key is None:
        return self._miss(config, name, run, error_result, serve)
      occurrence = self.occurrences.get(key, 0) if config.scope == "baseline" else None
      response = self.lookup(name, key, occurrence)
      if response.rejected_candidate:
        raise ReplayError(f"{name}: a recorded result matches, but it was cut off when it was "
          "recorded, so it can't be reused")
      if response.match is None:
        return self._miss(config, name, run, error_result, serve)
      if occurrence is not None:
        self.occurrences[key] = occurrence + 1
      if response.match.status == "failed":
        # The recorded call failed; behave as the app does when that tool fails.
        return serve("history_hit", error_result, failed=True)
      return serve("history_hit", lambda: restore(response.match.result))

    raise ReplayError(f"{name}: the {config.type!r} tool policy is not supported by this agent")

  def _miss(self, config, name, run, error_result, serve):
    if config.on_miss == "passthrough":
      return serve("live", run, missed=True)
    if config.on_miss == "error_result":
      return serve("error_result", error_result, missed=True)
    def fail():
      raise ReplayError(f"{name}: no recorded or static result matches this call, and the "
        "policy says to fail on a miss")
    return serve("miss", fail, missed=True)

  def source_of(self, name):
    """How each call to a tool was served, in order, for the session metadata."""
    return [details.get("outcome") for details in self.outcomes if details["tool"] == name]


recorder = KitaruRecorder()
