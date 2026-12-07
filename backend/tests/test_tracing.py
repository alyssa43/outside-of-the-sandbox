"""Real SDK verification runs separately because instrumentation is process-global."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tracing import TraceLogger, trace_environment


def test_no_client_without_explicit_enablement_or_key(monkeypatch):
  service = TraceLogger()
  monkeypatch.setenv("RAINDROP_API_KEY", "test-key")
  service.open()
  assert service.client is None
  monkeypatch.setenv("TRACING_ENABLED", "true")
  monkeypatch.setenv("RAINDROP_API_KEY", "")
  service.open()
  assert service.client is None


def test_disabled_tracing_closes_the_underlying_stream():
  closed = []
  def answer():
    try:
      yield "partial"
      yield "rest"
    finally:
      closed.append(True)
  stream = TraceLogger().stream(answer(), session_id="session", visitor_id="visitor", message="q", history=[])
  assert next(stream) == "partial"
  stream.close()
  assert closed == [True]


@pytest.mark.parametrize(("environment", "expected"), [("local", "development"), ("live", "production")])
def test_installed_sdk_streaming_and_thread_contexts(environment, expected):
  result = subprocess.run(
    [sys.executable, str(Path(__file__).with_name("raindrop_probe.py"))],
    cwd=Path(__file__).resolve().parents[1],
    env={**os.environ, "PYTHONPATH": ".", "TRACE_ENVIRONMENT": environment,
      "PROBE_EXPECTED_ENVIRONMENT": expected}, capture_output=True, text=True, timeout=45,
  )
  assert result.returncode == 0, result.stdout + result.stderr
  assert '"verified": true' in result.stdout


@pytest.mark.parametrize(("value", "expected"), [(None, "development"), ("", "development"),
  ("dev", "development"), ("development", "development"), (" PROD ", "production"),
  ("production", "production"), ("staging", "staging")])
def test_environment_labels(monkeypatch, value, expected):
  if value is None:
    monkeypatch.delenv("TRACE_ENVIRONMENT", raising=False)
  else:
    monkeypatch.setenv("TRACE_ENVIRONMENT", value)
  assert trace_environment() == expected
