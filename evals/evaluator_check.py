"""Do what an evaluator does: get a token, connect to /mcp and run one order.

Usage:  python evals/evaluator_check.py https://your-app.onrender.com
The order is placed for a fresh test user and cancelled at the end.
"""

import asyncio
import json
import sys

import httpx
import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Delhi", "budget": 800}


def check(condition: bool, label: str) -> None:
    print(("PASS  " if condition else "FAIL  ") + label)
    if not condition:
        sys.exit(1)


async def call(client, name: str, arguments: dict | None = None):
    result = await client.call_tool(name, arguments or {})
    if result.is_error:
        print(result.content[0].text)
        check(False, name)
    data = result.structured_content
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    check(True, name)
    return data


async def main(base: str) -> None:
    response = httpx.post(f"{base}/api/eval/token", json=PROFILE, timeout=90)
    check(response.is_success and "token" in response.json(), "POST /api/eval/token")
    headers = {"Authorization": f"Bearer {response.json()['token']}"}

    async with httpx2.AsyncClient(headers=headers, timeout=90) as http:
        transport = streamable_http_client(f"{base}/mcp", http_client=http)
        async with Client(transport) as client:
            tools = [tool.name for tool in (await client.list_tools()).tools]
            check(len(tools) == 8, f"8 tools listed: {', '.join(tools)}")

            restaurants = await call(client, "search_restaurants")
            dish = None
            for restaurant in restaurants[:5]:
                menu = await call(
                    client, "get_menu", {"restaurant_id": restaurant["restaurant_id"]}
                )
                affordable = [d for d in menu["dishes"] if d["allowed"] and d["price"] <= 500]
                if affordable:
                    dish = affordable[0]
                    break
            check(dish is not None, "found a safe dish within budget")

            await call(client, "add_to_cart", {"dish_id": dish["dish_id"], "quantity": 1})
            await call(client, "view_cart")
            preview = await call(client, "preview_order")
            print(f"      {dish['name']}: total ₹{preview['total']}")
            order = await call(
                client, "place_order", {"confirmation_id": preview["confirmation_id"]}
            )
            await call(client, "track_order", {"order_id": order["order_id"]})
            cancelled = await call(client, "cancel_order", {"order_id": order["order_id"]})
            check(cancelled["status"] == "CANCELLED", "order cancelled")
    print(json.dumps({"result": "all checks passed"}))


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")  # old Windows consoles cannot print ₹
    if len(sys.argv) != 2:
        sys.exit("Usage: python evals/evaluator_check.py <base url>")
    asyncio.run(main(sys.argv[1].rstrip("/")))