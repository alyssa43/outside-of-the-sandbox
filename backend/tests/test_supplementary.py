from types import SimpleNamespace

import pytest
import requests

import assistant.supplementary
from assistant.supplementary import FALLBACK_INSTRUCTIONS, SupplementarySources

SOURCES = {"SRC-A": {"label": "Example", "url": "https://example.com/a"}}


class FakeGet:
  def __init__(self, response=None, error=None):
    self.response = response
    self.error = error
    self.calls = 0

  def __call__(self, url, **kwargs):
    self.calls += 1
    if self.error:
      raise self.error
    return self.response


def ok_response(text="<html>article</html>"):
  return SimpleNamespace(text=text, raise_for_status=lambda: None)


@pytest.fixture
def extract(monkeypatch):
  """Replaces trafilatura so tests control what the article text comes out as."""
  result = SimpleNamespace(text="The article text.")
  monkeypatch.setattr(assistant.supplementary.trafilatura, "extract", lambda html: result.text)
  return result


def test_unknown_source_is_an_error_without_a_request(monkeypatch):
  fake_get = FakeGet(ok_response())
  monkeypatch.setattr(requests, "get", fake_get)

  result = SupplementarySources(SOURCES).fetch("SRC-NOPE")

  assert result.startswith("Error:")
  assert fake_get.calls == 0


def test_request_failure_returns_the_fallback_instructions(monkeypatch, extract):
  monkeypatch.setattr(requests, "get", FakeGet(error=requests.ConnectionError("SSL error")))

  result = SupplementarySources(SOURCES).fetch("SRC-A")

  assert result.startswith("Error:") and FALLBACK_INSTRUCTIONS in result


def test_unreadable_page_returns_an_error(monkeypatch, extract):
  monkeypatch.setattr(requests, "get", FakeGet(ok_response()))
  extract.text = None

  assert SupplementarySources(SOURCES).fetch("SRC-A").startswith("Error:")


def test_success_is_cited_and_cached(monkeypatch, extract):
  fake_get = FakeGet(ok_response())
  monkeypatch.setattr(requests, "get", fake_get)
  sources = SupplementarySources(SOURCES)

  first = sources.fetch("SRC-A")
  second = sources.fetch("SRC-A")

  assert first == "Citation to use for this source: [Example ↗](https://example.com/a)\n\nThe article text."
  assert second == first
  assert fake_get.calls == 1


def test_failures_are_not_cached(monkeypatch, extract):
  monkeypatch.setattr(requests, "get", FakeGet(error=requests.Timeout()))
  sources = SupplementarySources(SOURCES)
  sources.fetch("SRC-A")

  monkeypatch.setattr(requests, "get", FakeGet(ok_response()))
  assert not sources.fetch("SRC-A").startswith("Error:")
