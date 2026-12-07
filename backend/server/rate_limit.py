import threading
import time
from collections import defaultdict, deque

# Simple per-IP sliding-window rate limit, to keep any one caller from running up the
# OpenAI bill. In-memory and single-process, same as the sessions.
MAX_REQUESTS = 20
WINDOW_SECONDS = 5 * 60

class RateLimiter:
  def __init__(self, max_requests, window_seconds):
    self.max_requests = max_requests
    self.window_seconds = window_seconds
    # Each client IP mapped to the times of its recent requests, oldest first
    self._request_log = defaultdict(deque)
    self._last_sweep = time.monotonic()
    self._lock = threading.Lock()

  def is_limited(self, client_ip):
    """Records a request from client_ip, or returns True if it's already over the limit."""
    with self._lock:
      now = time.monotonic()
      self._sweep_if_due(now)

      timestamps = self._request_log[client_ip]
      self._drop_expired(timestamps, now)

      if len(timestamps) >= self.max_requests:
        return True

      timestamps.append(now)
      return False

  def _drop_expired(self, timestamps, now):
    while timestamps and now - timestamps[0] > self.window_seconds:
      timestamps.popleft()

  # Callers must hold self._lock.
  def _sweep_if_due(self, now):
    """Once per window, forgets IPs with no recent requests, so callers who never come
    back don't stay in memory forever."""
    if now - self._last_sweep < self.window_seconds:
      return

    self._last_sweep = now
    for client_ip in list(self._request_log):
      timestamps = self._request_log[client_ip]
      self._drop_expired(timestamps, now)
      if not timestamps:
        del self._request_log[client_ip]


rate_limiter = RateLimiter(MAX_REQUESTS, WINDOW_SECONDS)
