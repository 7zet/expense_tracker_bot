from httpx import ASGITransport, AsyncClient

from app.api.main import create_app


async def test_health_returns_ok() -> None:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "app": "expense_tracker"}


async def test_openapi_schema_is_served() -> None:
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/openapi.json")
    assert response.status_code == 200
    assert "/health" in response.json()["paths"]
