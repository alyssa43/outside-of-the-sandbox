"""The context text sent to the model, pinned to what the code produced before replay support."""
from datetime import date
from decimal import Decimal

from assistant.retrieval import Retriever
from sources import catalog

# Typed like real database rows: NUMERIC scores come back as Decimal, DATE as date.
CHUNKS = [
  ("openai-findings", 3, "Timeline > Detection", "Monitoring flagged the traffic.", Decimal("0.0327868852459016393"), 1, 2),
  ("hugging-face-disclosure", 0, "Summary", "The company reported unauthorized access.", Decimal("0.0161290322580645161"), 2, None),
]
SUMMARIES = [
  ("hugging-face-disclosure", "Hugging Face disclosure", "Scenario team", date(2026, 7, 16), "https://example.com/hugging-face-disclosure", "The impact account."),
  ("openai-findings", "OpenAI investigation", "Scenario team", date(2026, 8, 26), "https://example.com/openai-findings", "The response account."),
]

EXPECTED_CONTEXT = (
  "SOURCE SUMMARIES:\n"
  "[hugging-face-disclosure] Hugging Face disclosure (Scenario team, published 2026-07-16)\n"
  "Citation to use for this source: [Hugging Face disclosure ↗](https://example.com/hugging-face-disclosure)\n"
  "The impact account.\n\n"
  "[openai-findings] OpenAI investigation (Scenario team, published 2026-08-26)\n"
  "Citation to use for this source: [OpenAI investigation ↗](https://example.com/openai-findings)\n"
  "The response account.\n\n"
  "RETRIEVED PASSAGES:\n"
  "[openai-findings, chunk 3] Timeline > Detection\n"
  "Monitoring flagged the traffic.\n\n"
  "[hugging-face-disclosure, chunk 0] Summary\n"
  "The company reported unauthorized access."
)


def test_context_text_matches_the_pre_replay_output():
  assert Retriever(None, None, catalog).format_context(CHUNKS, SUMMARIES) == EXPECTED_CONTEXT
