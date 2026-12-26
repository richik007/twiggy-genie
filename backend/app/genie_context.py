"""What the model gets to read. The chat is saved complete, but sending all of it every time costs money and hides what matters:
one search is 6,000 characters, and a chat with five searches sends all five again with every single step."""

import json

from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage

DISHES_PER_RESTAURANT_THE_MODEL_SEES = 3
MAX_DISHES_KEPT_FROM_AN_OLD_RESULT = 30
MAX_CHARACTERS_KEPT_FROM_AN_OLD_ERROR = 300
# The web app uses these. The model never needs them to choose a dish or write a sentence.
FIELDS_THE_MODEL_DOES_NOT_NEED = {
    *("city", "area", "distance_km", "min_price", "match_count", "diet_applied", "is_jain", "prep_time_min", "unit_price"),
    *("confirmation_id", "expires_at", "what_to_do_next", "timeline", "placed_at", "description_hidden_for_safety"),
}
FIELDS_THAT_ONLY_MATTER_IF_FALSE = {"is_open", "available", "is_available", "safe_for_you"}
FACTS_WORTH_KEEPING_FROM_AN_OLD_ORDER = ("order_id", "restaurant_name", "total", "status")


def find_where_this_turn_starts(messages: list[BaseMessage]) -> int:
    return next((index for index in range(len(messages) - 1, -1, -1) if isinstance(messages[index], HumanMessage)), 0)


def shorten_tool_results_for_the_model(messages: list[BaseMessage]) -> list[BaseMessage]:
    turn_start = find_where_this_turn_starts(messages)
    return [
        message.model_copy(update={"content": shorten_one_tool_result(message, is_old=index < turn_start)})
        if isinstance(message, ToolMessage)
        else message
        for index, message in enumerate(messages)
    ]


def shorten_one_tool_result(tool_result: ToolMessage, is_old: bool) -> str:
    result = read_json_from_tool_result(tool_result)
    if not result or tool_result.status == "error":
        return tool_result.text[:MAX_CHARACTERS_KEPT_FROM_AN_OLD_ERROR] if is_old else tool_result.text
    short_result = summarize_an_old_result(result) if is_old else drop_what_the_model_does_not_need(result)
    return json.dumps(short_result, ensure_ascii=False, separators=(",", ":"))


def read_json_from_tool_result(tool_result: ToolMessage) -> dict:
    try:
        result = json.loads(tool_result.text)
    except json.JSONDecodeError:
        return {}
    return result if isinstance(result, dict) else {}


def drop_what_the_model_does_not_need(value):
    if isinstance(value, list):
        return [drop_what_the_model_does_not_need(item) for item in value]
    if not isinstance(value, dict):
        return value
    kept = {}
    for name, item in value.items():
        if name in FIELDS_THE_MODEL_DOES_NOT_NEED or item in (None, "", []):
            continue
        if name == "eta_min" and "top_dishes" in value:
            continue  # a restaurant's typical time: the model would tell it to the user as the time of one dish
        if name in FIELDS_THAT_ONLY_MATTER_IF_FALSE and item is True:
            continue
        if name == "top_dishes":
            item = item[:DISHES_PER_RESTAURANT_THE_MODEL_SEES]
        kept[name] = drop_what_the_model_does_not_need(item)
    return kept


def summarize_an_old_result(result: dict) -> dict:
    """Enough to understand "the second one" or "cancel that order". Old carts and bills say nothing useful: they changed."""
    if "order_id" in result:
        return {name: result[name] for name in FACTS_WORTH_KEEPING_FROM_AN_OLD_ORDER}
    if "results" in result:
        dishes = [(dish, restaurant["name"]) for restaurant in result["results"] for dish in restaurant["top_dishes"][:3]]
    elif "restaurant_id" in result and "description" in result:  # a menu
        dishes = [(dish, result["name"]) for dish in result["items"]]
    else:
        return {"note": "This was true earlier. Call the tool again if you need it."}
    return {
        "note": "Shortened. Search again for details.",
        "dishes": [
            f"{dish['dish_id']} {dish['name']} ₹{dish['price']}, {restaurant_name}"
            for dish, restaurant_name in dishes[:MAX_DISHES_KEPT_FROM_AN_OLD_RESULT]
        ],
    }
