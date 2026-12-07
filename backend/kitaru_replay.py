"""Replays one recorded assistant answer as a Kitaru agent task: `python -m kitaru_replay`.

The Kitaru worker runs this with the baseline session's inputs, the replay id, and a token
scoped to this task. Every check on the inputs, overrides, allowed models, and tool policy
happens before any model call, so a replay that can't be applied fails without cost. The
answer runs through the same code as /chat, then its session is recorded as the replay's
result. Recording here is fail-fast (unlike /chat): an incomplete session fails the replay.

Exit status: 0 when the result session was fully recorded, even if the answer itself failed
(that failure is in the session); 1 when the replay couldn't run or couldn't be recorded.
Raindrop tracing is never opened here.
"""
import asyncio
import json
import logging
import os
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from assistant.answer import Assistant
from assistant.conversation import ConversationHistory
from assistant.llm import MODEL, LanguageModel, language_model, restore_fetch_result
from assistant.prompt import SYSTEM_PROMPT
from assistant.retrieval import Retriever, search_restore
from assistant.supplementary import supplementary_sources
from db.database import database
from embeddings import embedder
from kitaru_recording import REQUEST_TIMEOUT_SECONDS, ReplayContext, ReplayError, Turn, recorder, send_session
from sources import catalog

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent
# Chat models this app uses in production; the allowed replay models when
# KITARU_REPLAY_ALLOWED_MODELS isn't set on the worker machine.
PRODUCTION_MODELS = [MODEL]
ALLOWED_MODEL_PARAMS = {"temperature", "top_p", "max_output_tokens", "reasoning", "text"}
# Each tool's check for a static result, the same one a recorded result goes through.
TOOL_RESULT_CHECKS = {"search_documents": search_restore, "fetch_supplementary_source": restore_fetch_result}
TOOL_LOOKUP_TIMEOUT_SECONDS = 30.0


@dataclass
class ReplayPlan:
  question: str
  history: list
  prompt_date: date
  model: str
  model_params: dict = field(default_factory=dict)
  instructions: str = SYSTEM_PROMPT
  overrides: list = field(default_factory=list)


def allowed_models(environ):
  configured = [name.strip() for name in environ.get("KITARU_REPLAY_ALLOWED_MODELS", "").split(",") if name.strip()]
  return configured or list(PRODUCTION_MODELS)


def check_inputs(inputs):
  """The baseline session's inputs, as recorded by v2 /chat sessions."""
  if not isinstance(inputs, dict) or "answer_kind" not in inputs or "prompt_date" not in inputs:
    raise ReplayError("This session can't be replayed: its inputs have no answer_kind or prompt_date. "
      "Sessions recorded before replay support (agent v1, adapter outside-the-sandbox/1) don't store "
      "them, and a replay task can't read the original session to recover them. Only sessions "
      "recorded by v2 can be replayed.")
  if inputs["answer_kind"] == "suggested":
    raise ReplayError("This session is a suggested question with a pre-written answer; there is no "
      "model call to replay.")
  if inputs["answer_kind"] != "generated":
    raise ReplayError(f"Unknown answer_kind {inputs['answer_kind']!r} in the session inputs.")
  question, history = inputs.get("question"), inputs.get("history")
  if not isinstance(question, str) or not question.strip():
    raise ReplayError("The session inputs have no question.")
  if not isinstance(history, list) or not all(isinstance(message, dict)
      and message.get("role") in {"user", "assistant"} and isinstance(message.get("content"), str)
      and set(message) == {"role", "content"} for message in history):
    raise ReplayError("The session inputs' history must be a list of {role, content} messages.")
  try:
    prompt_date = date.fromisoformat(inputs["prompt_date"])
  except (TypeError, ValueError):
    raise ReplayError(f"The session's prompt_date {inputs['prompt_date']!r} is not a YYYY-MM-DD date.") from None
  return question, history, prompt_date


def plan_replay(inputs, override, tool_policy, environ):
  """Checks everything a replay needs before it makes any model call."""
  question, history, prompt_date = check_inputs(inputs)
  plan = ReplayPlan(question=question, history=history, prompt_date=prompt_date, model=MODEL)

  if override is not None:
    if override.model is not None:
      if isinstance(override.model, dict):
        if MODEL not in override.model:
          raise ReplayError(f"The model override maps {sorted(override.model)} to new models, but "
            f"this agent uses {MODEL}, which isn't in the map.")
        plan.model = override.model[MODEL]
      else:
        plan.model = override.model
      plan.overrides.append("model")
    if override.system_prompt is not None:
      if not override.system_prompt.strip():
        raise ReplayError("The system_prompt override is empty.")
      plan.instructions = override.system_prompt
      plan.overrides.append("system_prompt")
    if override.prompt is not None:
      if not override.prompt.strip():
        raise ReplayError("The prompt override is empty.")
      plan.question = override.prompt
      plan.overrides.append("prompt")
    if override.model_params is not None:
      unknown = sorted(set(override.model_params) - ALLOWED_MODEL_PARAMS)
      if unknown:
        raise ReplayError(f"model_params {unknown} aren't allowed; allowed: {sorted(ALLOWED_MODEL_PARAMS)}.")
      plan.model_params = dict(override.model_params)
      plan.overrides.append("model_params")

  allowed = allowed_models(environ)
  if plan.model not in allowed:
    source = "KITARU_REPLAY_ALLOWED_MODELS" if environ.get("KITARU_REPLAY_ALLOWED_MODELS", "").strip() \
      else "the production models (KITARU_REPLAY_ALLOWED_MODELS is not set)"
    raise ReplayError(f"Model {plan.model!r} isn't allowed for replays; allowed by {source}: {allowed}.")

  check_tool_policy(tool_policy)
  return plan


def check_tool_policy(tool_policy):
  unknown = sorted(set(tool_policy.tools) - set(TOOL_RESULT_CHECKS))
  if unknown:
    raise ReplayError(f"The tool policy names tools this agent doesn't have: {unknown}; its tools "
      f"are {sorted(TOOL_RESULT_CHECKS)}.")
  for name, check in TOOL_RESULT_CHECKS.items():
    config = tool_policy.tools.get(name, tool_policy.default)
    if config.type == "llm":
      raise ReplayError(f"{name}: the 'llm' tool policy (model-generated tool results) isn't supported.")
    if config.type == "static":
      for index, case in enumerate(config.cases):
        try:
          check(case.result)
        except ReplayError as error:
          raise ReplayError(f"Static case {index} for {name}: {error}") from None


def git_state():
  """The commit the replay ran from, and any uncommitted changes under backend/."""
  def git(*args):
    return subprocess.run(["git", *args], cwd=BACKEND_DIR, capture_output=True, text=True, check=True).stdout

  try:
    commit = git("rev-parse", "HEAD").strip()
    changed = [line[3:] for line in git("status", "--porcelain", "--untracked-files=all", "--", ".").splitlines() if line]
  except (OSError, subprocess.CalledProcessError) as error:
    raise ReplayError(f"Couldn't read the git commit of {BACKEND_DIR} ({type(error).__name__}); "
      "every replay records it.") from None
  return {"git_commit": commit, "git_dirty": bool(changed), "git_changed_files": changed}


def run_answer(plan, replay_context, *, retriever, model_client):
  """Runs the planned answer through /chat's code and returns the finished session."""
  model = LanguageModel(model_client, plan.model, supplementary_sources, plan.model_params)
  assistant = Assistant(retriever, model, instructions=plan.instructions, prompt_date=plan.prompt_date)
  # A throwaway history: summarizing it can run, but nothing is kept or saved.
  history = ConversationHistory(model)
  history.messages = list(plan.history)
  turn = Turn(conversation_id=f"replay-{uuid.uuid4()}", message=plan.question,
    history=list(plan.history), suggestion_id=None)

  sessions = []
  try:
    for _ in recorder.capture(assistant.answer_stream(history, plan.question), turn, sessions.append,
        replay=replay_context):
      pass
  except ReplayError:
    raise
  except Exception as error:
    # The answer failed as the app would; that failure is recorded in the session.
    logger.warning("The replayed answer failed (%s); recording it as a failed session", type(error).__name__)
  if not sessions:
    raise ReplayError("The replayed answer finished but its session could not be assembled.")
  return sessions[0]


def describe_session(session, plan, replay_id, replay_context, git):
  session["origin"] = "replay"
  session["metadata"] = {
    **session["metadata"],
    "replay_id": str(replay_id),
    "replay_model": plan.model,
    "replay_overrides": plan.overrides,
    "search_source": replay_context.source_of("search_documents"),
    "fetch_source": replay_context.source_of("fetch_supplementary_source"),
    **git,
  }
  return session


async def task_inputs(client, environ):
  if "KITARU_TASK_INPUTS" in environ:
    return json.loads(environ["KITARU_TASK_INPUTS"])
  # The worker leaves large inputs out of the environment.
  spec = await client.tasks.get_spec(uuid.UUID(environ["KITARU_TASK_ID"]))
  return spec.details.inputs


def replay(environ, *, client_factory, retriever, model_client):
  """Runs one replay task. Returns the process exit status."""
  from kitaru.api_models.v1.replay import ToolLookupRequest

  loop = asyncio.new_event_loop()
  client = client_factory()
  try:
    replay_id = uuid.UUID(environ["KITARU_REPLAY_ID"])
    replay_record = loop.run_until_complete(client.replays.get(replay_id))
    inputs = loop.run_until_complete(task_inputs(client, environ))
    plan = plan_replay(inputs, replay_record.override, replay_record.tool_policy, environ)
    git = git_state()

    def lookup(tool_name, cache_key, occurrence):
      request = ToolLookupRequest(tool_name=tool_name, cache_key=cache_key,
        **({} if occurrence is None else {"occurrence": occurrence}))
      return loop.run_until_complete(asyncio.wait_for(
        client.replays.tool_lookup(replay_id, request), TOOL_LOOKUP_TIMEOUT_SECONDS))

    replay_context = ReplayContext(replay_record.tool_policy, lookup)
    session = run_answer(plan, replay_context, retriever=retriever, model_client=model_client)
    describe_session(session, plan, replay_id, replay_context, git)
    # The task, not this request, decides the agent version.
    loop.run_until_complete(send_session(client, None, session))
    print(f"Replay {replay_id}: answer {session['metadata']['answer_status']}; "
      f"search {session['metadata']['search_source']}, fetch {session['metadata']['fetch_source']}")
    return 0
  except ReplayError as error:
    print(f"Replay failed: {error}", file=sys.stderr)
    return 1
  except Exception as error:
    print(f"Replay failed: {type(error).__name__}: {error}", file=sys.stderr)
    return 1
  finally:
    try:
      loop.run_until_complete(client.close())
    finally:
      loop.close()
      database.close()


def default_client_factory():
  from kitaru.client.api_client import KitaruAPIClient

  # Authenticates with the task-scoped KITARU_API_TOKEN the worker provides.
  return KitaruAPIClient(timeout=REQUEST_TIMEOUT_SECONDS, retries=1)


def main():
  logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
  return replay(os.environ, client_factory=default_client_factory,
    retriever=Retriever(database, embedder, catalog), model_client=language_model.client)


if __name__ == "__main__":
  sys.exit(main())
