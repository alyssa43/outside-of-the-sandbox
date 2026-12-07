from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import server.routes.status as status_route
from server.app import app

client = TestClient(app)


def test_health():
  response = client.get("/health")
  assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(("reachable", "code", "body"), [(True, 200, "ok"), (False, 503, "unavailable")])
def test_health_db_reports_whether_the_database_answers(monkeypatch, reachable, code, body):
  monkeypatch.setattr(status_route, "database", SimpleNamespace(ping=lambda: reachable))
  response = client.get("/health/db")
  assert response.status_code == code
  assert response.json() == {"database": body}


@pytest.mark.parametrize("available", [True, False])
def test_assistant_status_reports_database_availability(monkeypatch, available):
  monkeypatch.setattr(status_route, "database", SimpleNamespace(is_available=lambda: available))
  assert client.get("/assistant/status").json() == {"available": available}
