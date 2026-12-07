from contextlib import contextmanager
import psycopg2
from psycopg2.pool import ThreadedConnectionPool

MAX_POOL_CONNECTIONS = 10
CONNECT_TIMEOUT_SECONDS = 10
# Longest any pooled query may run. Set per transaction (SET LOCAL) rather than per
# connection, since the pooler hands connections between clients.
STATEMENT_TIMEOUT = "15s"
# TCP keepalives so a connection whose network silently drops mid-query errors out in
# about a minute instead of blocking a request forever.
KEEPALIVE_OPTIONS = {"keepalives": 1, "keepalives_idle": 30, "keepalives_interval": 10, "keepalives_count": 3}

class ConnectionManager:
  def __init__(self, direct_url, pool_url):
    self.direct_url = direct_url
    self.pool_url = pool_url
    self._pool = None

  @property
  def can_pool(self):
    return bool(self.pool_url)

  def open(self):
    # API server calls this at startup
    self._get_pool()

  def _get_pool(self):
    if self._pool is None:
      if not self.pool_url:
        raise RuntimeError("DATABASE_URL_POOLED is not set")
      # connect_timeout so an unreachable host fails in seconds instead of hanging
      # startup (or a status request that retries the connection) for over a minute.
      self._pool = ThreadedConnectionPool(
        1, MAX_POOL_CONNECTIONS, self.pool_url, connect_timeout=CONNECT_TIMEOUT_SECONDS, **KEEPALIVE_OPTIONS
      )

    return self._pool

  def _get_live_connection(self, pool):
    """Take a connection from the pool, pinging it first. Idle connections can be
    dropped server-side (e.g. Neon suspending compute), so dead ones are discarded
    until a live one turns up; once no idle ones are left, getconn() opens a new one."""
    for _ in range(MAX_POOL_CONNECTIONS + 1):
      conn = pool.getconn()
      try:
        with conn.cursor() as cursor:
          cursor.execute("SELECT 1")
        # End the ping's implicit transaction so the caller starts a fresh one.
        conn.rollback()
        return conn
      except (psycopg2.OperationalError, psycopg2.InterfaceError):
        pool.putconn(conn, close=True)

    raise psycopg2.OperationalError("Could not get a live pooled connection")

  @contextmanager
  def pooled(self):
    """Borrow a live pooled connection. Commits on success, rolls back on error, and
    discards the connection instead of returning it if it breaks mid-query, so the
    next request doesn't inherit a dead connection."""
    pool = self._get_pool()
    conn = self._get_live_connection(pool)
    broken = False

    try:
      with conn:
        with conn.cursor() as cursor:
          cursor.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
        yield conn
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
      broken = True
      raise
    finally:
      pool.putconn(conn, close=broken or bool(conn.closed))

  @contextmanager
  def direct(self):
    # Unpooled connection - everything in `with` block is a single transaction
    if not self.direct_url:
      raise RuntimeError("DATABASE_URL is not set")

    conn = psycopg2.connect(self.direct_url)

    try:
      with conn:
        yield conn
    finally:
      conn.close()

  def close(self):
    if self._pool is not None:
      self._pool.closeall()
      self._pool = None
