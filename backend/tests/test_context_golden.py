"""The context text sent to the model, pinned to what the code produced before replay support."""
from datetime import date
from decimal import Decimal

from assistant.retrieval import Retriever
from sources import catalog

# Typed like real database rows: NUMERIC scores come back as Decimal, DATE as date.
CHUNKS = [
  ("response-notes", 3, "Timeline > Detection", "Monitoring flagged the traffic.", Decimal("0.0327868852459016393"), 1, 2),
  ("exercise-brief", 0, "Summary", "The exercise used synthetic records.", Decimal("0.0161290322580645161"), 2, None),
]
SUMMARIES = [
  ("exercise-brief", "Exercise brief", "Scenario team", date(2026, 7, 16), "https://example.com/exercise-brief", "The exercise account."),
  ("response-notes", "Response notes", "Scenario team", date(2026, 8, 26), "https://example.com/response-notes", "The response account."),
]

EXPECTED_CONTEXT = (
  "SOURCE SUMMARIES:\n"
  "[exercise-brief] Exercise brief (Scenario team, published 2026-07-16)\n"
  "Citation to use for this source: [Exercise brief ↗](https://example.com/exercise-brief)\n"
  "The exercise account.\n\n"
  "[response-notes] Response notes (Scenario team, published 2026-08-26)\n"
  "Citation to use for this source: [Response notes ↗](https://example.com/response-notes)\n"
  "The response account.\n\n"
  "RETRIEVED PASSAGES:\n"
  "[response-notes, chunk 3] Timeline > Detection\n"
  "Monitoring flagged the traffic.\n\n"
  "[exercise-brief, chunk 0] Summary\n"
  "The exercise used synthetic records."
)


def test_context_text_matches_the_pre_replay_output():
  assert Retriever(None, None, catalog).format_context(CHUNKS, SUMMARIES) == EXPECTED_CONTEXT
