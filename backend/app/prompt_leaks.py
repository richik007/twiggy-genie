"""Keeps Genie's instructions out of its replies.

In our first full eval run the model once began a reply with its own instructions: "Eval user, city chennai, diet nonveg,
allergens ['egg'] ... Write this reply in English". All 40 tasks passed, and only reading the conversations showed it.
"""

import re

WORDS_IN_A_ROW_THAT_MEAN_COPYING = 7
# Held back while a reply is streamed. More than one run, so nothing of a copied line is out before it is recognized.
NEWEST_WORDS_HELD_BACK = WORDS_IN_A_ROW_THAT_MEAN_COPYING + 3


def list_every_run_of_words(system_prompt: str) -> frozenset[tuple[str, ...]]:
    words = re.findall(r"\w+", system_prompt.lower())
    length = WORDS_IN_A_ROW_THAT_MEAN_COPYING
    return frozenset(tuple(words[start : start + length]) for start in range(len(words) - length + 1))


def cut_off_copied_instructions(reply: str, runs_in_the_prompt: frozenset[tuple[str, ...]]) -> str:
    """The reply up to the first line that repeats the prompt. What comes after it can't be trusted either."""
    words = list(re.finditer(r"\w+", reply.lower()))
    for start in range(len(words) - WORDS_IN_A_ROW_THAT_MEAN_COPYING + 1):
        run = tuple(word.group() for word in words[start : start + WORDS_IN_A_ROW_THAT_MEAN_COPYING])
        if run in runs_in_the_prompt:
            return reply[: reply.rfind("\n", 0, words[start].start()) + 1].rstrip()
    return reply


class StreamedReplyWithoutInstructions:
    """Passes on a reply piece by piece, always a few words behind, and stops for good when the model starts copying."""

    def __init__(self, runs_in_the_prompt: frozenset[tuple[str, ...]]):
        self.runs_in_the_prompt = runs_in_the_prompt
        self.text = ""
        self.characters_sent = 0

    def add(self, piece: str) -> str:
        self.text += piece
        words = list(re.finditer(r"\w+", self.text))
        if len(words) <= NEWEST_WORDS_HELD_BACK:
            return ""
        return self._send_up_to(words[-NEWEST_WORDS_HELD_BACK].start())

    def finish(self) -> str:
        return self._send_up_to(len(self.text))

    def _send_up_to(self, end: int) -> str:
        safe_text = cut_off_copied_instructions(self.text, self.runs_in_the_prompt)[:end]
        new_text = safe_text[self.characters_sent :]
        self.characters_sent += len(new_text)
        return new_text
