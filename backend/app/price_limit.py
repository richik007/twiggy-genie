"""Reads "under 300" from the user's own words and remembers it until the order is placed.

The prompt asks the model to respect a limit too, but a model that finds nothing cheap enough tends to forget it after a few
searches. So code adds the limit to every search and refuses a bill above it, until the user agrees to the higher price.
"""

import re

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from app.genie_context import read_json_from_tool_result
from app.genie_graph import check_if_text_is_a_plain_yes

LOWEST_NUMBER_THAT_CAN_BE_A_LIMIT = 50  # "within 30" is about minutes, and nothing here costs so little
CODE_OF_A_BILL_ABOVE_THE_LIMIT = "over_price_limit"

AMOUNT = r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*)(?![\d,]*\d|\.\d)"
# "under 30 minutes" is no price, and "under 200 each" is not about the whole bill.
UNIT_THAT_IS_NOT_MONEY = r"(?!\s*(?:min|hour|hr|km|star|k?cal|gram|g\b|%|each|per\b|people|baje|मिनट))"
WORDS_BEFORE_A_LIMIT = (
    r"(?:under|below|within|less than|cheaper than|(?:no|not) more than|at most|up ?to|max(?:imum)?|"
    r"(?:not|nothing|don'?t go|never) (?:above|over)|budget(?: is| of| to|:)?)(?: of)?"
)
WORDS_AFTER_A_LIMIT = (
    r"(?:₹|rs\.?|rupees?|rupaye|rupay|रुपये|रुपए)?\s*"
    r"(?:se kam|ke andar|ke neeche|tak|or less|max|budget|is (?:fine|ok|okay)|chalega|से कम|के अंदर|तक)(?!\w)"
)
LIMIT_IN_A_MESSAGE = (
    re.compile(rf"(?<!\w){WORDS_BEFORE_A_LIMIT}\s*{AMOUNT}{UNIT_THAT_IS_NOT_MONEY}", re.IGNORECASE),
    re.compile(rf"{AMOUNT}\s*{WORDS_AFTER_A_LIMIT}", re.IGNORECASE),
)
NO_LIMIT_ANY_MORE = re.compile(
    r"no (?:price |budget )?limit|any price|(?:price|money|budget) (?:doesn'?t|does not) matter|"
    r"forget (?:the|my) (?:budget|limit|price)|koi limit nah?in?",
    re.IGNORECASE,
)
PRICE_IN_A_REPLY = re.compile(r"₹\s?(\d[\d,]*)")
WORDS_THAT_ACCEPT_A_PRICE = re.compile(r"\b(?:that'?s|fine|alright|works|no problem|price)\b", re.IGNORECASE)


def turn_into_number(digits: str) -> int:
    return int(digits.replace(",", ""))


def find_price_limit_in_one_message(user_text: str) -> int | None:
    amounts = [turn_into_number(found[1]) for pattern in LIMIT_IN_A_MESSAGE for found in pattern.finditer(user_text)]
    return min((amount for amount in amounts if amount >= LOWEST_NUMBER_THAT_CAN_BE_A_LIMIT), default=None)


def check_if_user_accepts_a_price(user_text: str) -> bool:
    """ "Yes", "ok that's fine". Not "you choose", and not "ok, but something cheaper"."""
    return check_if_text_is_a_plain_yes(WORDS_THAT_ACCEPT_A_PRICE.sub(" yes ", user_text), bill_total=0)


def find_price_limit_for_this_order(messages: list[BaseMessage]) -> int | None:
    limit = None
    prices_genie_named: list[int] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            new_limit = find_price_limit_in_one_message(message.text)
            if new_limit is not None:
                limit = new_limit
            elif NO_LIMIT_ANY_MORE.search(message.text):
                limit = None
            elif limit is not None and check_if_user_accepts_a_price(message.text):
                limit = max(limit, *prices_genie_named, 0)  # "The cheapest is ₹184, is that ok?" - "Yes"
            prices_genie_named = []
        elif isinstance(message, AIMessage):
            prices_genie_named += [turn_into_number(price) for price in PRICE_IN_A_REPLY.findall(message.text)]
        elif isinstance(message, ToolMessage):
            facts = read_json_from_tool_result(message)
            if facts.get("code") == CODE_OF_A_BILL_ABOVE_THE_LIMIT:
                prices_genie_named.append(facts["details"]["total"])
            if message.name == "place_order" and message.status != "error":
                limit = None  # the next order starts fresh
    return limit
