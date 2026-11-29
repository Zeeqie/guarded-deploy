"""Demo only (never merged): a deliberately failing test, to show CI going red."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_status_is_healthy():
    assert TestClient(app).get("/health").json()["status"] == "healthy"  # it is "ok"
