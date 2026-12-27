from fastapi.testclient import TestClient

from app import auth
from app.main import app


def test_password_protects_everything_but_health(monkeypatch) -> None:
    monkeypatch.setattr(auth.settings, "demo_password", "s3cret")
    client = TestClient(app)

    assert client.get("/health").status_code == 200
    assert client.get("/").status_code == 401
    assert client.get("/", auth=("demo", "wrong")).status_code == 401
    assert client.get("/", auth=("demo", "s3cret")).status_code == 200
