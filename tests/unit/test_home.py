from fastapi.testclient import TestClient

from app.main import app


def test_home_page_explains_how_to_test(monkeypatch):
    monkeypatch.delenv("WEB_APP_URL", raising=False)
    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert "/api/eval/token" in response.text and "/mcp" in response.text
    assert "Open the Genie web app" not in response.text


def test_home_page_links_the_web_app_when_set(monkeypatch):
    monkeypatch.setenv("WEB_APP_URL", "https://genie.example.app")
    assert 'href="https://genie.example.app"' in TestClient(app).get("/").text