from fastapi.testclient import TestClient

from app.main import app


def test_frontend_and_assets_are_served() -> None:
    client = TestClient(app)

    assert "/static/app.js" in client.get("/").text
    for name in ("review.html", "invoices.html", "spending.html", "record.html", "app.js", "motion.css"):
        assert client.get(f"/static/{name}").status_code == 200
