"""Replays with fake Kitaru, OpenAI, and database clients: no network, no .env."""
import json
import logging
import subprocess
import threading
import uuid
from datetime import date
from types import SimpleNamespace

import psycopg2
import pytest
from conftest import FakeOpenAIClient, completed, function_call_done, text_delta
from kitaru.api_models.v1.replay import ToolLookupMatch, ToolLookupResponse
from kitaru.api_models.v1.replay_config import ReplayOverride, ToolPolicy
from kitaru.cache_keys import compute_tool_cache_key

import kitaru_recording
import kitaru_replay
import tracing
from assistant.answer import Assistant
from assistant.llm import MODEL, LanguageModel
from assistant.retrieval import Retriever, search_record, search_restore
from assistant.supplementary import UNAVAILABLE_RESULT, supplementary_sources
from kitaru_recording import KitaruRecorder, bounded
from sources import catalog
from test_context_golden import CHUNKS, EXPECTED_CONTEXT, SUMMARIES

SOURCE_ID = supplementary_sources.ids[0]
PROMPT_DATE = "2026-10-23"
INPUTS = {"question": "What happened?", "history": [], "answer_kind": "generated", "prompt_date": PROMPT_DATE}
SEARCH_INPUTS = {"query": "What happened?", "top_n": 10, "candidates": 30, "k": 60,
  "embedding_model": "test-embedding"}
GIT = {"git_commit": "a" * 40, "git_dirty": True, "git_changed_files": ["backend/kitaru_replay.py"]}
TOKEN = "sentinel-task-token-do-not-record"


class FakeDatabase:
  def __init__(self):
    self.calls = []

  def search_chunks(self, query_text, query_embedding, **options):
    self.calls.append(("search", query_text, options))
    return CHUNKS

  def get_source_summaries(self, source_ids):
    self.calls.append(("summaries", sorted(source_ids)))
    return SUMMARIES


class FakeEmbedder:
  def __init__(self, model="test-embedding"):
    self.model = model
    self.calls = []

  def embed(self, texts):
    self.calls.append(texts)
    return [[0.1, 0.2]]


def recorded(tool, inputs, result, status="completed"):
  return {(tool, compute_tool_cache_key(tool, bounded(inputs))): [ToolLookupMatch(result=result, status=status)]}


def recorded_search(status="completed"):
  return recorded("search_documents", SEARCH_INPUTS, bounded(search_record((CHUNKS, SUMMARIES))), status)


class FakeKitaru:
  """Stands in for the task-scoped KitaruAPIClient: the replay, lookups, and the result session."""

  def __init__(self, tool_policy, override=None, history=None, rejected=False, fail_on=None):
    self.record = SimpleNamespace(id=uuid.uuid4(), override=override, tool_policy=ToolPolicy.model_validate(tool_policy))
    self.history = history or {}
    self.rejected = rejected
    self.fail_on = fail_on
    self.lookups, self.created, self.nodes, self.updates = [], [], [], []
    self.closed = False
    self.replays = SimpleNamespace(get=self._get, tool_lookup=self._lookup)
    self.sessions = SimpleNamespace(create=self._create, ingest_nodes=self._ingest, update=self._update)
    self.tasks = SimpleNamespace(get_spec=self._spec)

  async def _get(self, replay_id):
    return self.record

  async def _spec(self, task_id):
    return SimpleNamespace(details=SimpleNamespace(inputs=INPUTS))

  async def _lookup(self, replay_id, request):
    self.lookups.append((request.tool_name, request.occurrence))
    if self.rejected:
      return ToolLookupResponse(rejected_candidate=True)
    matches = self.history.get((request.tool_name, request.cache_key), [])
    position = len(matches) - 1 if request.occurrence is None else request.occurrence
    return ToolLookupResponse(match=matches[position] if 0 <= position < len(matches) else None)

  async def _create(self, request):
    if self.fail_on == "create":
      raise ConnectionError("unreachable")
    self.created.append(request)
    return SimpleNamespace(id=uuid.uuid4())

  async def _ingest(self, session_id, batch):
    if self.fail_on == "ingest":
      raise ConnectionError("unreachable")
    self.nodes.extend(batch.nodes)

  async def _update(self, session_id, request):
    self.updates.append(request)

  async def close(self):
    self.closed = True

  def node(self, name):
    return next(node for node in self.nodes if node.name == name)


def answer(text="Answer."):
  return [text_delta(text), completed([])]


def fetching(*source_ids):
  return [*(function_call_done(f"call_{index}", source_id) for index, source_id in enumerate(source_ids)), completed([])]


def run(monkeypatch, kitaru, *results, inputs=INPUTS, environ=None, embedder=None):
  monkeypatch.setattr(kitaru_replay, "git_state", lambda: dict(GIT))
  database, embedder = FakeDatabase(), embedder or FakeEmbedder()
  model = FakeOpenAIClient(*results)
  env = {"KITARU_REPLAY_ID": str(kitaru.record.id), "KITARU_TASK_INPUTS": json.dumps(inputs),
    "KITARU_API_TOKEN": TOKEN, **(environ or {})}
  status = kitaru_replay.replay(env, client_factory=lambda: kitaru,
    retriever=Retriever(database, embedder, catalog), model_client=model)
  return SimpleNamespace(status=status, model=model, database=database, embedder=embedder,
    session=kitaru.created[0] if kitaru.created else None)


LIVE = {"default": {"type": "passthrough"}}
HISTORY = {"default": {"type": "history", "scope": "baseline", "on_miss": "fail"}}


# Checks before any model call

@pytest.mark.parametrize(("inputs", "message"), [
  ({"question": "What happened?", "history": []}, "Sessions recorded before replay support"),
  ({**INPUTS, "answer_kind": "suggested"}, "pre-written answer"),
  ({**INPUTS, "prompt_date": "October 23"}, "not a YYYY-MM-DD date"),
  ({**INPUTS, "history": [{"role": "system", "content": "x"}]}, "{role, content} messages"),
])
def test_unreplayable_baselines_fail_before_any_model_call(monkeypatch, capsys, inputs, message):
  kitaru = FakeKitaru(LIVE)
  result = run(monkeypatch, kitaru, inputs=inputs)
  assert result.status == 1 and message in capsys.readouterr().err
  assert result.model.calls == [] and result.embedder.calls == [] and kitaru.created == []


@pytest.mark.parametrize(("override", "environ", "message"), [
  ({"model": "gpt-6-astra"}, {}, "production models (KITARU_REPLAY_ALLOWED_MODELS is not set)"),
  ({"model": "gpt-9"}, {"KITARU_REPLAY_ALLOWED_MODELS": "gpt-6-astra, gpt-6-luna"}, "allowed by KITARU_REPLAY_ALLOWED_MODELS"),
  ({}, {"KITARU_REPLAY_ALLOWED_MODELS": "gpt-6-astra"}, f"Model {MODEL!r} isn't allowed"),
  ({"model": {"gpt-4": "gpt-6-astra"}}, {"KITARU_REPLAY_ALLOWED_MODELS": "gpt-6-astra"}, "isn't in the map"),
  ({"model_params": {"temperature": 0.2, "seed": 1}}, {}, "model_params ['seed'] aren't allowed"),
  ({"system_prompt": "  "}, {}, "system_prompt override is empty"),
  ({"prompt": ""}, {}, "prompt override is empty"),
])
def test_overrides_that_cant_be_applied_fail_before_any_model_call(monkeypatch, capsys, override, environ, message):
  kitaru = FakeKitaru(LIVE, override=ReplayOverride(**override))
  result = run(monkeypatch, kitaru, environ=environ)
  assert result.status == 1 and message in capsys.readouterr().err
  assert result.model.calls == [] and kitaru.created == []


@pytest.mark.parametrize(("policy", "message"), [
  ({"default": {"type": "llm", "model": MODEL}}, "'llm' tool policy"),
  ({"default": {"type": "passthrough"}, "tools": {"web_search": {"type": "passthrough"}}}, "doesn't have: ['web_search']"),
  ({"default": {"type": "passthrough"}, "tools": {"search_documents": {"type": "static", "on_miss": "fail",
    "cases": [{"match_mode": "exact", "result": "not passages"}]}}}, "Static case 0 for search_documents"),
  ({"default": {"type": "static", "on_miss": "fail", "cases": [{"match_mode": "exact", "result": "text"}]}},
    "Static case 0 for search_documents"),
])
def test_tool_policies_that_cant_be_applied_fail_before_any_model_call(monkeypatch, capsys, policy, message):
  kitaru = FakeKitaru(policy)
  result = run(monkeypatch, kitaru)
  assert result.status == 1 and message in capsys.readouterr().err
  assert result.model.calls == [] and kitaru.created == []


# Overrides

def test_no_override_reruns_with_the_production_model_and_the_original_date(monkeypatch):
  kitaru = FakeKitaru(LIVE)
  result = run(monkeypatch, kitaru, answer())
  (call,) = result.model.calls
  assert call["model"] == MODEL and set(call) == {"model", "instructions", "input", "tools", "stream"}
  assert call["instructions"].endswith("today's real-world date is October 23, 2026. This is unrelated to "
    "when the incident occurred — use it only if the user asks what today's date is, how "
    "long ago something happened, or another question about the current date.")
  assert call["input"][-1]["content"] == f"{EXPECTED_CONTEXT}\n\nUSER QUESTION:\nWhat happened?"
  assert result.status == 0 and result.session.metadata["replay_overrides"] == []


def test_all_four_overrides_apply_to_every_model_call(monkeypatch):
  override = ReplayOverride(model={MODEL: "gpt-6-astra"}, system_prompt="Answer in one sentence.",
    prompt="Who found it?", model_params={"temperature": 0.2, "reasoning": {"effort": "low"}})
  kitaru = FakeKitaru(LIVE, override=override)
  monkeypatch.setattr(supplementary_sources, "fetch", lambda source_id: "article text")
  result = run(monkeypatch, kitaru, fetching(SOURCE_ID), answer(),
    environ={"KITARU_REPLAY_ALLOWED_MODELS": "gpt-6-astra"})

  assert result.status == 0 and len(result.model.calls) == 2
  for call in result.model.calls:
    assert call["model"] == "gpt-6-astra"
    assert call["temperature"] == 0.2 and call["reasoning"] == {"effort": "low"}
    assert call["instructions"].startswith("Answer in one sentence.\n\n## Today's Date")
    assert "October 23, 2026" in call["instructions"]
  assert result.embedder.calls == [["Who found it?"]]
  session = result.session
  assert session.inputs["question"] == "Who found it?"
  assert session.metadata["replay_overrides"] == ["model", "system_prompt", "prompt", "model_params"]
  assert kitaru.node("LLM call").model_params == {"temperature": 0.2, "reasoning": {"effort": "low"}}
  assert kitaru.node("LLM call").requested_model == "gpt-6-astra"


def test_model_override_also_applies_to_summarizing_long_history(monkeypatch):
  monkeypatch.setattr("assistant.conversation.SUMMARY_TOKEN_THRESHOLD", 0)
  monkeypatch.setattr("assistant.conversation.TURNS_TO_KEEP_AFTER_SUMMARY", 1)
  history = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "reply"}]
  kitaru = FakeKitaru(LIVE, override=ReplayOverride(model="gpt-6-luna"))
  summary = SimpleNamespace(output_text="summary", model="gpt-6-luna", usage=None)
  result = run(monkeypatch, kitaru, answer(), summary, inputs={**INPUTS, "history": history},
    environ={"KITARU_REPLAY_ALLOWED_MODELS": "gpt-6-luna"})
  assert [call["model"] for call in result.model.calls] == ["gpt-6-luna", "gpt-6-luna"]
  assert result.embedder.calls == [["earlier\nWhat happened?"]]
  assert kitaru.node("Summarize conversation").status == "completed"


# Tool policies

def test_history_hit_reuses_the_recorded_search_without_embedding_or_database(monkeypatch):
  kitaru = FakeKitaru(HISTORY, history=recorded_search())
  result = run(monkeypatch, kitaru, answer())
  assert result.status == 0
  assert result.embedder.calls == [] and result.database.calls == []
  assert result.model.calls[0]["input"][-1]["content"] == f"{EXPECTED_CONTEXT}\n\nUSER QUESTION:\nWhat happened?"
  assert kitaru.lookups == [("search_documents", 0)]
  assert result.session.metadata["search_source"] == ["history_hit"]
  assert kitaru.node("Search documents").metadata == {"replay_policy": "history", "replay_outcome": "history_hit"}


def test_recorded_search_rebuilds_the_same_rows_and_context():
  recorded_json = json.loads(json.dumps(bounded(search_record((CHUNKS, SUMMARIES)))))
  chunks, summaries = search_restore(recorded_json)
  assert Retriever(None, None, catalog).format_context(chunks, summaries) == EXPECTED_CONTEXT
  assert [row[:4] for row in chunks] == [row[:4] for row in CHUNKS]
  assert summaries == SUMMARIES


@pytest.mark.parametrize(("setting", "value"), [("query", "Something else?"), ("top_n", 5),
  ("candidates", 40), ("k", 30), ("embedding_model", "text-embedding-3-large")])
def test_changing_any_search_setting_misses(setting, value):
  assert compute_tool_cache_key("search_documents", {**SEARCH_INPUTS, setting: value}) != \
    compute_tool_cache_key("search_documents", SEARCH_INPUTS)


def test_different_embedding_model_misses_and_fails(monkeypatch, capsys):
  kitaru = FakeKitaru(HISTORY, history=recorded_search())
  result = run(monkeypatch, kitaru, answer(), embedder=FakeEmbedder("text-embedding-3-large"))
  assert result.status == 1 and "search_documents: no recorded or static result" in capsys.readouterr().err
  assert result.model.calls == [] and result.embedder.calls == [] and kitaru.created == []


def test_miss_with_passthrough_runs_live_and_says_so(monkeypatch):
  policy = {"default": {"type": "history", "scope": "baseline", "on_miss": "passthrough"}}
  kitaru = FakeKitaru(policy)
  result = run(monkeypatch, kitaru, answer())
  assert result.status == 0 and result.embedder.calls == [["What happened?"]]
  assert result.session.metadata["search_source"] == ["live"]
  assert kitaru.node("Search documents").metadata["replay_missed"] is True


def test_search_error_result_fails_the_answer_like_a_database_outage(monkeypatch):
  policy = {"default": {"type": "history", "scope": "baseline", "on_miss": "error_result"}}
  kitaru = FakeKitaru(policy)
  result = run(monkeypatch, kitaru)
  assert result.status == 0 and result.model.calls == []
  assert result.session.metadata["answer_status"] == "error"
  assert kitaru.updates[-1].status == "failed" and kitaru.updates[-1].error == "Answer failed: OperationalError"
  assert kitaru.node("Search documents").error == "OperationalError"


def test_fetch_error_result_gives_the_model_the_apps_unavailable_text(monkeypatch):
  policy = {"default": {"type": "passthrough"},
    "tools": {"fetch_supplementary_source": {"type": "history", "scope": "baseline", "on_miss": "error_result"}}}
  kitaru = FakeKitaru(policy)
  result = run(monkeypatch, kitaru, fetching(SOURCE_ID), answer())
  assert result.status == 0
  assert result.model.calls[1]["input"][-1] == {"type": "function_call_output", "call_id": "call_0",
    "output": UNAVAILABLE_RESULT}
  assert result.session.metadata["fetch_source"] == ["error_result"]


def test_repeated_calls_replay_their_own_recorded_results_in_order(monkeypatch):
  key = ("fetch_supplementary_source", compute_tool_cache_key("fetch_supplementary_source", {"source_id": SOURCE_ID}))
  history = {**recorded_search(), key: [ToolLookupMatch(result="first", status="completed"),
    ToolLookupMatch(result="second", status="completed")]}
  kitaru = FakeKitaru(HISTORY, history=history)
  result = run(monkeypatch, kitaru, fetching(SOURCE_ID, SOURCE_ID), answer())
  assert result.status == 0
  assert kitaru.lookups == [("search_documents", 0), ("fetch_supplementary_source", 0), ("fetch_supplementary_source", 1)]
  outputs = [item["output"] for item in result.model.calls[1]["input"] if item.get("type") == "function_call_output"]
  assert outputs == ["first", "second"]


def test_an_identical_call_beyond_the_recorded_ones_is_a_miss(monkeypatch, capsys):
  key = ("fetch_supplementary_source", compute_tool_cache_key("fetch_supplementary_source", {"source_id": SOURCE_ID}))
  kitaru = FakeKitaru(HISTORY, history={**recorded_search(), key: [ToolLookupMatch(result="only", status="completed")]})
  result = run(monkeypatch, kitaru, fetching(SOURCE_ID, SOURCE_ID), answer())
  assert result.status == 1 and "fetch_supplementary_source: no recorded" in capsys.readouterr().err
  assert kitaru.lookups[-2:] == [("fetch_supplementary_source", 0), ("fetch_supplementary_source", 1)]


def test_non_baseline_history_scope_sends_no_occurrence(monkeypatch):
  policy = {"default": {"type": "history", "scope": "agent", "on_miss": "fail"}}
  kitaru = FakeKitaru(policy, history=recorded_search())
  assert run(monkeypatch, kitaru, answer()).status == 0
  assert kitaru.lookups == [("search_documents", None)]


def test_cut_off_recorded_result_fails_the_replay(monkeypatch, capsys):
  kitaru = FakeKitaru(HISTORY, rejected=True)
  result = run(monkeypatch, kitaru)
  assert result.status == 1 and "cut off when it was recorded" in capsys.readouterr().err
  assert result.model.calls == [] and kitaru.created == []


def test_hit_on_a_failed_recorded_search_reproduces_the_failure(monkeypatch):
  kitaru = FakeKitaru(HISTORY, history=recorded_search(status="failed"))
  result = run(monkeypatch, kitaru)
  assert result.status == 0 and result.session.metadata["answer_status"] == "error"
  assert kitaru.node("Search documents").metadata == {"replay_policy": "history",
    "replay_outcome": "history_hit", "replay_failed": True}


def test_static_cases_match_exactly_or_by_subset(monkeypatch):
  static_search = bounded(search_record((CHUNKS[:1], SUMMARIES)))
  policy = {"default": {"type": "passthrough"}, "tools": {
    "search_documents": {"type": "static", "on_miss": "fail", "cases": [
      {"match": {**SEARCH_INPUTS, "top_n": 5}, "match_mode": "exact", "result": "unused"},
      {"match": {"query": "What happened?"}, "match_mode": "subset", "result": static_search}]},
    "fetch_supplementary_source": {"type": "static", "on_miss": "fail", "cases": [
      {"match": {"source_id": SOURCE_ID}, "match_mode": "exact", "result": "static article"}]}}}
  # The unused case can't be served to search, so the whole policy is refused up front.
  assert run(monkeypatch, FakeKitaru(policy)).status == 1

  policy["tools"]["search_documents"]["cases"].pop(0)
  kitaru = FakeKitaru(policy)
  result = run(monkeypatch, kitaru, fetching(SOURCE_ID), answer())
  assert result.status == 0 and result.embedder.calls == []
  assert "The company reported unauthorized access." not in result.model.calls[0]["input"][-1]["content"]
  assert result.model.calls[1]["input"][-1]["output"] == "static article"
  assert kitaru.node("Search documents").metadata["replay_case"] == 0


def test_subset_matching_never_treats_true_as_one():
  assert kitaru_recording.matches_subset({"a": 1}, {"a": 1, "b": 2})
  assert not kitaru_recording.matches_subset({"a": True}, {"a": 1})
  assert not kitaru_recording.matches_subset({"a": {"b": 1}}, {"a": {"b": 2}})


# Recording the replay

def test_replay_session_records_origin_git_and_how_each_tool_was_served(monkeypatch):
  monkeypatch.setattr(supplementary_sources, "fetch", lambda source_id: "live article")
  policy = {"default": {"type": "passthrough"},
    "tools": {"search_documents": {"type": "history", "scope": "baseline", "on_miss": "fail"}}}
  kitaru = FakeKitaru(policy, history=recorded_search())
  result = run(monkeypatch, kitaru, fetching(SOURCE_ID), answer())
  session = result.session
  assert result.status == 0 and kitaru.closed
  assert session.origin == "replay" and session.agent_version_id is None
  assert session.adapter_version == "outside-the-sandbox/2"
  assert session.inputs == {**INPUTS}
  assert {key: session.metadata[key] for key in GIT} == GIT
  assert session.metadata["replay_id"] == str(kitaru.record.id)
  assert session.metadata["search_source"] == ["history_hit"]
  assert session.metadata["fetch_source"] == ["live"]
  fetch = kitaru.node(f"Fetch supplementary source — {supplementary_sources.label(SOURCE_ID)}")
  assert fetch.outputs == "live article" and fetch.metadata["replay_outcome"] == "live"
  assert kitaru.updates[-1].status == "completed"


def test_large_task_inputs_are_fetched_from_the_task(monkeypatch):
  kitaru = FakeKitaru(LIVE)
  monkeypatch.setattr(kitaru_replay, "git_state", lambda: dict(GIT))
  env = {"KITARU_REPLAY_ID": str(kitaru.record.id), "KITARU_TASK_ID": str(uuid.uuid4())}
  model = FakeOpenAIClient(answer())
  status = kitaru_replay.replay(env, client_factory=lambda: kitaru,
    retriever=Retriever(FakeDatabase(), FakeEmbedder(), catalog), model_client=model)
  assert status == 0 and kitaru.created[0].inputs["question"] == "What happened?"


@pytest.mark.parametrize("fail_on", ["create", "ingest"])
def test_recording_failure_fails_the_replay(monkeypatch, capsys, fail_on):
  kitaru = FakeKitaru(LIVE, fail_on=fail_on)
  result = run(monkeypatch, kitaru, answer())
  assert result.status == 1 and "ConnectionError" in capsys.readouterr().err
  if fail_on == "ingest":
    assert kitaru.updates[-1].status == "failed" and "incomplete" in kitaru.updates[-1].error


def test_model_failure_is_recorded_as_a_failed_session(monkeypatch):
  class FailingStream:
    def __iter__(self):
      raise ConnectionError("model unreachable")

  kitaru = FakeKitaru(LIVE)
  result = run(monkeypatch, kitaru, FailingStream())
  assert result.status == 0 and result.session.metadata["answer_status"] == "error"
  assert kitaru.updates[-1].status == "failed"


def test_concurrent_replays_keep_their_own_policies_and_sessions(monkeypatch):
  monkeypatch.setattr(kitaru_replay, "git_state", lambda: dict(GIT))
  # Both replays wait here mid-search, so their answers overlap.
  barrier = threading.Barrier(2)

  class WaitingKitaru(FakeKitaru):
    async def _lookup(self, replay_id, request):
      barrier.wait(5)
      return await super()._lookup(replay_id, request)

  class WaitingEmbedder(FakeEmbedder):
    def embed(self, texts):
      barrier.wait(5)
      return super().embed(texts)

  hit = WaitingKitaru(HISTORY, history=recorded_search())
  live = FakeKitaru(LIVE)
  statuses = {}

  def replay_with(kitaru, embedder):
    env = {"KITARU_REPLAY_ID": str(kitaru.record.id), "KITARU_TASK_INPUTS": json.dumps(INPUTS)}
    statuses[kitaru.record.id] = kitaru_replay.replay(env, client_factory=lambda: kitaru,
      retriever=Retriever(FakeDatabase(), embedder, catalog), model_client=FakeOpenAIClient(answer()))

  threads = [threading.Thread(target=replay_with, args=(hit, FakeEmbedder())),
    threading.Thread(target=replay_with, args=(live, WaitingEmbedder()))]
  for thread in threads:
    thread.start()
  for thread in threads:
    thread.join(10)
  assert list(statuses.values()) == [0, 0]
  assert hit.created[0].metadata["search_source"] == ["history_hit"]
  assert live.created[0].metadata["search_source"] == ["live"]
  assert hit.created[0].metadata["replay_id"] != live.created[0].metadata["replay_id"]
  assert live.lookups == []


def test_replay_never_opens_raindrop_or_records_credentials(monkeypatch, capsys):
  monkeypatch.setattr(tracing.traces, "open", lambda: pytest.fail("Raindrop must not be opened in a replay"))
  kitaru = FakeKitaru(LIVE)
  result = run(monkeypatch, kitaru, answer())
  assert result.status == 0 and tracing.traces.client is None
  wire = repr([kitaru.created, kitaru.nodes, kitaru.updates]) + "".join(capsys.readouterr())
  assert TOKEN not in wire and "test-key" not in wire


# Git provenance

def test_git_state_reports_commit_and_uncommitted_backend_changes(monkeypatch, tmp_path):
  def git(*args):
    subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

  git("init", "-q")
  backend = tmp_path / "backend"
  backend.mkdir()
  (backend / "app.py").write_text("one\n")
  (tmp_path / "outside.txt").write_text("ignored\n")
  git("add", "backend/app.py")
  git("-c", "user.email=t@example.test", "-c", "user.name=t", "commit", "-q", "-m", "init")
  monkeypatch.setattr(kitaru_replay, "BACKEND_DIR", backend)

  clean = kitaru_replay.git_state()
  assert len(clean["git_commit"]) == 40 and clean == {**clean, "git_dirty": False, "git_changed_files": []}

  (backend / "app.py").write_text("two\n")
  (backend / "new.py").write_text("new\n")
  dirty = kitaru_replay.git_state()
  assert dirty["git_dirty"] is True
  assert sorted(dirty["git_changed_files"]) == ["backend/app.py", "backend/new.py"]


def test_missing_git_fails_before_any_model_call(monkeypatch, capsys, tmp_path):
  monkeypatch.setattr(kitaru_replay, "BACKEND_DIR", tmp_path)  # not a repository
  kitaru = FakeKitaru(LIVE)
  model = FakeOpenAIClient()
  env = {"KITARU_REPLAY_ID": str(kitaru.record.id), "KITARU_TASK_INPUTS": json.dumps(INPUTS)}
  assert kitaru_replay.replay(env, client_factory=lambda: kitaru,
    retriever=Retriever(FakeDatabase(), FakeEmbedder(), catalog), model_client=model) == 1
  assert "every replay records it" in capsys.readouterr().err and model.calls == []


# Production recording of the search tool

class FakeKitaruServer:
  """The account-key client production's sender thread uses."""

  def __init__(self):
    self.created, self.nodes = [], []
    agent_id = uuid.uuid4()

    async def agents():
      yield SimpleNamespace(name=kitaru_recording.AGENT_NAME, id=agent_id)

    async def versions(_):
      yield SimpleNamespace(version=2, id=uuid.uuid4())

    async def create(request):
      self.created.append(request)
      return SimpleNamespace(id=uuid.uuid4())

    async def ingest(session_id, batch):
      self.nodes.extend(batch.nodes)

    async def update(session_id, request):
      pass

    async def close():
      pass

    self.agents = SimpleNamespace(iter=agents, iter_versions=versions)
    self.sessions = SimpleNamespace(create=create, ingest_nodes=ingest, update=update)
    self.close = close


def production_answer(monkeypatch, retriever, fake_history):
  monkeypatch.setenv("KITARU_API_URL", "http://kitaru.invalid")
  monkeypatch.setenv("KITARU_API_KEY", "sentinel")
  server = FakeKitaruServer()
  recorder = KitaruRecorder(client_factory=lambda: server, shutdown_wait=5)
  recorder.open()
  model = LanguageModel(FakeOpenAIClient(answer()), MODEL, supplementary_sources)
  parts = list(recorder.stream(Assistant(retriever, model).answer_stream(fake_history(), "What happened?"),
    conversation_id="conv", message="What happened?", history=[]))
  recorder.close()
  return parts, server, model


def test_production_records_search_as_a_tool_call_under_retrieve_context(monkeypatch, fake_history):
  parts, server, _ = production_answer(monkeypatch, Retriever(FakeDatabase(), FakeEmbedder(), catalog), fake_history)
  assert parts == ["Answer."]
  nodes = {node.name: node for node in server.nodes}
  search = nodes["Search documents"]
  assert search.node_type == "tool_call" and search.tool_name == "search_documents"
  assert search.parent_external_id == nodes["Retrieve context"].external_id
  assert search.inputs == SEARCH_INPUTS and search.metadata == {} and search.attributes == {}
  assert search.outputs["passages"][0] == {"source_id": "openai-findings", "chunk_index": 3,
    "section": "Timeline > Detection", "content": "Monitoring flagged the traffic.",
    "rrf_score": float(CHUNKS[0][4]), "vector_rank": 1, "bm25_rank": 2}
  assert search.outputs["summaries"][0]["date_published"] == "2026-07-16"
  assert nodes["Retrieve context"].outputs["context"] == EXPECTED_CONTEXT
  assert server.created[0].inputs["prompt_date"] == date.today().isoformat()


def test_production_answer_is_unchanged_when_recording_a_search_result_fails(monkeypatch, fake_history, caplog):
  monkeypatch.setattr("assistant.retrieval.search_record", lambda result: 1 / 0)
  with caplog.at_level(logging.WARNING, logger="kitaru_recording"):
    parts, server, model = production_answer(monkeypatch, Retriever(FakeDatabase(), FakeEmbedder(), catalog),
      fake_history)
  assert parts == ["Answer."]
  assert model.client.calls[0]["input"][-1]["content"] == f"{EXPECTED_CONTEXT}\n\nUSER QUESTION:\nWhat happened?"
  assert "Kitaru recording skipped a tool result (ZeroDivisionError)" in caplog.text


def test_skipped_search_output_is_flagged_so_a_replay_never_reuses_it(monkeypatch, fake_history):
  monkeypatch.setattr("assistant.retrieval.search_record", lambda result: 1 / 0)
  _, server, _ = production_answer(monkeypatch, Retriever(FakeDatabase(), FakeEmbedder(), catalog), fake_history)
  search = next(node for node in server.nodes if node.name == "Search documents")
  assert search.status == "completed" and search.outputs is None
  assert search.attributes == {"outputs_bounded": True}


def test_typical_search_output_is_recorded_whole_and_oversized_is_flagged():
  passages = [("SRC", index, "Section", "x" * 3_000, 0.01, index, index) for index in range(10)]
  summaries = [(f"SRC-{index}", "Title", "Publisher", date(2026, 7, 16), "https://example.test", "y" * 2_000)
    for index in range(10)]
  node = kitaru_recording.Node(None, "n1", None, "tool_call", "Search documents", {}, {})
  node.set_output(search_record((passages, summaries)))
  assert node.data["attributes"] == {}

  node.set_output({"passages": [{"content": "z" * (kitaru_recording.MAX_STRING + 1)}]})
  assert node.data["attributes"] == {"outputs_bounded": True}
