import threading
import uuid
from types import SimpleNamespace

import pytest

import server.sessions
from server.sessions import SessionStore, SessionStoreFull, normalize_session_id


class Clock:
  def __init__(self):
    self.now = 1000.0

  def monotonic(self):
    return self.now


@pytest.fixture
def clock(monkeypatch):
  clock = Clock()
  monkeypatch.setattr(server.sessions, "time", SimpleNamespace(monotonic=clock.monotonic))
  return clock


def make_store(ttl_seconds=60, max_sessions=3):
  return SessionStore(list, ttl_seconds, max_sessions)


def use(store, session_id=None, visitor_id=None):
  """Claims and immediately releases a conversation, like one finished answer."""
  claim = store.claim(session_id, visitor_id)
  store.release(claim.session_id, claim.token)
  return claim


def test_second_claim_on_an_answering_session_is_rejected(clock):
  store = make_store()
  claim = store.claim()
  assert store.claim(claim.session_id, claim.visitor_id) is None


def test_release_frees_the_session_and_keeps_its_history(clock):
  store = make_store()
  claim = store.claim()
  claim.history.append("turn")
  store.release(claim.session_id, claim.token)

  again = store.claim(claim.session_id, claim.visitor_id)
  assert again.session_id == claim.session_id
  assert again.visitor_id == claim.visitor_id
  assert again.history is claim.history


def test_only_the_matching_token_releases_a_claim(clock):
  store = make_store()
  claim = store.claim()
  store.release(claim.session_id, "someone-elses-token")
  assert store.claim(claim.session_id) is None

  store.release(claim.session_id, claim.token)
  again = store.claim(claim.session_id)
  store.release(claim.session_id, claim.token)  # stale cleanup cannot release a later answer
  assert store.claim(claim.session_id) is None
  store.release(again.session_id, again.token)
  assert store.claim(claim.session_id) is not None


def test_expired_history_gets_a_new_conversation_but_the_same_visitor(clock):
  store = make_store(ttl_seconds=60)
  old = use(store)
  old.history.append("previous turn")

  clock.now += 61
  new = use(store, old.session_id, old.visitor_id)
  assert new.session_id != old.session_id
  assert new.visitor_id == old.visitor_id
  assert new.history == [] and new.history is not old.history
  assert old.session_id not in store._sessions


def test_restarted_store_never_reuses_a_conversation_id_without_history():
  old = use(make_store())
  old.history.append("previous turn")

  new = use(make_store(), old.session_id, old.visitor_id)
  assert new.session_id != old.session_id
  assert new.visitor_id == old.visitor_id
  assert new.history == []


def test_clear_starts_another_conversation_for_the_same_visitor():
  store = make_store()
  old = use(store)
  new = use(store, visitor_id=old.visitor_id)
  assert new.session_id != old.session_id
  assert new.visitor_id == old.visitor_id
  assert new.history is not old.history


def test_a_different_visitor_does_not_resume_another_visitors_history():
  store = make_store()
  old = use(store)
  old.history.append("previous turn")
  visitor_id = str(uuid.uuid4())
  new = use(store, old.session_id, visitor_id)
  assert new.visitor_id == visitor_id
  assert new.session_id != old.session_id
  assert new.history == []
  assert use(store, old.session_id, old.visitor_id).history is old.history


def test_answering_sessions_never_expire(clock):
  store = make_store(ttl_seconds=60)
  claim = store.claim()
  clock.now += 3600
  use(store)  # triggers a prune
  store.release(claim.session_id, claim.token)
  assert use(store, claim.session_id).history is claim.history


def test_least_recently_used_session_is_evicted(clock):
  store = make_store(max_sessions=3)
  a, b, c = [use(store) for _ in range(3)]
  use(store, a.session_id)  # b is now least recently used
  d = use(store)
  assert set(store._sessions) == {a.session_id, c.session_id, d.session_id}
  assert use(store, a.session_id).history is a.history
  resumed_b = use(store, b.session_id, b.visitor_id)
  assert resumed_b.session_id != b.session_id
  assert resumed_b.visitor_id == b.visitor_id
  assert resumed_b.history is not b.history


def test_store_never_exceeds_max_sessions(clock):
  store = make_store(max_sessions=3)
  for _ in range(10):
    use(store)
    assert len(store._sessions) <= 3


def test_answering_sessions_are_never_evicted(clock):
  store = make_store(max_sessions=2)
  busy = store.claim()
  for _ in range(5):
    use(store)
  assert busy.session_id in store._sessions
  store.release(busy.session_id, busy.token)
  assert use(store, busy.session_id).history is busy.history


def test_store_full_of_answering_sessions_refuses_new_ones(clock):
  store = make_store(max_sessions=2)
  a, b = store.claim(), store.claim()
  with pytest.raises(SessionStoreFull):
    store.claim()
  assert set(store._sessions) == {a.session_id, b.session_id}
  assert set(store._in_flight) == {a.session_id, b.session_id}


def test_full_store_still_serves_its_existing_sessions(clock):
  store = make_store(max_sessions=2)
  a = use(store)
  b, c = store.claim(), store.claim()  # evicts idle a
  assert store.claim(b.session_id) is None  # busy, rather than a full-store error
  with pytest.raises(SessionStoreFull):
    store.claim(a.session_id, a.visitor_id)
  assert c.session_id in store._sessions


def test_concurrent_claims_have_exactly_one_winner():
  store = make_store()
  initial = use(store)
  barrier = threading.Barrier(20)
  results = []

  def claim():
    barrier.wait()
    results.append(store.claim(initial.session_id, initial.visitor_id))

  threads = [threading.Thread(target=claim) for _ in range(20)]
  for thread in threads:
    thread.start()
  for thread in threads:
    thread.join()
  assert sum(result is not None for result in results) == 1


def test_normalize_session_id_accepts_uuids():
  session_id = str(uuid.uuid4())
  assert normalize_session_id(session_id) == session_id
  assert normalize_session_id(session_id.upper()) == session_id


@pytest.mark.parametrize("value", [None, "", "not-a-uuid", "x" * 10_000, 12345])
def test_normalize_session_id_rejects_anything_else(value):
  assert normalize_session_id(value) is None
