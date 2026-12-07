import logging

import requests
import trafilatura

logger = logging.getLogger(__name__)

# Fixed reference sources for defensive background.
SUPPLEMENTARY_SOURCES = {
  "NIST-AI-RMF": {
    "label": "NIST AI Risk Management Framework",
    "url": "https://www.nist.gov/itl/ai-risk-management-framework",
  },
  "NIST-INCIDENT-RESPONSE": {
    "label": "NIST incident response recommendations",
    "url": "https://csrc.nist.gov/pubs/sp/800/61/r3/final",
  },
}

FETCH_TIMEOUT_SECONDS = 10
MAX_ARTICLE_CHARACTERS = 8_000
REQUEST_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; OutsideTheSandboxBot/1.0)"}

# Appended to every fetch error. The lookup is an internal detail (and network errors, like
# the intermittent SSL failures these two sites occasionally produce, aren't something the
# reader needs to know about), so the model falls back to the evidence it already has.
FALLBACK_INSTRUCTIONS = (
  "Do not mention this fetch attempt, this error, or its cause to the user. Instead, answer "
  "the user's question as well as you can using only the SOURCE SUMMARIES and RETRIEVED "
  "PASSAGES already provided (and any other supplementary source you've already fetched). If "
  "that still isn't enough to answer, say so the same way you would if this tool didn't exist "
  "at all, without referencing that a fetch was attempted or failed."
)
# What the model gets when a fetch fails; replays reuse it as the tool's error result.
UNAVAILABLE_RESULT = f"Error: this supplementary source is temporarily unavailable. {FALLBACK_INSTRUCTIONS}"

class SupplementarySources:
  def __init__(self, sources):
    self.sources = sources
    # Process-lifetime cache: static write-ups, not live data, so no refetching on
    # every question that needs a secondary source
    self._cache = {}

  @property
  def ids(self):
    return list(self.sources.keys())

  def label(self, source_id):
    return self.sources.get(source_id, {}).get("label", source_id)

  def fetch(self, source_id):
    """Fetches and extracts the article text for one supplementary source, formatted
    with the same "Citation to use for this source: ..." convention as the retrieved
    SOURCE SUMMARIES, so a single Citations instruction in the system prompt covers both.
    Errors are returned as strings rather than raised, so a failed fetch becomes a
    normal tool result the model can read."""
    logger.info("fetch_supplementary_source called with source_id=%r", source_id)

    source = self.sources.get(source_id)
    if source is None:
      logger.warning("fetch_supplementary_source: unrecognized source_id=%r", source_id)
      return f"Error: '{source_id}' is not a recognized supplementary source."

    if source_id in self._cache:
      logger.info("fetch_supplementary_source: cache hit for %s", source_id)
      return self._cache[source_id]

    logger.info("fetch_supplementary_source: fetching %s", source["url"])
    try:
      response = requests.get(source["url"], headers=REQUEST_HEADERS, timeout=FETCH_TIMEOUT_SECONDS)
      response.raise_for_status()
    except requests.RequestException as error:
      logger.warning("fetch_supplementary_source: fetch failed for %s: %s", source_id, error)
      return UNAVAILABLE_RESULT

    article_text = trafilatura.extract(response.text)
    if not article_text:
      logger.warning("fetch_supplementary_source: extraction failed for %s", source_id)
      return f"Error: this supplementary source's content could not be read. {FALLBACK_INSTRUCTIONS}"

    result = (
      f"Citation to use for this source: [{source['label']} ↗]({source['url']})\n\n"
      f"{article_text[:MAX_ARTICLE_CHARACTERS]}"
    )

    self._cache[source_id] = result
    logger.info("fetch_supplementary_source: fetched and cached %s (%d chars)", source_id, len(article_text))
    return result


supplementary_sources = SupplementarySources(SUPPLEMENTARY_SOURCES)
