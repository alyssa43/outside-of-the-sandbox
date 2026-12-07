import logging
import os
import threading
import time
from contextlib import contextmanager

import psycopg2
from psycopg2.errors import QueryCanceled
from dotenv import load_dotenv
from db.connection import ConnectionManager

load_dotenv()

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv("DATABASE_URL")
DATABASE_URL_POOLED = os.getenv("DATABASE_URL_POOLED")
# How often to try reconnecting while the database is unreachable
RETRY_INTERVAL_SECONDS = 30

class DatabaseManager:
  def __init__(self, connections):
    self.connections = connections
    # Whether the API server can query the database. The AI Assistant is hidden while False.
    self.available = False
    self._last_open_attempt = 0.0
    self._retry_lock = threading.Lock()

  def create_schema(self, schema_sql):
    with self.connections.direct() as conn:
      with conn.cursor() as cursor:
        cursor.execute(schema_sql)

  def insert_sources(self, sources):
    with self.connections.direct() as conn:
      with conn.cursor() as cursor:
        for source in sources:
          cursor.execute(
            """
            INSERT INTO sources (
              source_id,
              title,
              publisher,
              date_published,
              url,
              summary
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_id) DO UPDATE SET
              title = EXCLUDED.title,
              publisher = EXCLUDED.publisher,
              date_published = EXCLUDED.date_published,
              url = EXCLUDED.url,
              summary = EXCLUDED.summary
            """,
            (
              source["source_id"],
              source["title"],
              source["publisher"],
              source["date_published"],
              source["url"],
              source["summary"],
            ),
          )

  def replace_chunks(self, source_ids, rows):
    with self.connections.direct() as conn:
      with conn.cursor() as cursor:
        # Serialize overlapping imports and replace old passages in one transaction.
        cursor.execute(
          "SELECT source_id FROM sources WHERE source_id = ANY(%s) ORDER BY source_id FOR UPDATE",
          (source_ids,),
        )
        cursor.execute("DELETE FROM chunks WHERE source_id = ANY(%s)", (source_ids,))
        for source_id, chunk, embedding in rows:
          cursor.execute(
            """
            INSERT INTO chunks (
              source_id,
              chunk_index,
              section,
              content,
              embedding
            )
            VALUES (%s, %s, %s, %s, %s::vector)
            """,
            (
              source_id,
              chunk["chunk_index"],
              chunk["section"],
              chunk["content"],
              str(embedding),
            ),
          )

  def search_chunks(self, query_text, query_embedding, *, source_ids, top_n=10, candidates=30, k=60):
    # Merge cosine similarity and full-text rankings with reciprocal rank fusion.
    with self._pooled() as conn:
      with conn.cursor() as cursor:
        cursor.execute(
          """
          WITH keyword_query AS (
            SELECT websearch_to_tsquery('english', %(query)s) AS query
          ),
          corpus AS NOT MATERIALIZED (
            SELECT id, embedding, content_tsv
            FROM chunks
            WHERE source_id = ANY(%(source_ids)s)
          ),
          vector_results AS (
            SELECT
              id,
              ROW_NUMBER() OVER (ORDER BY embedding <=> %(embedding)s::vector, id) AS rank
            FROM corpus
            WHERE embedding IS NOT NULL
            ORDER BY embedding <=> %(embedding)s::vector, id
            LIMIT %(candidates)s
          ),
          keyword_results AS (
            SELECT
              id,
              ROW_NUMBER() OVER (ORDER BY ts_rank_cd(content_tsv, query) DESC, id) AS rank
            FROM corpus CROSS JOIN keyword_query
            WHERE content_tsv @@ query
            ORDER BY ts_rank_cd(content_tsv, query) DESC, id
            LIMIT %(candidates)s
          )
          SELECT
            chunks.source_id,
            chunks.chunk_index,
            chunks.section,
            chunks.content,
            COALESCE(1.0 / (%(k)s + vector_results.rank), 0)
              + COALESCE(1.0 / (%(k)s + keyword_results.rank), 0) AS rrf_score,
            vector_results.rank AS vector_rank,
            keyword_results.rank AS keyword_rank
          FROM vector_results
          FULL OUTER JOIN keyword_results ON vector_results.id = keyword_results.id
          JOIN chunks ON chunks.id = COALESCE(vector_results.id, keyword_results.id)
          ORDER BY rrf_score DESC, chunks.id
          LIMIT %(top_n)s
          """,
          {
            "source_ids": list(source_ids),
            "embedding": str(query_embedding),
            "query": query_text,
            "candidates": candidates,
            "k": k,
            "top_n": top_n,
          },
        )

        return cursor.fetchall()

  def get_source_summaries(self, source_ids):
    with self._pooled() as conn:
      with conn.cursor() as cursor:
        cursor.execute(
          """
          SELECT source_id, title, publisher, date_published, url, summary
          FROM sources
          WHERE source_id = ANY(%s)
          ORDER BY date_published
          """,
          (source_ids,),
        )

        return cursor.fetchall()

  @contextmanager
  def _pooled(self):
    """connections.pooled(), but a lost connection also disables the AI Assistant until a
    retry in is_available() can reach the database again. A query that only ran past its
    statement_timeout (QueryCanceled, which psycopg2 also counts as an OperationalError)
    means the database is up, so it doesn't count; nor does an exhausted pool."""
    try:
      with self.connections.pooled() as conn:
        yield conn
    except QueryCanceled:
      raise
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
      if self.available:
        logger.exception("Lost the database connection; the AI Assistant is disabled until it's back")
        self.available = False
      raise

  @property
  def can_serve_queries(self):
    """Whether the pooled connection the API server's queries rely on is configured."""
    return self.connections.can_pool

  def open(self):
    self.connections.open()

  def close(self):
    self.connections.close()

  def open_or_disable(self):
    """Opens the pool at server startup. If DATABASE_URL_POOLED is missing or the database
    can't be reached, the server still starts with the AI Assistant disabled."""
    if not self.can_serve_queries:
      logger.warning("DATABASE_URL_POOLED is not set; starting with the AI Assistant disabled")
      return

    self._try_open()

  def is_available(self):
    """Whether the AI Assistant can answer. If the database was unreachable, tries to
    connect again at most every RETRY_INTERVAL_SECONDS, so the assistant comes back on
    its own once the database does. A missing DATABASE_URL_POOLED is never retried."""
    if self.available or not self.can_serve_queries:
      return self.available

    # Non-blocking, so other requests don't queue up behind one slow retry.
    if self._retry_due() and self._retry_lock.acquire(blocking=False):
      try:
        if self._retry_due():  # another request may have just retried
          self._try_open()
          if self.available:
            logger.info("Database reachable again; AI Assistant re-enabled")
      finally:
        self._retry_lock.release()

    return self.available

  def ping(self):
    """Whether the database answers right now, for GET /health/db. Unlike is_available(),
    this always checks for real (borrowing a pooled connection runs SELECT 1), and a lost
    connection disables the AI Assistant just as a failed query would."""
    if not self.can_serve_queries:
      return False

    try:
      with self._pooled():
        pass
      return True
    except Exception:
      logger.warning("Database health check failed", exc_info=True)
      return False

  def _retry_due(self):
    return time.monotonic() - self._last_open_attempt >= RETRY_INTERVAL_SECONDS

  def _try_open(self):
    self._last_open_attempt = time.monotonic()

    try:
      # open() is a no-op once the pool exists, so it proves nothing after a runtime
      # failure; borrowing a pooled connection pings the database for real.
      self.open()
      with self.connections.pooled():
        pass
      self.available = True
    except Exception:
      logger.exception("Could not connect to the database; the AI Assistant is disabled until it can")
      self.available = False


# Create at import time because API server opens pool at startup (lifespan in server/app.py)
database = DatabaseManager(ConnectionManager(DATABASE_URL, DATABASE_URL_POOLED))
