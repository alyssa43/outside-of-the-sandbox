from types import SimpleNamespace

import pytest

import server.rate_limit
from server.rate_limit import RateLimiter


class Clock:
  def __init__(self):
    self.now = 1000.0

  def monotonic(self):
    return self.now


@pytest.fixture
def clock(monkeypatch):
  clock = Clock()
  monkeypatch.setattr(server.rate_limit, "time", SimpleNamespace(monotonic=clock.monotonic))
  return clock


def test_limits_each_ip_separately(clock):
  limiter = RateLimiter(max_requests=2, window_seconds=60)

  assert not limiter.is_limited("1.1.1.1")
  assert not limiter.is_limited("1.1.1.1")
  assert limiter.is_limited("1.1.1.1")
  assert not limiter.is_limited("2.2.2.2")


def test_requests_are_allowed_again_once_the_window_passes(clock):
  limiter = RateLimiter(max_requests=1, window_seconds=60)
  limiter.is_limited("1.1.1.1")
  assert limiter.is_limited("1.1.1.1")

  clock.now += 61
  assert not limiter.is_limited("1.1.1.1")


def test_rejected_requests_do_not_extend_the_window(clock):
  limiter = RateLimiter(max_requests=1, window_seconds=60)
  limiter.is_limited("1.1.1.1")

  clock.now += 30
  assert limiter.is_limited("1.1.1.1")

  clock.now += 31
  assert not limiter.is_limited("1.1.1.1")


def test_sweep_forgets_ips_with_no_recent_requests(clock):
  limiter = RateLimiter(max_requests=5, window_seconds=60)
  limiter.is_limited("gone")

  clock.now += 61
  limiter.is_limited("new")

  assert "gone" not in limiter._request_log
  assert "new" in limiter._request_log
