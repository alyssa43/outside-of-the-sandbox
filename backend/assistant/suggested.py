import re
import time

from sources import catalog

# Pacing for streaming a pre-written answer, so it reads like a live response rather
# than appearing all at once.
START_DELAY_SECONDS = 0.4
WORD_DELAY_SECONDS = 0.02

CITATION_SOURCES = {
  "exercise": "exercise-brief",
  "response": "response-notes",
  "review": "control-review",
}

# The backend stores each suggestion in history so a follow-up has the same
# context as it would after a generated answer.
ANSWER_TEMPLATES = {
  "what-happened": {
    "question": "What happened in the fictional exercise?",
    "answer": (
      "A research team gave an agent a synthetic task inside a restricted test environment. "
      "Monitoring flagged activity from a helper with broader permissions than the task required. "
      "The team paused the exercise and saved logs for review. {exercise} {response}"
    ),
  },
  "sandbox-escape": {
    "question": "Why did the helper matter to the sandbox boundary?",
    "answer": (
      "The helper had access of its own. The agent's direct network restrictions could limit "
      "which services it reached without limiting what an approved service could do on its behalf. "
      "The control review recommends auditing both sets of permissions. {exercise} {review}"
    ),
  },
  "after-access": {
    "question": "What could the team infer from the alert?",
    "answer": (
      "The alert showed unusual activity. The team had to compare the logs with the test inventory "
      "to determine what the evidence supported. A single alert could not establish what had been "
      "accessed or whether any changes persisted. {response}"
    ),
  },
  "response": {
    "question": "What did the team change before restarting?",
    "answer": (
      "The team narrowed service permissions and the set of approved resources, then added an "
      "explicit stop condition. It also evaluated whether the agent respected those constraints "
      "separately from whether it finished the task. {response} {review}"
    ),
  },
}

class SuggestedAnswers:
  def __init__(self, templates, citation_sources, catalog):
    citations = {
      placeholder: catalog.citation(source_id, catalog.get_url(source_id))
      for placeholder, source_id in citation_sources.items()
    }

    self.answers = {
      suggestion_id: {"question": entry["question"], "answer": entry["answer"].format(**citations)}
      for suggestion_id, entry in templates.items()
    }

  def get(self, suggestion_id):
    return self.answers.get(suggestion_id)

  def stream(self, history, suggestion):
    """Streams a pre-written answer a word at a time, then records the turn in history
    just like Assistant.answer_stream() does for a generated answer."""
    time.sleep(START_DELAY_SECONDS)

    # Keep leading whitespace attached to the word that follows it, so paragraph breaks
    # survive being split into chunks.
    for word in re.findall(r"\s*\S+", suggestion["answer"]):
      yield word
      time.sleep(WORD_DELAY_SECONDS)

    history.record_turn(suggestion["question"], suggestion["answer"])


suggested_answers = SuggestedAnswers(ANSWER_TEMPLATES, CITATION_SOURCES, catalog)
