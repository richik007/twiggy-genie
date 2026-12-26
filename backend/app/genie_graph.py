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

import re
from typing import TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langgraph.graph import MessagesState
from langgraph.managed import RemainingSteps

from app.genie_context import find_where_this_turn_starts, read_json_from_tool_result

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
