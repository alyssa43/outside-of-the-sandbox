import psycopg2
import pytest

from db.connection import MAX_POOL_CONNECTIONS, STATEMENT_TIMEOUT, ConnectionManager


class FakeCursor:
  def __init__(self, conn):
    self.conn = conn

  def __enter__(self):
    return self

  def __exit__(self, *exc):
    return False

  def execute(self, sql):
    if self.conn.dead:
      raise psycopg2.OperationalError("server closed the connection unexpectedly")
    self.conn.events.append(sql)


class FakeConnection:
  """Records every statement, commit and rollback in order."""

  def __init__(self, dead=False):
    self.dead = dead
    self.closed = 0
    self.events = []

  def cursor(self):
    return FakeCursor(self)

  def commit(self):
    self.events.append("COMMIT")

  def rollback(self):
    self.events.append("ROLLBACK")

  def close(self):
    self.closed = 1

  # Same as psycopg2: `with conn:` commits if the block succeeds and rolls back if it
  # raises, leaving the connection open either way.
  def __enter__(self):
    return self

  def __exit__(self, exc_type, exc, tb):
    if exc_type is None:
      self.commit()
    else:
      self.rollback()
    return False


class FakePool:
  def __init__(self, connections):
    self.idle = list(connections)
    self.returned = []

  def getconn(self):
    return self.idle.pop(0) if self.idle else FakeConnection()

  def putconn(self, conn, close=False):
    self.returned.append((conn, close))


def manager_with(pool):
  manager = ConnectionManager("postgres://direct", "postgres://pooled")
  manager._pool = pool
  return manager


def test_dead_idle_connections_are_discarded_until_a_live_one_turns_up():
  dead_1, dead_2, live = FakeConnection(dead=True), FakeConnection(dead=True), FakeConnection()
  pool = FakePool([dead_1, dead_2, live])

  with manager_with(pool).pooled() as conn:
    assert conn is live

  assert pool.returned == [(dead_1, True), (dead_2, True), (live, False)]


def test_gives_up_when_no_live_connection_can_be_found():
  pool = FakePool([FakeConnection(dead=True) for _ in range(MAX_POOL_CONNECTIONS + 5)])

  with pytest.raises(psycopg2.OperationalError):
    with manager_with(pool).pooled():
      pass

  assert len(pool.returned) == MAX_POOL_CONNECTIONS + 1
  assert all(close for _, close in pool.returned)


def test_successful_work_runs_in_one_committed_transaction():
  live = FakeConnection()
  pool = FakePool([live])

  with manager_with(pool).pooled() as conn:
    with conn.cursor() as cursor:
      cursor.execute("SELECT * FROM chunks")

  # The liveness ping's transaction is ended first, so the timeout (SET LOCAL) applies to
  # a fresh transaction holding the caller's work, which is committed before the
  # connection goes back to the pool.
  assert live.events == [
    "SELECT 1",
    "ROLLBACK",
    f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'",
    "SELECT * FROM chunks",
    "COMMIT",
  ]
  assert pool.returned == [(live, False)]


def test_failed_work_is_rolled_back_before_the_connection_is_reused():
  live = FakeConnection()
  pool = FakePool([live])

  with pytest.raises(ValueError):
    with manager_with(pool).pooled() as conn:
      with conn.cursor() as cursor:
        cursor.execute("INSERT INTO chunks VALUES (1)")
      raise ValueError("bad input")

  assert live.events[-2:] == ["INSERT INTO chunks VALUES (1)", "ROLLBACK"]
  assert "COMMIT" not in live.events
  assert pool.returned == [(live, False)]


def test_connection_broken_mid_query_is_discarded():
  live = FakeConnection()
  pool = FakePool([live])

  with pytest.raises(psycopg2.OperationalError):
    with manager_with(pool).pooled():
      raise psycopg2.OperationalError("connection lost")

  assert pool.returned == [(live, True)]


def test_connection_closed_during_use_is_discarded():
  live = FakeConnection()
  pool = FakePool([live])

  with manager_with(pool).pooled() as conn:
    conn.close()

  assert pool.returned == [(live, True)]


def test_direct_connections_commit_and_close(monkeypatch):
  conn = FakeConnection()
  monkeypatch.setattr(psycopg2, "connect", lambda url: conn)

  with ConnectionManager("postgres://direct", None).direct():
    pass

  assert conn.events == ["COMMIT"]
  assert conn.closed


def test_direct_connections_roll_back_and_close_on_error(monkeypatch):
  conn = FakeConnection()
  monkeypatch.setattr(psycopg2, "connect", lambda url: conn)

  with pytest.raises(ValueError):
    with ConnectionManager("postgres://direct", None).direct():
      raise ValueError("boom")

  assert conn.events == ["ROLLBACK"]
  assert conn.closed


def test_missing_urls_raise():
  manager = ConnectionManager(None, None)
  assert not manager.can_pool

  with pytest.raises(RuntimeError):
    with manager.direct():
      pass

  with pytest.raises(RuntimeError):
    manager.open()
