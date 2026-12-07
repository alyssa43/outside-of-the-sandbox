from datetime import date
from decimal import Decimal

import psycopg2

from db.database import database
from embeddings import embedder
from kitaru_recording import ReplayError, recorder
from sources import catalog
from tracing import traces

# Column order of search_chunks() and get_source_summaries() rows
# The bm25_rank key is retained for compatibility with recorded replay payloads.
PASSAGE_FIELDS = ["source_id", "chunk_index", "section", "content", "rrf_score", "vector_rank", "bm25_rank"]
SUMMARY_FIELDS = ["source_id", "title", "publisher", "date_published", "url", "summary"]


def json_value(value):
  if isinstance(value, Decimal):
    return float(value)
  if isinstance(value, date):
    return value.isoformat()
  return value


def search_record(result):
  """The search_documents result as JSON: passages and summaries as objects by column name."""
  chunks, summaries = result
  return {
    "passages": [dict(zip(PASSAGE_FIELDS, map(json_value, row))) for row in chunks],
    "summaries": [dict(zip(SUMMARY_FIELDS, map(json_value, row))) for row in summaries],
  }


def search_restore(value):
  """Rows rebuilt from a recorded or static search_documents result, typed as the database
  returns them, so the context built from them is the same as from a live search."""
  def rows(name, fields):
    items = value.get(name) if isinstance(value, dict) else None
    if not isinstance(items, list) or not all(isinstance(item, dict) and set(item) == set(fields) for item in items):
      raise ReplayError(f"search_documents: a recorded or static result needs '{name}', a list "
        f"of objects with exactly these fields: {', '.join(fields)}")
    return [tuple(item[field] for field in fields) for item in items]

  try:
    chunks = [(*row[:4], None if row[4] is None else Decimal(str(row[4])), *row[5:])
      for row in rows("passages", PASSAGE_FIELDS)]
    summaries = [(*row[:3], date.fromisoformat(row[3]), *row[4:])
      for row in rows("summaries", SUMMARY_FIELDS)]
  except (TypeError, ValueError, ArithmeticError) as error:
    raise ReplayError(f"search_documents: a recorded or static result has a value of the wrong "
      f"type ({type(error).__name__})") from error
  return chunks, summaries


def search_error():
  """What the app does when a real search fails: the database error ends the answer."""
  raise psycopg2.OperationalError("search_documents error_result: simulated database failure (replay policy)")


class Retriever:
  def __init__(self, database, embedder, catalog):
    self.database = database
    self.embedder = embedder
    self.catalog = catalog

  def retrieve(self, query, top_n=10, candidates=30, k=60):
    """Finds the passages and source summaries for a query, as one search_documents tool
    call, and builds the context from them. Returns the passages and the context."""
    inputs = {"query": query, "top_n": top_n, "candidates": candidates, "k": k,
      "embedding_model": self.embedder.model}
    chunks, summaries = recorder.tool("search_documents", inputs,
      lambda: self.search_with_summaries(query, top_n=top_n, candidates=candidates, k=k),
      node_name="Search documents", record=search_record, restore=search_restore,
      error_result=search_error)
    return chunks, self.context(chunks, summaries)

  def search_with_summaries(self, query, **options):
    chunks = self.search(query, **options)
    return chunks, self.load_summaries(chunks)

  def search(self, query, top_n=10, candidates=30, k=60):
    # Combine vector similarity and PostgreSQL full-text search.
    query_embedding = self.embedder.embed([query])[0]

    with traces.span("Search source passages (application)", inputs={"query": query, "top_n": top_n,
        "candidates": candidates, "k": k}, tool=True) as span:
      chunks = self.database.search_chunks(
        query, query_embedding, source_ids=tuple(self.catalog.citation_labels),
        top_n=top_n, candidates=candidates, k=k,
      )
      span.record_output(chunks)
      return chunks

  def load_summaries(self, chunks):
    source_ids = list({chunk[0] for chunk in chunks})
    with traces.span("Load source summaries (application)", inputs={"source_ids": source_ids}, tool=True) as span:
      summaries = self.database.get_source_summaries(source_ids)
      span.record_output(summaries)
      return summaries

  def build_context(self, chunks):
    return self.context(chunks, self.load_summaries(chunks))

  def context(self, chunks, summaries):
    with traces.span("Build RAG context (application)", inputs={"chunks": chunks, "summaries": summaries}, tool=True) as span:
      context = self.format_context(chunks, summaries)
      span.record_output(context)
      return context

  def format_context(self, chunks, summaries):

    # The ready-made citation is embedded right next to each source's own
    # summary (rather than handed over separately) so the model sees exactly
    # which markdown to reuse at the moment it's deciding what to cite, instead
    # of being asked to construct or remember a link on its own.
    summary_text = "\n\n".join(
      f"[{source_id}] {title} ({publisher}, published {date_published})\n"
      f"Citation to use for this source: {self.catalog.citation(source_id, url, publisher)}\n"
      f"{summary}"
      for source_id, title, publisher, date_published, url, summary in summaries
    )

    passage_text = "\n\n".join(
      f"[{source_id}, chunk {chunk_index}] {section}\n{content}"
      for source_id, chunk_index, section, content, *_ in chunks
    )

    return f"SOURCE SUMMARIES:\n{summary_text}\n\nRETRIEVED PASSAGES:\n{passage_text}"


retriever = Retriever(database, embedder, catalog)
