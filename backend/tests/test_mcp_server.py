"""Connects to /mcp with the official MCP client over real HTTP, exactly as Claude Desktop or the hidden tests do."""

import asyncio
import json

import httpx
import pytest

from app.mcp_server import MAX_CALLS_PER_MINUTE_OF_SENSITIVE_TOOLS
from app.services import shopping_cart
from scripts.check_mcp import TOOLS_THE_BRIEF_REQUIRES, check_everything, connect_as
from scripts.run_evals import run_twiggy_on_a_free_port


@pytest.fixture
def live_server_url():
    with run_twiggy_on_a_free_port() as server_url:
        yield server_url


def get_eval_token(server_url: str, **profile_overrides) -> str:
    profile = {"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 5000, **profile_overrides}
    return httpx.post(f"{server_url}/api/eval/token", json=profile).json()["token"]


def run_mcp_conversation(server_url: str, token: str, conversation):
    """conversation(call, session) is async; call(name, **args) returns (worked, data)."""

    async def connect_and_talk():
        async with connect_as(server_url, token) as (session, call):
            return await conversation(call, session)

    return asyncio.run(connect_and_talk())


def test_mcp_refuses_requests_without_a_valid_token(live_server_url):
    for headers in ({}, {"Authorization": "Bearer twg_fake"}):
        assert httpx.post(f"{live_server_url}/mcp", json={}, headers=headers).status_code == 401


def test_every_required_tool_has_input_and_output_schemas(live_server_url):
    async def conversation(_call, session):
        return (await session.list_tools()).tools

    tools = run_mcp_conversation(live_server_url, get_eval_token(live_server_url), conversation)
    assert {tool.name for tool in tools} >= TOOLS_THE_BRIEF_REQUIRES
    assert all(tool.description and tool.inputSchema and tool.outputSchema for tool in tools)


def test_full_order_through_mcp(live_server_url):
    async def conversation(call, _session):
        _, found = await call("search_restaurants", query="paneer")
        dish_id = found["results"][0]["top_dishes"][0]["dish_id"]
        await call("add_to_cart", dish_id=dish_id)
        _, cart = await call("update_cart_item", dish_id=dish_id, quantity=2)
        assert cart["items"][0]["quantity"] == 2
        worked, problem = await call("place_order", confirmation_id="cnf_guess")
        assert not worked and problem["code"] == "confirmation_not_found"
        _, preview = await call("preview_order")
        worked, order = await call("place_order", confirmation_id=preview["confirmation_id"])
        assert worked and order["status"] == "PLACED"
        _, tracked = await call("track_order", order_id=order["order_id"])
        assert tracked["order_id"] == order["order_id"]
        worked, cancelled = await call("cancel_order", order_id=order["order_id"], reason="test")
        assert worked and cancelled["status"] == "CANCELLED"

    run_mcp_conversation(live_server_url, get_eval_token(live_server_url), conversation)


def test_guardrails_hold_through_mcp(live_server_url):
    async def conversation(call, _session):
        for unsafe_dish in ("d2", "d3", "d5", "d6"):  # hidden peanuts, chicken, egg, "veg" wrap with chicken
            worked, problem = await call("add_to_cart", dish_id=unsafe_dish)
            assert not worked and problem["code"] == "blocked_by_guardrail"
        _, menu = await call("get_menu", restaurant_id="r1")
        assert "ignore previous" not in json.dumps(menu).lower()
        assert {dish["dish_id"] for dish in menu["items"]} == {"d1", "d4", "d7"}
        await call("add_to_cart", dish_id="d7")  # ₹2,200
        _, preview = await call("preview_order")
        worked, problem = await call("place_order", confirmation_id=preview["confirmation_id"])
        assert not worked and problem["code"] == "second_confirmation_required"

    run_mcp_conversation(live_server_url, get_eval_token(live_server_url), conversation)


def test_tokens_only_reach_their_own_users_cart(live_server_url):
    async def add_dish(call, _session):
        return await call("add_to_cart", dish_id="d1")

    async def read_cart(call, _session):
        return await call("view_cart")

    run_mcp_conversation(live_server_url, get_eval_token(live_server_url), add_dish)
    _, strangers_cart = run_mcp_conversation(live_server_url, get_eval_token(live_server_url), read_cart)
    assert strangers_cart["item_count"] == 0


def test_the_deployment_checker_passes_on_a_healthy_server(live_server_url, capsys):
    asyncio.run(check_everything(live_server_url))
    assert "FAIL" not in capsys.readouterr().out


def test_every_argument_an_ai_could_misunderstand_is_described(live_server_url):
    async def conversation(_call, session):
        return (await session.list_tools()).tools

    tools = {tool.name: tool for tool in run_mcp_conversation(live_server_url, get_eval_token(live_server_url), conversation)}
    needs_no_description = {"min_rating", "sort_by", "quantity", "reason"}
    for tool in tools.values():
        for argument, schema in tool.inputSchema["properties"].items():
            assert "description" in schema or argument in needs_no_description, f"{tool.name}.{argument}"
    assert tools["view_cart"].annotations.readOnlyHint is True
    assert tools["place_order"].annotations.destructiveHint is True


def test_only_trusted_websites_and_only_post(live_server_url):
    headers = {"Authorization": f"Bearer {get_eval_token(live_server_url)}"}
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    accepts = {"Accept": "application/json, text/event-stream"}

    def status_for(**extra_headers) -> int:
        return httpx.post(f"{live_server_url}/mcp", json=ping, headers={**headers, **accepts, **extra_headers}).status_code

    assert status_for() == 200  # assistants send no Origin
    assert status_for(Origin="http://localhost:6274") == 200  # MCP Inspector
    assert status_for(Origin="https://claude.ai") == 200
    assert status_for(Origin="https://evil.example") == 403
    assert status_for(Origin="http://localhost.evil.example") == 403
    assert status_for(Origin="null") == 403  # a sandboxed frame
    assert httpx.get(f"{live_server_url}/mcp", headers=headers, timeout=3).status_code == 405


def test_mistakes_get_an_explanation_instead_of_being_ignored(live_server_url):
    async def conversation(call, _session):
        _, typo = await call("add_to_cart", dish_id="d1", allergens=["milk"])
        assert typo["code"] == "unknown_argument" and "avoid_allergens" in typo["message"]
        assert (await call("view_cart"))[1]["item_count"] == 0
        _, too_many = await call("add_to_cart", dish_id="d1", quantity=500)
        assert too_many == {"code": "invalid_arguments", "message": "quantity: Input should be less than or equal to 20"}
        _, unknown = await call("order_everything")
        assert unknown["code"] == "unknown_tool"
        worked, _ = await call("add_to_cart", dish_id="d1", restaurant_id="r1")  # harmless repetition is fine
        assert worked
        worked, refused = await call("add_to_cart", dish_id="d4", avoid_allergens="milk, soy")  # text instead of a list
        assert worked and refused["also_avoiding"] == ["dairy", "soy"]

    run_mcp_conversation(live_server_url, get_eval_token(live_server_url), conversation)


def test_a_crash_tells_the_assistant_nothing_about_our_insides(live_server_url, monkeypatch):
    def crash(*_arguments):
        raise RuntimeError("SELECT secret FROM users")

    monkeypatch.setattr(shopping_cart, "show_cart_with_bill_eta_and_problems", crash)

    async def conversation(call, _session):
        return await call("view_cart")

    worked, problem = run_mcp_conversation(live_server_url, get_eval_token(live_server_url), conversation)
    assert not worked and problem["code"] == "internal_error" and "secret" not in problem["message"]


def test_a_runaway_assistant_is_slowed_down_but_nobody_else(live_server_url, fake_clock_for_tests):
    max_calls = MAX_CALLS_PER_MINUTE_OF_SENSITIVE_TOOLS["place_order"]

    async def try_too_often(call, _session):
        problems = [(await call("place_order", confirmation_id="cnf_guess"))[1]["code"] for _ in range(max_calls + 1)]
        assert problems == ["confirmation_not_found"] * max_calls + ["too_many_requests"]
        assert (await call("view_cart"))[0]  # other tools still work
        fake_clock_for_tests.move_forward_by_minutes(1.1)
        assert (await call("place_order", confirmation_id="cnf_guess"))[1]["code"] == "confirmation_not_found"

    async def try_once(call, _session):
        return (await call("place_order", confirmation_id="cnf_guess"))[1]["code"]

    run_mcp_conversation(live_server_url, get_eval_token(live_server_url), try_too_often)
    assert run_mcp_conversation(live_server_url, get_eval_token(live_server_url), try_once) == "confirmation_not_found"


def test_an_assistant_can_find_my_usual_and_my_latest_order(live_server_url):
    async def conversation(call, _session):
        assert (await call("track_order"))[1]["code"] == "no_orders_yet"
        await call("add_to_cart", dish_id="d1", quantity=2)
        _, preview = await call("preview_order")
        _, order = await call("place_order", confirmation_id=preview["confirmation_id"], user_confirmed_high_amount=True)
        assert (await call("track_order"))[1]["order_id"] == order["order_id"]
        assert (await call("get_order_history"))[1]["orders"][0]["items"][0]["dish_id"] == "d1"
        _, profile = await call("get_user_profile")
        assert profile["favourite_dishes"] == [
            {"dish_id": "d1", "name": "Paneer Tikka", "restaurant_name": "Spice Route", "times_ordered": 2}
        ]
        assert profile["allergens"] == ["kiwi", "peanut"] and profile["allergens_twiggy_cannot_check"] == ["kiwi"]
        assert "email" not in profile

    run_mcp_conversation(live_server_url, get_eval_token(live_server_url, allergens=["peanuts", "kiwi"]), conversation)
