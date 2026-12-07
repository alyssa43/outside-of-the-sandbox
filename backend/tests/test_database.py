from contextlib import contextmanager
from types import SimpleNamespace

import psycopg2
import pytest
from psycopg2.errors import QueryCanceled

import db.database
from db.database import RETRY_INTERVAL_SECONDS, DatabaseManager


class FakeConnections:
  """Stands in for ConnectionManager. Set `error` to make the next pooled() raise it."""

  def __init__(self, can_pool=True):
    self.can_pool = can_pool
    self.error = None
    self.pooled_calls = 0

  def open(self):
    pass

  def close(self):
    pass

  @contextmanager
  def pooled(self):
    self.pooled_calls += 1
    if self.error is not None:
      raise self.error
    yield "conn"


class Clock:
  def __init__(self):
    self.now = 1000.0

  def monotonic(self):
    return self.now


@pytest.fixture
def clock(monkeypatch):
  clock = Clock()
  monkeypatch.setattr(db.database, "time", SimpleNamespace(monotonic=clock.monotonic))
  return clock


def test_opens_when_the_database_is_reachable(clock):
  database = DatabaseManager(FakeConnections())
  database.open_or_disable()
  assert database.is_available()


def test_missing_pooled_url_disables_the_assistant_without_retrying(clock):
  connections = FakeConnections(can_pool=False)
  database = DatabaseManager(connections)

  database.open_or_disable()
  clock.now += RETRY_INTERVAL_SECONDS * 10

  assert not database.is_available()
  assert connections.pooled_calls == 0


def test_startup_failure_disables_the_assistant(clock):
  connections = FakeConnections()
  connections.error = psycopg2.OperationalError("unreachable")
  database = DatabaseManager(connections)

  database.open_or_disable()

  assert not database.is_available()


def test_lost_connection_disables_the_assistant(clock):
  connections = FakeConnections()
  database = DatabaseManager(connections)
  database.open_or_disable()

  connections.error = psycopg2.OperationalError("connection lost")
  with pytest.raises(psycopg2.OperationalError):
    with database._pooled():
      pass

  assert database.available is False


def test_ping_checks_the_database_every_time(clock):
  connections = FakeConnections()
  database = DatabaseManager(connections)
  database.open_or_disable()
  calls_after_startup = connections.pooled_calls

  assert database.ping()
  assert database.ping()
  assert connections.pooled_calls == calls_after_startup + 2


def test_failed_ping_disables_the_assistant(clock):
  connections = FakeConnections()
  database = DatabaseManager(connections)
  database.open_or_disable()

  connections.error = psycopg2.OperationalError("connection lost")

  assert database.ping() is False
  assert database.available is False


def test_ping_without_pooled_url_fails_without_connecting(clock):
  connections = FakeConnections(can_pool=False)
  database = DatabaseManager(connections)

  assert database.ping() is False
  assert connections.pooled_calls == 0


def test_query_timeout_does_not_disable_the_assistant(clock):
  connections = FakeConnections()
  database = DatabaseManager(connections)
  database.open_or_disable()

  connections.error = QueryCanceled("canceling statement due to statement timeout")
  with pytest.raises(QueryCanceled):
    with database._pooled():
      pass

  assert database.available is True


def test_retries_are_throttled_and_a_successful_retry_re_enables(clock):
  connections = FakeConnections()
  connections.error = psycopg2.OperationalError("unreachable")
  database = DatabaseManager(connections)
  database.open_or_disable()
  attempts_after_startup = connections.pooled_calls

  # Too soon to retry, even though the database is back.
  connections.error = None
  clock.now += RETRY_INTERVAL_SECONDS - 1
  assert not database.is_available()
  assert connections.pooled_calls == attempts_after_startup

  clock.now += 1
  assert database.is_available()
  assert connections.pooled_calls == attempts_after_startup + 1
