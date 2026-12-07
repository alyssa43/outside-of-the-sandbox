import re
from pathlib import Path

import pytest

from assistant.suggested import ANSWER_TEMPLATES, suggested_answers
from ingest.chunking import MAX_TOKENS, Chunker, chunker
from sources import CITATION_LABELS, SOURCE_FILES, catalog

FRONTEND_SUGGESTIONS = Path(__file__).parents[2] / "frontend" / "src" / "data" / "suggestedQuestions.ts"

# The columns insert_sources() writes (db/database.py)
SOURCE_COLUMNS = {"source_id", "title", "publisher", "date_published", "url", "summary"}


@pytest.mark.parametrize("file_name", SOURCE_FILES)
def test_source_metadata_is_complete(file_name):
  metadata = catalog.get_metadata(file_name)

  assert SOURCE_COLUMNS <= metadata.keys()
  assert all(metadata[column] for column in SOURCE_COLUMNS)
  assert metadata["source_id"] == file_name.removesuffix(".md")
  assert metadata["url"].startswith("https://")


def test_every_source_has_a_citation_label():
  assert set(CITATION_LABELS) == {file_name.removesuffix(".md") for file_name in SOURCE_FILES}


@pytest.mark.parametrize("file_name", SOURCE_FILES)
def test_every_source_chunks_within_the_token_limit(file_name):
  chunks = chunker.chunk_source(file_name)

  assert chunks
  assert [chunk["chunk_index"] for chunk in chunks] == list(range(len(chunks)))
  for chunk in chunks:
    assert chunk["section"] and chunk["content"].strip()
    assert chunker.count_tokens(chunk["content"]) <= MAX_TOKENS


def test_headings_inside_code_blocks_do_not_start_sections():
  body = "# Intro\nSome text.\n```\n# not a heading\n```\n## Details\nMore text."

  sections = chunker.split_sections(body)

  assert [section for section, _ in sections] == ["Intro", "Intro > Details"]
  assert "# not a heading" in sections[0][1]


def test_oversized_tables_repeat_their_header_in_every_chunk():
  small_chunker = Chunker(catalog, max_tokens=40)
  header = "| Time | Event |\n| --- | --- |"
  rows = "\n".join(f"| 0{i}:00 | Something notable happened here |" for i in range(10))

  pieces = small_chunker.split_block(f"{header}\n{rows}")

  assert len(pieces) > 1
  for piece in pieces:
    assert piece.startswith(header)
    assert small_chunker.count_tokens(piece) <= 40


def test_suggested_answers_have_every_citation_filled_in():
  for suggestion_id in ANSWER_TEMPLATES:
    answer = suggested_answers.get(suggestion_id)["answer"]
    assert not re.search(r"\{\w+\}", answer), suggestion_id
    assert "↗](https://" in answer


def test_frontend_suggestion_ids_match_the_backend():
  # The frontend sends these ids to /chat; one it doesn't know is a 400.
  frontend_ids = re.findall(r"id:\s*'([^']+)'", FRONTEND_SUGGESTIONS.read_text())

  assert frontend_ids
  assert set(frontend_ids) == set(ANSWER_TEMPLATES)


def test_frontend_links_match_backend_citations():
  frontend_sources = FRONTEND_SUGGESTIONS.with_name("sources.ts").read_text()
  cards = dict(re.findall(
    r"^  '([^']+)': \{[\s\S]*?^    url: '([^']+)'", frontend_sources, flags=re.MULTILINE
  ))
  assert cards == {source_id: catalog.get_url(source_id) for source_id in CITATION_LABELS}
