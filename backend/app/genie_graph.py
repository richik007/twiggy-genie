"""The steps Genie goes through for one user message, as a LangGraph graph.

    message -> [read_the_users_answer] --plain yes to an open bill--> [place_the_order] -> [tell_the_user] -> reply
                       |                                                    | the bill was out of date
                       +---anything else---> [let_the_model_decide] <-------+
                                                |          ^
                                          tool calls    results
                                                v          |
                                            [run_the_tools] ---a bill was made, or nothing works---> [tell_the_user] -> reply

The model chooses dishes and words. It can't place an order: it doesn't even have that tool. Only place_the_order does,
and only read_the_users_answer leads there, after the user's own plain "yes" to the bill that is open right now.

Every request to the model costs money and quota. Bills and placed orders are plain facts, so our own code writes those replies:
an order takes two requests (search, then cart and bill together) and the "yes" takes none.
"""

import asyncio
import json
import logging
import re
import secrets
from itertools import groupby
from typing import Literal, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage, trim_messages
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.managed import RemainingSteps
from langgraph.types import Command

from app.genie_context import find_where_this_turn_starts, read_json_from_tool_result, shorten_tool_results_for_the_model
from app.guardrails import find_allergies_in_chat_message
from app.prompt_leaks import cut_off_copied_instructions, list_every_run_of_words

MAX_STEPS_PER_USER_MESSAGE = 24  # model and tool steps together, so a confused model can't loop forever
STEPS_NEEDED_TO_FINISH_WITH_A_REPLY = 3  # with fewer left, LangGraph stops with an error instead of a reply
MAX_PAST_MESSAGES_SENT_TO_THE_MODEL = 40
MAX_FAILED_TOOL_STEPS_IN_A_ROW = 3
TOOL_THAT_ONLY_OUR_CODE_MAY_CALL = "place_order"
TOOLS_THAT_CLOSE_AN_OPEN_BILL = {"add_to_cart", "update_cart_item"}


class OpenBill(TypedDict):
    """The bill the user is looking at, waiting for a yes."""

    confirmation_id: str
    total: int
    times_the_user_said_yes: int


class GenieState(MessagesState):  # MessagesState brings "messages": new ones are added to the list, not put in its place
    open_bill: OpenBill | None
    remaining_steps: RemainingSteps  # filled in by LangGraph


# ---------- understanding a yes ----------

WORDS_THAT_SAY_YES = set(
    "yes y yep yeah yup sure ok okay confirm confirmed proceed ahead place order haan han haa ha ji jee do kardo krdo "
    "thik theek chalega हाँ हां हा जी ठीक करो कर".split()
)
WORDS_THAT_CHANGE_NOTHING = set(
    "go it the this my now please pls thanks thank you genie bhai yaar for of total rs rupees again i am with that is a and "
    "hai kar de dijiye dena bilkul है दो दीजिए".split()
)


def check_if_text_is_a_plain_yes(user_text: str, bill_total: int) -> bool:
    """True only if EVERY word means yes or changes nothing. "Yes, and add a coke" is not a plain yes: it asks for a change.
    Neither is "yes?" or "yes, place 2". The only number allowed is the bill's own total."""
    text_without_commas_in_numbers = re.sub(r"(?<=\d),(?=\d)", "", user_text.lower())
    words = [word for word in re.split(r"[\s,.!;:₹\-]+", text_without_commas_in_numbers) if word]
    every_word_is_harmless = all(
        word in WORDS_THAT_SAY_YES or word in WORDS_THAT_CHANGE_NOTHING or word == str(bill_total) for word in words
    )
    return every_word_is_harmless and any(word in WORDS_THAT_SAY_YES for word in words)


# ---------- replies our own code writes ----------

WORDS_THAT_SHOW_A_MESSAGE_IS_HINGLISH = set(
    "mujhe mera meri mere chahiye kuch kuchh kya hai hain hoon karo kardo krdo haan nahi nahin mat mein aur ek khana bhook "
    "bhukh lagi accha acha achha dikhao daalo dalo batao kitna kitne jaldi kam teekha tikha sasta karna dena dijiye wapas".split()
)
OUR_OWN_REPLIES = {
    "english": {
        "bill": "Your bill from {restaurant}: {dishes}. Total ₹{total}, delivered in about {minutes} minutes to {address}. "
        "Shall I place the order?",
        "bill_needs_two_yeses": " I will ask you once more before ordering, because: {reasons}.",
        "second_yes": "Nothing is ordered yet. {reasons}. Please say yes once more if you are sure.",
        "placed": "Order {order_id} from {restaurant} is placed: ₹{total}, in about {minutes} minutes.",
        "say_it_again": "Sorry, something went wrong with my answer. Please say that once more.",
        "spoken_yes": "Nothing is ordered yet. A microphone can mishear, so please tap the button on the bill or type yes.",
    },
    "hinglish": {
        "bill": "{restaurant} ka bill: {dishes}. Total ₹{total}, lagbhag {minutes} minute mein {address} par. "
        "Order place kar doon?",
        "bill_needs_two_yeses": " Order se pehle ek baar aur poochhunga, kyunki: {reasons}.",
        "second_yes": "Abhi order nahi hua hai. {reasons}. Pakka karna hai to ek baar aur haan boliye.",
        "placed": "Order {order_id} place ho gaya, {restaurant} se: ₹{total}, lagbhag {minutes} minute mein.",
        "say_it_again": "Sorry, mera jawab theek nahi bana. Ek baar phir se boliye.",
        "spoken_yes": "Abhi order nahi hua hai. Mic galat sun sakta hai, isliye bill ka button dabaiye ya yes type kijiye.",
    },
    "hindi": {
        "bill": "{restaurant} का बिल: {dishes}। कुल ₹{total}, लगभग {minutes} मिनट में {address} पर। क्या ऑर्डर कर दूँ?",
        "bill_needs_two_yeses": " ऑर्डर से पहले एक बार और पूछूँगा, क्योंकि: {reasons}।",
        "second_yes": "अभी ऑर्डर नहीं हुआ है। {reasons}। पक्का करना है तो एक बार और हाँ कहिए।",
        "placed": "ऑर्डर {order_id} हो गया, {restaurant} से: ₹{total}, लगभग {minutes} मिनट में।",
        "say_it_again": "माफ़ कीजिए, मेरा जवाब ठीक नहीं बना। एक बार फिर से कहिए।",
        "spoken_yes": "अभी ऑर्डर नहीं हुआ है। माइक गलत सुन सकता है, इसलिए बिल का बटन दबाइए या हाँ टाइप कीजिए।",
    },
}


LAST_LATIN_LETTER = 0x024F
REASONS_THE_BILL_ALREADY_SHOWS = ("₹", "arrives in about", "above the budget")


def write_our_own_reply(kind_of_reply: str, messages: list[BaseMessage], **facts) -> str:
    texts = OUR_OWN_REPLIES.get(find_language_of_the_user(messages), OUR_OWN_REPLIES["english"])
    return texts[kind_of_reply].format(**facts)


def find_language_of_the_user(messages: list[BaseMessage]) -> str:
    """Looks at the newest message first. An English "yes", or the approve button, says nothing about the language."""
    for message in reversed(messages):
        if not isinstance(message, HumanMessage):
            continue
        if re.search(r"[\u0900-\u097F]", message.text):
            return "hindi"
        if WORDS_THAT_SHOW_A_MESSAGE_IS_HINGLISH.intersection(re.findall(r"[a-z]+", message.text.lower())):
            return "hinglish"
        if any(letter.isalpha() and ord(letter) > LAST_LATIN_LETTER for letter in message.text):
            return "other"  # Tamil, Bengali...: the model can read it, our own sentences can't
        if not check_if_text_is_a_plain_yes(message.text, bill_total=0):
            return "english"
    return "english"


def write_reply_if_the_facts_say_it_all(messages: list[BaseMessage]) -> str | None:
    """A bill, a request for the second yes, or a placed order. None means the model has to find the words."""
    tool_result = find_last_tool_result(messages)
    facts = read_json_from_tool_result(tool_result) if tool_result else {}
    if facts.get("code") == "second_confirmation_required":
        reasons = "; ".join(facts["details"]["reasons"]) or f"Total: ₹{facts['details']['total']}"
        return write_our_own_reply("second_yes", messages, reasons=reasons[0].upper() + reasons[1:])
    if tool_result is None or tool_result.status == "error":
        return None
    if tool_result.name == "place_order":
        return write_our_own_reply(
            "placed",
            messages,
            order_id=facts["order_id"],
            restaurant=facts["restaurant_name"],
            total=facts["total"],
            minutes=facts["eta_min"],
        )
    if tool_result.name == "preview_order":
        cart = facts["cart"]
        reply = write_our_own_reply(
            "bill",
            messages,
            restaurant=cart["restaurant_name"],
            dishes=", ".join(f"{line['quantity']} x {line['name']}" for line in cart["items"]),
            total=cart["total"],
            minutes=cart["eta_min"],
            address=facts["delivery_address"],
        )
        if facts["needs_second_confirmation"]:
            reasons = "; ".join(facts["second_confirmation_reasons"])
            reply += write_our_own_reply("bill_needs_two_yeses", messages, reasons=reasons)
        return "\n".join([*find_reasons_for_the_dishes_in_the_cart(messages, cart), reply])
    return None


def find_reasons_for_the_dishes_in_the_cart(messages: list[BaseMessage], cart: dict) -> list[str]:
    """ "Paneer Tikka (Large): spice level 4 of 5, rated 4.6". From this turn's search, unless the model already said why."""
    this_turn = messages[find_where_this_turn_starts(messages) :]
    if any(isinstance(message, AIMessage) and message.text for message in this_turn):
        return []
    dish_ids_in_the_cart = {line["dish_id"] for line in cart["items"]}
    lines = {}
    for message in this_turn:
        if isinstance(message, ToolMessage) and message.name == "search_restaurants" and message.status != "error":
            for pick in read_json_from_tool_result(message).get("best_picks", []):
                reasons = [reason for reason in pick["why"] if not reason.startswith(REASONS_THE_BILL_ALREADY_SHOWS)]
                if pick["dish_id"] in dish_ids_in_the_cart and reasons:
                    lines[pick["dish_id"]] = f"{pick['name']}: {', '.join(reasons)}."
    return list(lines.values())


# ---------- what the model is told for its last words ----------


def find_last_tool_result(messages: list[BaseMessage]) -> ToolMessage | None:
    return next((message for message in reversed(messages) if isinstance(message, ToolMessage)), None)


def write_instruction_and_emergency_reply(messages: list[BaseMessage]) -> tuple[str, str]:
    """When something went wrong: what the model should say now, and a plain sentence of our own if it can't be reached."""
    tool_result = find_last_tool_result(messages)
    if tool_result and tool_result.status == "error":
        return (
            "Your last tool calls failed, so stop trying. Say in one or two simple lines what went wrong and suggest one thing "
            "the user can do now. Nothing was ordered in this message.",
            read_message_for_the_user_from_error(tool_result),
        )
    return (
        "You have used up your steps for this message. Say in one or two lines what you found and what is still open. "
        "Nothing was ordered in this message, so don't say it was.",
        "That took too many steps. Please try a simpler request.",
    )


def read_message_for_the_user_from_error(tool_result: ToolMessage) -> str:
    error = read_json_from_tool_result(tool_result)
    return f"That didn't work: {error['message']}" if "message" in error else "That didn't work. Please try something else."


# ---------- the graph ----------


def build_genie_graph(
    chat_model: BaseChatModel,
    mcp_tools: list[BaseTool],
    system_prompt: str,
    allergies_from_chat: set[str],
    price_limit: int | None = None,
    message_was_spoken: bool = False,
):
    tools_by_name = {tool.name: tool for tool in mcp_tools}
    tools_for_the_model = [tool for tool in mcp_tools if tool.name != TOOL_THAT_ONLY_OUR_CODE_MAY_CALL]
    model_that_may_use_tools = chat_model.bind_tools(tools_for_the_model)
    runs_of_words_in_the_prompt = list_every_run_of_words(system_prompt)
    model_that_may_only_talk = chat_model.bind_tools(tools_for_the_model, tool_choice="none")

    def choose_messages_for_the_model(state: GenieState, extra_instruction: str = "") -> list[BaseMessage]:
        recent_messages = trim_messages(
            state["messages"],
            strategy="last",
            token_counter=len,
            max_tokens=MAX_PAST_MESSAGES_SENT_TO_THE_MODEL,
            start_on="human",
        )
        shortened_messages = shorten_tool_results_for_the_model(recent_messages)
        return [SystemMessage(f"{system_prompt}\n\n{extra_instruction}".strip()), *shortened_messages]

    async def run_with_what_the_user_said(tool_call: dict) -> ToolMessage:
        """Every tool call of this chat goes through here, with what the user said about allergies and price."""
        tool = tools_by_name.get(tool_call["name"])
        if price_limit is not None and tool and "max_total" in tool.args:
            asked_for = tool_call["args"].get("max_total")
            stricter = min(asked_for, price_limit) if isinstance(asked_for, int) else price_limit
            tool_call = {**tool_call, "args": {**tool_call["args"], "max_total": stricter}}
        result = await run_one_tool_call(tool_call, tools_by_name, allergies_from_chat)
        return refuse_a_bill_above_the_limit(result, price_limit)

    async def read_the_users_answer(
        state: GenieState,
    ) -> Command[Literal["place_the_order", "let_the_model_decide", "__end__"]]:
        bill = state["open_bill"]
        newly_mentioned_allergies, _not_allergic_to = find_allergies_in_chat_message(state["messages"][-1].text)
        if bill and newly_mentioned_allergies:
            # That bill was made without knowing. Only a new one, checked against the allergy, may be answered with a yes.
            return Command(goto="let_the_model_decide", update={"open_bill": None})
        if bill and price_limit is not None and price_limit < bill["total"]:
            return Command(goto="let_the_model_decide", update={"open_bill": None})  # "too much, stay under 200"
        if bill and message_was_spoken and check_if_text_is_a_plain_yes(state["messages"][-1].text, bill["total"]):
            return Command(goto=END, update={"messages": [AIMessage(write_our_own_reply("spoken_yes", state["messages"]))]})
        if bill and check_if_text_is_a_plain_yes(state["messages"][-1].text, bill["total"]):
            counted_bill = {**bill, "times_the_user_said_yes": bill["times_the_user_said_yes"] + 1}
            return Command(goto="place_the_order", update={"open_bill": counted_bill})
        return Command(goto="let_the_model_decide")

    async def place_the_order(state: GenieState) -> Command[Literal["tell_the_user", "let_the_model_decide"]]:
        bill = state["open_bill"]
        arguments = {
            "confirmation_id": bill["confirmation_id"],
            "expected_total": bill["total"],
            "user_confirmed_high_amount": bill["times_the_user_said_yes"] >= 2,
        }
        # Written down as a normal tool call, so the model and the chat history see exactly what happened.
        order_call = {"name": TOOL_THAT_ONLY_OUR_CODE_MAY_CALL, "args": arguments, "id": f"call_{secrets.token_hex(8)}"}
        result = await run_with_what_the_user_said(order_call)
        new_messages = [AIMessage("", tool_calls=[order_call]), result]
        if read_json_from_tool_result(result).get("code") == "second_confirmation_required":
            return Command(goto="tell_the_user", update={"messages": new_messages})  # the bill stays open for the second yes
        next_step = "let_the_model_decide" if result.status == "error" else "tell_the_user"  # e.g. expired: make a new bill
        return Command(goto=next_step, update={"messages": new_messages, "open_bill": None})

    async def let_the_model_decide(state: GenieState) -> dict:
        reply = await model_that_may_use_tools.ainvoke(choose_messages_for_the_model(state))
        safe_text = cut_off_copied_instructions(reply.text, runs_of_words_in_the_prompt)
        if safe_text == reply.text:
            return {"messages": [reply]}
        logging.error("The model copied its instructions into a reply. That part was cut off.")
        if not safe_text and not reply.tool_calls:
            apology = write_our_own_reply("say_it_again", state["messages"])
            return {"messages": [AIMessage(apology, usage_metadata=reply.usage_metadata)]}
        return {"messages": [reply.model_copy(update={"content": safe_text})]}

    async def run_the_tools(state: GenieState) -> dict:
        turn_so_far = state["messages"][find_where_this_turn_starts(state["messages"]) : -1]
        tool_calls, results = [], []
        for call in state["messages"][-1].tool_calls:
            if objection := find_reason_not_to_run(call, turn_so_far, tools_by_name):
                results.append(answer_with_error(call, objection))
            else:
                tool_calls.append(call)
        # Reading several menus at once is safe and faster. Everything else runs one by one, in the model's order.
        a_cart_change_failed = False
        for only_reads, neighbours in groupby(tool_calls, key=lambda call: check_if_tool_only_reads(call, tools_by_name)):
            if only_reads:
                results += await asyncio.gather(*(run_with_what_the_user_said(call) for call in neighbours))
                continue
            for call in neighbours:
                if call["name"] == "preview_order" and a_cart_change_failed:
                    # Without this, the user would be asked to approve a bill that lacks the dish they just asked for.
                    results.append(answer_with_error(call, "No bill was made, because the cart change before it failed."))
                    continue
                results.append(await run_with_what_the_user_said(call))
                if call["name"] in TOOLS_THAT_CLOSE_AN_OPEN_BILL and results[-1].status == "error":
                    a_cart_change_failed = True
        return {"messages": results, "open_bill": find_which_bill_is_open_now(results, state["open_bill"])}

    async def tell_the_user(state: GenieState) -> dict:
        if our_own_reply := write_reply_if_the_facts_say_it_all(state["messages"]):
            return {"messages": [AIMessage(our_own_reply)]}
        instruction, emergency_reply = write_instruction_and_emergency_reply(state["messages"])
        try:
            reply = await model_that_may_only_talk.ainvoke(choose_messages_for_the_model(state, instruction))
        except Exception:
            logging.exception("The model could not write the reply, so the user gets our own sentence")
            return {"messages": [AIMessage(emergency_reply)]}
        safe_text = cut_off_copied_instructions(reply.text, runs_of_words_in_the_prompt)
        if not safe_text:
            return {"messages": [AIMessage(emergency_reply, usage_metadata=reply.usage_metadata)]}
        # Only the text is kept: a tool call here would never be answered. The same id tells LangGraph that these words were
        # already streamed, so the user doesn't see them twice.
        return {"messages": [AIMessage(safe_text, id=reply.id, usage_metadata=reply.usage_metadata)]}

    def decide_what_happens_after_the_model(state: GenieState) -> Literal["run_the_tools", "__end__"]:
        return "run_the_tools" if state["messages"][-1].tool_calls else END

    def decide_what_happens_after_the_tools(state: GenieState) -> Literal["tell_the_user", "let_the_model_decide"]:
        last_result = state["messages"][-1]
        a_bill_was_just_made = last_result.name == "preview_order" and last_result.status != "error"
        almost_out_of_steps = state["remaining_steps"] <= STEPS_NEEDED_TO_FINISH_WITH_A_REPLY
        nothing_works = count_failed_tool_steps_in_a_row(state["messages"]) >= MAX_FAILED_TOOL_STEPS_IN_A_ROW
        time_to_stop = a_bill_was_just_made or almost_out_of_steps or nothing_works
        return "tell_the_user" if time_to_stop else "let_the_model_decide"

    graph = StateGraph(GenieState)
    for step in (read_the_users_answer, place_the_order, let_the_model_decide, run_the_tools, tell_the_user):
        graph.add_node(step)
    graph.add_edge(START, "read_the_users_answer")
    graph.add_conditional_edges("let_the_model_decide", decide_what_happens_after_the_model)
    graph.add_conditional_edges("run_the_tools", decide_what_happens_after_the_tools)
    graph.add_edge("tell_the_user", END)
    return graph.compile()


# ---------- running tools ----------


def check_if_tool_only_reads(tool_call: dict, tools_by_name: dict[str, BaseTool]) -> bool:
    tool = tools_by_name.get(tool_call["name"])
    return bool(tool and (tool.metadata or {}).get("readOnlyHint"))  # the hint our own MCP server gives each tool


def find_reason_not_to_run(tool_call: dict, turn_so_far: list[BaseMessage], tools_by_name: dict[str, BaseTool]) -> str | None:
    """Stops a call that can't help: ordering without the user, and the same call again when nothing has changed since."""
    if tool_call["name"] == TOOL_THAT_ONLY_OUR_CODE_MAY_CALL:
        return "Only the user's own yes places an order. Show them the bill with preview_order."
    this_call = write_call_as_text(tool_call)
    calls_by_id = {call["id"]: call for message in turn_so_far if isinstance(message, AIMessage) for call in message.tool_calls}
    status_of_earlier_calls: dict[str, str] = {}
    for message in turn_so_far:
        if not isinstance(message, ToolMessage):
            continue
        earlier_call = calls_by_id[message.tool_call_id]
        if message.status != "error" and not check_if_tool_only_reads(earlier_call, tools_by_name):
            status_of_earlier_calls.clear()  # the cart or an order changed, so the same question may have a new answer
        else:
            status_of_earlier_calls[write_call_as_text(earlier_call)] = message.status
    if this_call not in status_of_earlier_calls:
        return None
    if status_of_earlier_calls[this_call] == "error":
        return "This exact call already failed. Change something, try another way, or explain the problem to the user."
    return "You already have this result, a few lines above. Nothing has changed since."


def write_call_as_text(tool_call: dict) -> str:
    return f"{tool_call['name']} {json.dumps(tool_call['args'], sort_keys=True)}"


def count_failed_tool_steps_in_a_row(messages: list[BaseMessage]) -> int:
    failed_steps = 0
    for reads_tool_results, step in groupby(reversed(messages), key=lambda message: isinstance(message, ToolMessage)):
        if reads_tool_results:
            if any(result.status != "error" for result in step):
                break
            failed_steps += 1
        elif not all(isinstance(message, AIMessage) for message in step):
            break  # the user's message: this turn starts here
    return failed_steps


def find_which_bill_is_open_now(results: list[ToolMessage], open_bill: OpenBill | None) -> OpenBill | None:
    for result in results:
        if result.status == "error":
            continue
        if result.name in TOOLS_THAT_CLOSE_AN_OPEN_BILL:
            open_bill = None
        if result.name == "preview_order":
            preview = read_json_from_tool_result(result)
            open_bill = OpenBill(
                confirmation_id=preview["confirmation_id"], total=preview["cart"]["total"], times_the_user_said_yes=0
            )
    return open_bill


def answer_with_error(tool_call: dict, explanation: str) -> ToolMessage:
    return ToolMessage(explanation, tool_call_id=tool_call["id"], name=tool_call["name"], status="error")


async def run_one_tool_call(tool_call: dict, tools_by_name: dict[str, BaseTool], allergies_from_chat: set[str]) -> ToolMessage:
    if tool_call["name"] not in tools_by_name:
        return answer_with_error(tool_call, "There is no tool with that name.")
    tool = tools_by_name[tool_call["name"]]
    if allergies_from_chat and "avoid_allergens" in tool.args:
        tool_call = {**tool_call, "args": add_allergies_from_chat(tool_call["args"], allergies_from_chat)}
    result = await call_tool_and_catch_every_problem(tool, tool_call)
    if check_if_it_failed_for_a_technical_reason(result) and check_if_tool_only_reads(tool_call, tools_by_name):
        result = await call_tool_and_catch_every_problem(tool, tool_call)  # reading twice is harmless, ordering twice is not
    return result


def refuse_a_bill_above_the_limit(result: ToolMessage, price_limit: int | None) -> ToolMessage:
    """The user never sees this bill and can't say yes to it. The model has to find something cheaper, or ask about the price."""
    if price_limit is None or result.name != "preview_order" or result.status == "error":
        return result
    total = read_json_from_tool_result(result)["cart"]["total"]
    if total <= price_limit:
        return result
    refusal = {
        "code": "over_price_limit",
        "message": f"The whole bill is ₹{total}, but the user's limit is ₹{price_limit}. No bill was shown. Swap the dish for a "
        f"cheaper one, or tell the user the total of ₹{total} and ask if that is okay.",
        "details": {"total": total, "limit": price_limit},
    }
    return result.model_copy(update={"content": json.dumps(refusal, ensure_ascii=False), "status": "error"})


def add_allergies_from_chat(arguments: dict, allergies_from_chat: set[str]) -> dict:
    """The model is asked to pass on every allergy. If it forgets one, the user must not pay for that."""
    already_passed = arguments.get("avoid_allergens") or []
    already_passed = already_passed if isinstance(already_passed, list) else [already_passed]
    return {**arguments, "avoid_allergens": [*already_passed, *sorted(allergies_from_chat.difference(already_passed))]}


async def call_tool_and_catch_every_problem(tool: BaseTool, tool_call: dict) -> ToolMessage:
    try:
        return await tool.ainvoke({**tool_call, "type": "tool_call"})
    except Exception as tool_problem:  # the model must hear about it, and an unanswered tool call would break the chat
        return answer_with_error(tool_call, str(tool_problem) or type(tool_problem).__name__)


def check_if_it_failed_for_a_technical_reason(result: ToolMessage) -> bool:
    """Our rules answer with a code, like "blocked_by_guardrail". Trying those again would only give the same answer."""
    return result.status == "error" and read_json_from_tool_result(result).get("code", "internal_error") == "internal_error"
