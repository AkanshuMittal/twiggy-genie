from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from app.api.routes import auth, cart, eval, health, home, orders, restaurants, users
from app.core.config import get_settings
from app.core.logs import setup_logging
from app.db.session import get_db
from app.mcp_server.server import build_http_app, build_server


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    # A session manager can start only once, so build a new server each startup.
    public_url = get_settings().public_url
    # MCP tools use the same session dependency (and test override) as REST.
    server = build_server(
        lambda: app.dependency_overrides.get(get_db, get_db), public_url
    )
    app.state.mcp_app = build_http_app(server, public_url)
    async with server.session_manager.run():
        yield


class McpEndpoint:
    """Hands /mcp requests to the server built at startup."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await scope["app"].state.mcp_app(scope, receive, send)


app = FastAPI(title="Twiggy Genie API", lifespan=lifespan)
app.router.routes.append(Route("/mcp", endpoint=McpEndpoint()))
app.include_router(home.router)
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(eval.router)

@app.exception_handler(RequestValidationError)
def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # FastAPI's default response echoes the submitted input, including passwords.
    errors = [
        {"loc": error["loc"], "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})