import json
import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.probe_logging import ProbeRequestLoggingMiddleware


@pytest.mark.parametrize("enabled", [True, False])
def test_probe_logging_preserves_responses_and_only_logs_selected_paths(caplog, enabled):
  app = FastAPI()
  app.add_middleware(ProbeRequestLoggingMiddleware, enabled=enabled)

  @app.get("/health")
  def health():
    return {"status": "ok"}

  client = TestClient(app)
  with caplog.at_level(logging.INFO, logger="server.probes"):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert client.get("/v1/models").status_code == 404
    assert client.get("/health/db").status_code == 404
    assert client.post("/chat", json={"message": "private question"}).status_code == 404

  records = [r for r in caplog.records if r.name == "server.probes"]
  payloads = [json.loads(r.getMessage().removeprefix("probe_request ")) for r in records]
  assert [(p["path"], p["status"]) for p in payloads] == (
    [("/health", 200), ("/v1/models", 404)] if enabled else []
  )
  assert "private question" not in "".join(r.getMessage() for r in records)


def test_probe_headers_identify_caller_without_logging_credentials(caplog):
  app = FastAPI()
  app.add_middleware(ProbeRequestLoggingMiddleware, enabled=True)
  with caplog.at_level(logging.INFO, logger="server.probes"):
    response = TestClient(app).get("/v1/models?key=request-secret", headers={
      "Origin": "chrome-extension://example-extension",
      "Referer": "https://user:password@example.test/settings?token=referer-secret#private-fragment",
      "User-Agent": "Model discovery client/1.0\nextra line",
      "Authorization": "Bearer authorization-secret",
      "Cookie": "session=cookie-secret",
    })

  assert response.status_code == 404
  records = [r for r in caplog.records if r.name == "server.probes"]
  assert len(records) == 1
  text = records[0].getMessage()
  payload = json.loads(text.removeprefix("probe_request "))
  assert payload["origin"] == "chrome-extension://example-extension"
  assert payload["referer"] == "https://example.test/settings"
  assert payload["user_agent"] == "Model discovery client/1.0\nextra line"
  assert payload["client"][0] == "testclient"
  assert "\n" not in text
  for secret in ("password", "request-secret", "referer-secret", "private-fragment",
                 "authorization-secret", "cookie-secret"):
    assert secret not in text
