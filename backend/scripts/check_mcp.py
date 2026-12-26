"""Check a running Twiggy MCP server from the outside, the way the hackathon's tests will. Run it after every deployment.

From backend/:  python -m scripts.check_mcp https://your-site.example     (default: http://localhost:8000)
Uses only fresh test users. The one order it places is cancelled at the end.
"""

import asyncio
import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

TOOLS_THE_BRIEF_REQUIRES = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order",
}  # fmt: skip
TEST_PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 5000}


class CheckFailedError(Exception):
    pass


def expect(is_true: bool, what_should_be_true: str) -> None:
    if not is_true:
        raise CheckFailedError(what_should_be_true)
    print(f"  ok    {what_should_be_true}")


def create_test_user(server_url: str) -> str:
    answer = httpx.post(f"{server_url}/api/eval/token", json=TEST_PROFILE, timeout=60)
    expect(answer.status_code == 200 and "token" in answer.json(), "POST /api/eval/token returns a token")
    return answer.json()["token"]


@asynccontextmanager
async def connect_as(server_url: str, token: str) -> AsyncIterator[tuple]:
    """Gives (session, call). call(name, **arguments) returns (worked, data)."""
    async with (
        httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60) as http_client,
        streamable_http_client(f"{server_url}/mcp", http_client=http_client) as (read, write, _get_session_id),
        ClientSession(read, write) as session,
    ):
        await session.initialize()

        async def call(tool_name: str, **arguments):
            result = await session.call_tool(tool_name, arguments)
            return not result.isError, result.structuredContent or json.loads(result.content[0].text)

        yield session, call


async def check_everything(server_url: str) -> None:
    for wrong_headers in ({}, {"Authorization": "Bearer twg_made_up"}):
        answer = httpx.post(f"{server_url}/mcp", json={}, headers=wrong_headers, timeout=60)
        expect(answer.status_code == 401, f"/mcp refuses {'a made-up' if wrong_headers else 'a missing'} token")
    token = create_test_user(server_url)
    from_a_website = {"Authorization": f"Bearer {token}", "Origin": "https://evil.example"}
    answer = httpx.post(f"{server_url}/mcp", json={}, headers=from_a_website, timeout=60)
    expect(answer.status_code == 403, "/mcp refuses requests sent by a foreign website")

    async with connect_as(server_url, token) as (session, call):
        tools = (await session.list_tools()).tools
        expect({tool.name for tool in tools} >= TOOLS_THE_BRIEF_REQUIRES, "all 8 required tools are there")
        expect(all(tool.inputSchema and tool.outputSchema for tool in tools), "every tool has input and output schemas")

        _, found = await call("search_restaurants", max_total=1500)  # above ₹2,000 an order needs a second yes
        expect(found["count"] > 0, "search finds restaurants (if not: is it night in India? See ENFORCE_OPEN_HOURS)")
        dishes = [dish for restaurant in found["results"] for dish in restaurant["top_dishes"]]
        expect(all("peanut" not in dish["allergens"] for dish in dishes), "search shows no dish with the user's allergen")

        refusals = []
        for restaurant in found["results"]:
            _, menu = await call("get_menu", restaurant_id=restaurant["restaurant_id"], only_safe=False)
            for dish in [dish for dish in menu["items"] if not dish["safe_for_you"]][:3]:
                worked, problem = await call("add_to_cart", dish_id=dish["dish_id"])
                refusals.append(not worked and problem["code"] == "blocked_by_guardrail")
        expect(all(refusals), f"add_to_cart refuses unsafe dishes ({len(refusals)} tried)")
        worked, problem = await call("search_restaurants", max_eta=30)
        expect(not worked and "max_eta_min" in problem["message"], "a misspelled argument is reported, not ignored")

        _, cart = await call("add_to_cart", dish_id=dishes[0]["dish_id"])
        expect(cart["item_count"] == 1, "add_to_cart adds a safe dish")
        worked, problem = await call("place_order", confirmation_id="cnf_made_up")
        expect(not worked and problem["code"] == "confirmation_not_found", "place_order refuses a made-up confirmation id")
        _, preview = await call("preview_order")
        confirmation_id = preview["confirmation_id"]
        async with connect_as(server_url, create_test_user(server_url)) as (_session, call_as_stranger):
            worked, _problem = await call_as_stranger("place_order", confirmation_id=confirmation_id)
            expect(not worked, "place_order refuses another user's confirmation id")
        worked, order = await call("place_order", confirmation_id=confirmation_id, expected_total=preview["cart"]["total"])
        expect(worked and order["status"] == "PLACED", "place_order works with the real confirmation id")
        _, same_order = await call("place_order", confirmation_id=confirmation_id)
        expect(same_order["order_id"] == order["order_id"], "sending it twice returns the same order")
        _, tracked = await call("track_order")
        expect(tracked["order_id"] == order["order_id"], "track_order finds the latest order")
        worked, _cancelled = await call("cancel_order", order_id=order["order_id"], reason="automatic check")
        expect(worked, "cancel_order cancels it")


def run_checks_from_command_line() -> None:
    server_url = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
    print(f"Checking {server_url}")
    try:
        asyncio.run(check_everything(server_url))
    except* CheckFailedError as failed_checks:
        raise SystemExit(f"  FAIL  {failed_checks.exceptions[0]}") from None
    except* httpx.HTTPError as connection_problems:
        raise SystemExit(f"  FAIL  can't reach the server: {connection_problems.exceptions[0]}") from None
    print("Everything works.")


if __name__ == "__main__":
    run_checks_from_command_line()
