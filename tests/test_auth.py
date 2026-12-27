import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import app


@pytest.fixture
def client(monkeypatch) -> TestClient:
    monkeypatch.setattr(auth.settings, "demo_password", "s3cret")
    return TestClient(app, follow_redirects=False)


def test_visitors_without_a_session_are_turned_away(client: TestClient) -> None:
    assert client.get("/", headers={"accept": "text/html"}).headers["location"] == "/login"
    assert client.get("/invoices").status_code == 401
    assert client.get("/login").status_code == 200
    assert client.get("/health").status_code == 200


def test_password_sign_in_and_sign_out(client: TestClient) -> None:
    wrong = client.post("/auth/login", json={"username": "demo", "password": "no"})
    assert wrong.status_code == 401

    right = client.post("/auth/login", json={"username": "demo", "password": "s3cret"})
    assert right.status_code == 204
    assert client.get("/").status_code == 200

    client.post("/auth/logout")
    assert client.get("/invoices").status_code == 401


def test_demo_entry_and_forged_cookie(client: TestClient) -> None:
    client.cookies.set(auth.COOKIE, "9999999999.forged")
    assert client.get("/").status_code == 401

    client.cookies.clear()
    assert client.post("/auth/demo").status_code == 204
    assert client.get("/").status_code == 200
