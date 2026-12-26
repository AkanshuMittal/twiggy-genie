import asyncio
import json
from dataclasses import dataclass
from typing import Any

import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client


@dataclass
class ToolOutcome:
    ok: bool
    data: Any = None
    code: str = ""
    message: str = ""


def _outcome(result) -> ToolOutcome:
    if not result.is_error:
        data = result.structured_content
        if isinstance(data, dict) and set(data) == {"result"}:  # list results
            data = data["result"]
        return ToolOutcome(True, data)
    text = result.content[0].text if result.content else "Tool failed"
    start = text.find("{")
    if start >= 0:
        try:
            error = json.loads(text[start:])
            return ToolOutcome(
                False, error, error.get("code", "ERROR"), error.get("message", text)
            )
        except json.JSONDecodeError:
            pass
    return ToolOutcome(False, None, "TOOL_ERROR", text[:400])


class GenieSession:
    """One authenticated MCP connection. The token is held here and nowhere else:
    it never enters the prompt, the conversation memory or a log."""

    def __init__(self, api_url: str, token: str):
        self._url = f"{api_url.rstrip('/')}/mcp"
        self._token = token

    async def __aenter__(self) -> "GenieSession":
        self._http = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {self._token}"},
            timeout=75,  # a free server can need about a minute to wake up
        )
        await self._http.__aenter__()
        try:
            self._client = Client(streamable_http_client(self._url, http_client=self._http))
            await self._client.__aenter__()
        except BaseException:
            await self._http.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, *exc) -> None:
        try:
            await self._client.__aexit__(*exc)
        finally:
            await self._http.__aexit__(*exc)

    async def tools(self) -> list:
        return (await self._client.list_tools()).tools

    async def call(self, name: str, arguments: dict) -> ToolOutcome:
        return _outcome(await self._client.call_tool(name, arguments))


def call_tool(api_url: str, token: str, name: str, arguments: dict | None = None) -> ToolOutcome:
    """One tool call from ordinary (synchronous) code, used by the cart panel."""

    async def run() -> ToolOutcome:
        async with GenieSession(api_url, token) as session:
            return await session.call(name, arguments or {})

    return asyncio.run(run())