import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from assistant.answer import assistant

# How long a session may sit idle before it's evicted, and how many sessions can exist
# at once. Both exist so a client hammering /chat with fresh session ids can't grow
# memory without bound. In-memory and single-process: fine for one deployed instance,
# would need a shared store (e.g. Redis) behind multiple workers or a restart-safe
# deployment.
SESSION_TTL_SECONDS = 2 * 60 * 60  # 2 hours of inactivity
MAX_SESSIONS = 500

def normalize_session_id(session_id):
  """Normalize session/visitor UUIDs; invalid values are treated as absent.

  A valid UUID is only a correlation ID, not proof that its history still exists.
  """
  if not session_id:
    return None

  try:
    return str(uuid.UUID(session_id))
  except (ValueError, AttributeError, TypeError):
    return None

class SessionStoreFull(Exception):
  """Raised by claim() for a new session when every stored session is still answering,
  so none can be evicted to make room."""


@dataclass
class Session:
  history: Any
  last_used: float
  visitor_id: str


@dataclass(frozen=True)
class SessionClaim:
  session_id: str
  visitor_id: str
  history: Any
  token: str

class SessionStore:
  def __init__(self, new_history, ttl_seconds, max_sessions):
    self.new_history = new_history
    self.ttl_seconds = ttl_seconds
    self.max_sessions = max_sessions

    # OrderedDict so the least-recently-used session is always at the front, letting us
    # evict cheaply once the cap is hit. Each session stores its history, visitor,
    # and last activity time.
    self._sessions = OrderedDict()

    # Sessions currently streaming an answer, mapped to a token unique to the request
    # that claimed it. Only one answer per session runs at a time, so two requests never
    # modify the same history at once. The token means a request can only ever release
    # its own claim, never a later request's.
    #
    # Claims don't expire on a timer: a slow answer must not let a second request in.
    # Only the request that made a claim releases it, when its stream ends (see /chat in
    # server/routes/chat.py); _expire_idle() and _make_room() never remove a session
    # that's answering.
    self._in_flight = {}

    # /chat is a sync endpoint, so FastAPI runs requests on a thread pool and several
    # can touch the dicts above at once.
    self._lock = threading.Lock()

  def claim(self, session_id=None, visitor_id=None):
    """Resume a live conversation or mint a new ID when its history is gone.

    Returns a SessionClaim, or None if this conversation is already answering.
    Creation, expiry, and claiming share one lock so the returned ID always
    identifies the history actually used for this answer.
    """
    with self._lock:
      now = time.monotonic()
      # Expire first, so a session that sat idle too long starts over instead of being
      # picked back up below.
      self._expire_idle(now)

      session = self._sessions.get(session_id)
      if session is None or (visitor_id and visitor_id != session.visitor_id):
        self._make_room()
        session_id = str(uuid.uuid4())
        session = Session(self.new_history(), now, visitor_id or str(uuid.uuid4()))
        self._sessions[session_id] = session
      elif session_id in self._in_flight:
        return None

      token = uuid.uuid4().hex
      self._in_flight[session_id] = token
      session.last_used = now
      self._sessions.move_to_end(session_id)
      return SessionClaim(session_id, session.visitor_id, session.history, token)

  def release(self, session_id, token):
    """Releases the claim only if it's still this request's. Safe to call more than once."""
    with self._lock:
      if self._in_flight.get(session_id) == token:
        del self._in_flight[session_id]

        # Idle time starts when the answer finishes, not when it was asked.
        if session_id in self._sessions:
          self._sessions[session_id].last_used = time.monotonic()
          self._sessions.move_to_end(session_id)

  # Sessions that are answering are never expired or evicted, so a claim is only ever
  # released by the request that made it.

  # Callers must hold self._lock.
  def _expire_idle(self, now):
    expired = [
      sid for sid, session in self._sessions.items()
      if now - session.last_used > self.ttl_seconds and sid not in self._in_flight
    ]

    for sid in expired:
      del self._sessions[sid]

  # Callers must hold self._lock.
  def _make_room(self):
    """Evicts least-recently-used idle sessions until one more fits. If every session is
    answering, refuses the new one instead: a waiting stream holds no server thread, so
    nothing else would stop open connections from growing the store without limit."""
    # Least-recently-used first, since the OrderedDict keeps them at the front.
    evictable = (sid for sid in list(self._sessions) if sid not in self._in_flight)

    while len(self._sessions) >= self.max_sessions:
      sid = next(evictable, None)
      if sid is None:
        raise SessionStoreFull()
      del self._sessions[sid]

session_store = SessionStore(assistant.new_history, SESSION_TTL_SECONDS, MAX_SESSIONS)
