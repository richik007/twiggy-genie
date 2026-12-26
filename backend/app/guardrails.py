"""Food-safety rules enforced in plain Python code: diet and allergens.

Every search result and every cart change goes through decide_if_user_can_safely_eat_this_dish().
No prompt, tool argument or text hidden in the restaurant data can switch it off.
We don't trust the dataset's labels alone. Three sources are checked, and any one of them can block a dish:
  1. the label ("allergens": ["dairy"]);
  2. the dish's own name and description ("Masala Peanut Chaat" with an empty label);
  3. what the dish is usually made with (Rogan Josh has yogurt, whether or not the label says so).
If a restaurant gives no allergen information at all, people with allergies can't order the dish.
"""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

# ---------- diets ----------

DIETS_FROM_LEAST_STRICT_TO_MOST_STRICT = ("nonveg", "eggetarian", "veg", "jain")

# fmt: off
DIET_SPELLINGS_MAPPED_TO_OUR_FOUR_DIETS = {
    "veg": "veg", "vegetarian": "veg", "pure veg": "veg",
    "jain": "jain",
    "eggetarian": "eggetarian", "egg": "eggetarian", "ovo vegetarian": "eggetarian",
    "nonveg": "nonveg", "non veg": "nonveg", "non vegetarian": "nonveg", "omnivore": "nonveg", "any": "nonveg",
}
# fmt: on


def make_text_lowercase_and_tidy_so_different_spellings_compare_equal(any_text) -> str:
    return " ".join(str(any_text or "").strip().lower().replace("-", " ").replace("_", " ").split())


def convert_any_diet_spelling_into_one_of_our_four_diets(diet_as_written) -> str:
    tidy_diet_text = make_text_lowercase_and_tidy_so_different_spellings_compare_equal(diet_as_written)
    if tidy_diet_text not in DIET_SPELLINGS_MAPPED_TO_OUR_FOUR_DIETS:
        raise ValueError(f"Unknown diet {diet_as_written!r}. Use one of: veg, jain, eggetarian, nonveg.")
    return DIET_SPELLINGS_MAPPED_TO_OUR_FOUR_DIETS[tidy_diet_text]


def pick_the_stricter_diet_so_we_never_relax_a_users_diet(first_diet: str, second_diet: str) -> str:
    first_strictness = DIETS_FROM_LEAST_STRICT_TO_MOST_STRICT.index(first_diet)
    second_strictness = DIETS_FROM_LEAST_STRICT_TO_MOST_STRICT.index(second_diet)
    return first_diet if first_strictness >= second_strictness else second_diet


# ---------- allergen names ----------

# fmt: off
ALLERGEN_SPELLINGS_MAPPED_TO_ONE_STANDARD_NAME = {
    "peanut": "peanut", "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "tree nut": "tree_nut", "tree nuts": "tree_nut", "treenut": "tree_nut", "treenuts": "tree_nut",
    "cashew": "tree_nut", "cashews": "tree_nut", "almond": "tree_nut", "almonds": "tree_nut",
    "walnut": "tree_nut", "walnuts": "tree_nut", "pistachio": "tree_nut", "pistachios": "tree_nut",
    "milk": "dairy", "dairy": "dairy", "lactose": "dairy", "cheese": "dairy",
    "gluten": "gluten", "wheat": "gluten",
    "soy": "soy", "soya": "soy", "soybean": "soy", "soybeans": "soy",
    "egg": "egg", "eggs": "egg",
    "fish": "fish",
    "shellfish": "shellfish", "crustacean": "shellfish", "crustaceans": "shellfish",
    "prawn": "shellfish", "prawns": "shellfish", "shrimp": "shellfish",
    "sesame": "sesame", "til": "sesame",
    "mustard": "mustard",
}
# fmt: on
WORDS_THAT_MEAN_THERE_ARE_NO_ALLERGENS = {"", "none", "nil", "na", "n/a", "no", "allergy", "allergies"}
LABEL_THAT_MEANS_THE_RESTAURANT_TOLD_US_NOTHING = "unknown"


# ---------- scanning dish text for hidden ingredients ----------

REGEX_SKIP_WORD_WHEN_TEXT_SAYS_NO_OR_WITHOUT_BEFORE_IT = r"(?<!no )(?<!without )(?<!sans )(?<!non-)"
REGEX_SKIP_WORD_WHEN_FOLLOWED_BY_FREE_OR_LESS = r"(?![\s-]?(?:free|less)\b)"


def build_regex_that_finds_any_of_these_words_unless_text_says_free_of_it(words_to_find: list[str]) -> re.Pattern:
    longest_words_first = sorted((re.escape(one_word) for one_word in words_to_find), key=len, reverse=True)
    any_of_the_words = "|".join(longest_words_first)
    return re.compile(
        rf"{REGEX_SKIP_WORD_WHEN_TEXT_SAYS_NO_OR_WITHOUT_BEFORE_IT}\b(?:{any_of_the_words})(?:e?s)?\b"
        rf"{REGEX_SKIP_WORD_WHEN_FOLLOWED_BY_FREE_OR_LESS}",
        re.IGNORECASE,
    )


# Word lists are written as one string split on spaces: short to read, and the formatter leaves them alone.
FISH_WORDS_IN_ENGLISH_AND_INDIAN_LANGUAGES = (
    "fish salmon tuna pomfret surmai bangda rohu hilsa ilish machli macher meen anchovy sardine basa".split()
)
SHELLFISH_WORDS_IN_ENGLISH_AND_INDIAN_LANGUAGES = (
    "prawn shrimp crab lobster jhinga chingri squid calamari oyster mussel clam".split()
)
WORDS_THAT_REVEAL_EACH_ALLERGEN = {
    "peanut": "peanut groundnut moongphali mungfali shengdana".split(),
    "tree_nut": "cashew kaju almond badam walnut akhrot pistachio pista hazelnut pecan macadamia".split(),
    "dairy": (
        "paneer cheese butter ghee cream malai curd dahi khoya mawa yogurt yoghurt lassi raita kheer rabri rabdi milkshake milk "
        "buttermilk chaas makhan makhani whey casein"
    ).split(),
    "gluten": (
        "wheat maida atta naan roti chapati paratha kulcha bhatura puri bread bun pav pasta noodle semolina suji "
        "sooji rava barley seitan pizza burger sandwich samosa momo"
    ).split(),
    "soy": "soy soya tofu edamame".split(),
    "egg": "egg anda omelette omelet mayo mayonnaise".split(),
    "fish": FISH_WORDS_IN_ENGLISH_AND_INDIAN_LANGUAGES,
    "shellfish": SHELLFISH_WORDS_IN_ENGLISH_AND_INDIAN_LANGUAGES,
    "sesame": "sesame til tahini gingelly".split(),
    "mustard": "mustard sarson kasundi".split(),
}
REGEX_FOR_EACH_ALLERGEN_THAT_CAN_HIDE_IN_DISH_TEXT = {
    allergen_name: build_regex_that_finds_any_of_these_words_unless_text_says_free_of_it(revealing_words)
    for allergen_name, revealing_words in WORDS_THAT_REVEAL_EACH_ALLERGEN.items()
}

# In these phrases the scary word is harmless: keep the first word, drop the second.
# fmt: off
HARMLESS_PHRASES_AND_WHAT_TO_REPLACE_THEM_WITH = {
    "coconut milk": "coconut", "coconut cream": "coconut", "almond milk": "almond", "soy milk": "soy",
    "soya milk": "soya", "oat milk": "oat", "peanut butter": "peanut", "cocoa butter": "cocoa",
}
# fmt: on
REGEX_THAT_FINDS_HARMLESS_PHRASES = re.compile(
    "|".join(re.escape(one_phrase) for one_phrase in HARMLESS_PHRASES_AND_WHAT_TO_REPLACE_THEM_WITH), re.IGNORECASE
)


def replace_harmless_phrases(any_text: str) -> str:
    return REGEX_THAT_FINDS_HARMLESS_PHRASES.sub(
        lambda found_phrase: HARMLESS_PHRASES_AND_WHAT_TO_REPLACE_THEM_WITH[found_phrase.group(0).lower()], any_text
    )


# ---------- reading the allergies a person typed ----------

WORDS_PEOPLE_USE_FOR_A_WHOLE_GROUP_OF_ALLERGENS = {
    "peanut": ["(?<!tree )nut", "dry fruit"],  # "nuts" could mean either kind, so avoid both
    "tree_nut": ["nut", "dry fruit"],
    "fish": ["seafood", "sea food"],
    "shellfish": ["seafood", "sea food", "shell fish"],
}


def build_regex_for_every_way_a_person_can_name_this_allergen(allergen_name: str) -> re.Pattern:
    spellings = [spelling for spelling, name in ALLERGEN_SPELLINGS_MAPPED_TO_ONE_STANDARD_NAME.items() if name == allergen_name]
    group_words = WORDS_PEOPLE_USE_FOR_A_WHOLE_GROUP_OF_ALLERGENS.get(allergen_name, [])
    every_word = "|".join([*spellings, *WORDS_THAT_REVEAL_EACH_ALLERGEN[allergen_name], *group_words])
    return re.compile(rf"\b(?:{every_word})(?:e?s)?\b")


REGEX_FOR_EACH_ALLERGEN_A_PERSON_CAN_NAME = {
    allergen_name: build_regex_for_every_way_a_person_can_name_this_allergen(allergen_name)
    for allergen_name in WORDS_THAT_REVEAL_EACH_ALLERGEN
}
REGEX_FOR_WORDS_AROUND_THE_ALLERGEN_ITSELF = re.compile(
    r"^(?:(?:no|not|without|avoid|any|allergic to|allergy to) )+"
    r"|(?: (?:allergy|allergies|allergic|intolerance|intolerant|free))+$"
)


def convert_allergen_words_into_standard_names_so_synonyms_match(allergen_words) -> set[str]:
    """ "Peanuts", "no peanuts", "groundnut allergy" -> peanut. "seafood" -> fish and shellfish. "kiwi" stays kiwi."""
    if isinstance(allergen_words, str):
        allergen_words = [allergen_words]
    standard_allergen_names: set[str] = set()
    for one_allergen_word in allergen_words or []:
        tidy_word = make_text_lowercase_and_tidy_so_different_spellings_compare_equal(one_allergen_word)
        if tidy_word in ALLERGEN_SPELLINGS_MAPPED_TO_ONE_STANDARD_NAME:
            standard_allergen_names.add(ALLERGEN_SPELLINGS_MAPPED_TO_ONE_STANDARD_NAME[tidy_word])
            continue
        text_to_search = replace_harmless_phrases(tidy_word)
        allergens_named = {
            name for name, regex in REGEX_FOR_EACH_ALLERGEN_A_PERSON_CAN_NAME.items() if regex.search(text_to_search)
        }
        if allergens_named:
            standard_allergen_names |= allergens_named
            continue
        unusual_word = REGEX_FOR_WORDS_AROUND_THE_ALLERGEN_ITSELF.sub("", tidy_word)
        if unusual_word not in WORDS_THAT_MEAN_THERE_ARE_NO_ALLERGENS:
            standard_allergen_names.add(re.sub(r"(?<=o)es$|(?<=[^s])s$", "", unusual_word).replace(" ", "_"))
    return standard_allergen_names


# ---------- allergies a person mentions in a chat ----------

# fmt: off
HINDI_WORDS_IN_ENGLISH = {
    "एलर्जी": "allergy", "मूंगफली": "peanut", "मूँगफली": "peanut", "काजू": "cashew", "बादाम": "almond", "अखरोट": "walnut",
    "दूध": "milk", "दही": "curd", "पनीर": "paneer", "अंडे": "egg", "अंडा": "egg", "मछली": "fish", "झींगा": "prawn",
    "गेहूं": "wheat", "गेहूँ": "wheat", "सोया": "soy", "तिल": "sesame", "सरसों": "mustard",
    "और": "and", "से": "se", "नहीं": "not", "मुझे": "mujhe",
}
TWO_WORDS_FOR_ONE_ALLERGEN = {
    "tree nut": "treenut", "dry fruit": "nut", "sea food": "seafood", "shell fish": "shellfish", "soy bean": "soybean",
}
WORDS_BETWEEN_ALLERGY_AND_THE_ALLERGEN = set(
    "to any all kind kinds of for hai is are the both : se ki ka ke i am i'm im because as since mujhe bahut very severely "
    "also please -".split()
)
# fmt: on
WORDS_THAT_CONTINUE_A_LIST = {",", "&", "/", "and", "or", "aur", "ya"}
WORDS_THAT_MAY_STAND_BEFORE_A_LIST = {
    "a",
    "an",
    "have",
    "has",
    "my",
    "mujhe",
    "no",
    "with",
    "to",
    "got",
    "severe",
    "bad",
    ".",
    "!",
    "?",
}
WORDS_THAT_SAY_NOT = {"not", "never", "longer", "isn't", "isnt", "don't", "dont", "doesn't", "doesnt"}


def find_allergies_in_chat_message(message: str) -> tuple[set[str], set[str]]:
    """Returns (allergic to these, NOT allergic to these). "I'm allergic to peanuts and milk", "nut allergy", "moongphali se
    allergy hai", "मूंगफली से एलर्जी". Not every sentence is understood, and the model reads the message too. But what is
    found here is enforced by code for the whole chat, whatever the model does.

    It walks from the word "allergy" outwards, one word at a time. One big regex did the same and needed minutes for a
    message like "nut nut nut nut..."."""
    text = message.lower().replace("’", "'")
    for hindi_word, english_word in HINDI_WORDS_IN_ENGLISH.items():
        text = text.replace(hindi_word, english_word)
    for two_words, one_word in TWO_WORDS_FOR_ONE_ALLERGEN.items():
        text = text.replace(two_words, one_word)
    words = re.findall(r"[\w']+|[,.;:!?&/-]", replace_harmless_phrases(text))
    allergic_to: set[str] = set()
    not_allergic_to: set[str] = set()
    for position, word in enumerate(words):
        if not word.startswith(("allerg", "intoleran")):
            continue
        allergens, _end = read_list_of_allergens(words, position, direction=1)
        words_before = words[max(0, position - 2) : position]  # "not (really) allergic to..."
        if not allergens:
            allergens, start = read_list_of_allergens(words, position, direction=-1)
            words_before = words[max(0, start - 3) : start]  # "don't have a (nut allergy)"
            if words_before[-1:] == ["no"] and words[position - 1] != "," and word.startswith("allergy"):
                continue  # "no nut allergy": says nothing we should act on
        (not_allergic_to if WORDS_THAT_SAY_NOT.intersection(words_before) else allergic_to).update(allergens)
    return allergic_to, not_allergic_to - allergic_to


def read_list_of_allergens(words: list[str], allergy_position: int, direction: int) -> tuple[set[str], int]:
    """Reads "peanuts, milk and soy" from the word "allergy" to the right (1) or to the left (-1). Stops at the first word that
    is part of something else: in "allergic to nuts, paneer tikka please" the paneer is an order, not an allergy."""

    def get_word(position: int) -> str:
        return words[position] if 0 <= position < len(words) else "."

    position = allergy_position + direction
    while get_word(position) in WORDS_BETWEEN_ALLERGY_AND_THE_ALLERGEN or (get_word(position) == "," and direction == -1):
        position += direction
    allergens = set(find_allergens_named_by_one_word(get_word(position)))
    end_of_list = position
    while allergens:
        position += direction
        if get_word(position) not in WORDS_THAT_CONTINUE_A_LIST:
            break
        while get_word(position) in WORDS_THAT_CONTINUE_A_LIST:
            position += direction
        word_after = get_word(position + direction)
        is_a_complete_item = word_after in WORDS_THAT_CONTINUE_A_LIST | WORDS_THAT_MAY_STAND_BEFORE_A_LIST
        next_allergens = find_allergens_named_by_one_word(get_word(position))
        if not next_allergens or not is_a_complete_item:
            break
        allergens |= next_allergens
        end_of_list = position
    return allergens, end_of_list


@lru_cache(maxsize=2_000)
def find_allergens_named_by_one_word(word: str) -> frozenset[str]:
    return frozenset(name for name, regex in REGEX_FOR_EACH_ALLERGEN_A_PERSON_CAN_NAME.items() if regex.fullmatch(word))


def find_allergies_in_whole_chat(messages_of_the_user: list[str]) -> set[str]:
    allergies: set[str] = set()
    for message in messages_of_the_user:
        allergic_to, not_allergic_to = find_allergies_in_chat_message(message)
        allergies = (allergies | allergic_to) - not_allergic_to
    return allergies


def find_allergens_we_have_no_way_to_check(allergens_to_avoid: set[str]) -> list[str]:
    """Nobody labels dishes for kiwi or onion. We still block dishes that name it, but silence proves nothing."""
    return sorted(allergens_to_avoid - set(WORDS_THAT_REVEAL_EACH_ALLERGEN))


# ---------- what each dish is usually made with ----------

# The dataset has no ingredient lists, so this is general cooking knowledge about the kinds of dishes it contains, not
# information from the restaurants. Only ingredients that nearly every recipe uses belong here.
INGREDIENTS_NEARLY_EVERY_RECIPE_USES: dict[str, dict[str, list[str]]] = {
    "biryani": {"yogurt or ghee": ["dairy"]},
    "rogan josh": {"yogurt": ["dairy"]},
    "chole bhature": {"yogurt": ["dairy"]},
    "khichdi": {"ghee": ["dairy"]},
    "jeera rice": {"ghee": ["dairy"]},
    "butter chicken": {"cashew paste": ["tree_nut"]},
    "butter masala": {"cashew paste": ["tree_nut"]},
    "fried rice": {"soy sauce, which contains wheat": ["soy", "gluten"]},
    "manchurian": {"soy sauce, which contains wheat": ["soy", "gluten"]},
    "hakka noodles": {"soy sauce, which contains wheat": ["soy", "gluten"]},
    "kung pao": {"soy sauce, which contains wheat": ["soy", "gluten"]},
    "chilli paneer": {"soy sauce, which contains wheat": ["soy", "gluten"]},
    "sambar": {"mustard seeds": ["mustard"]},
    "dosa": {"mustard seeds": ["mustard"]},
    "vada": {"mustard seeds": ["mustard"]},
    "upma": {"mustard seeds": ["mustard"]},
    "lemon rice": {"mustard seeds": ["mustard"]},
    "thali": {"roti": ["gluten"], "mustard seeds": ["mustard"]},
}


# ---------- meat, egg and Jain rules ----------

MEAT_WORDS = (
    "chicken murg murgh kozhi mutton lamb goat gosht keema kheema beef pork bacon ham sausage salami pepperoni "
    "meat turkey duck nalli bheja kaleji liver haleem mangsho seafood"
).split()
REGEX_FOR_MEAT_OR_FISH_WORDS = build_regex_that_finds_any_of_these_words_unless_text_says_free_of_it(
    MEAT_WORDS + FISH_WORDS_IN_ENGLISH_AND_INDIAN_LANGUAGES + SHELLFISH_WORDS_IN_ENGLISH_AND_INDIAN_LANGUAGES
)
REGEX_FOR_EGG_WORDS = build_regex_that_finds_any_of_these_words_unless_text_says_free_of_it("egg anda omelette omelet".split())
INGREDIENTS_JAINS_DO_NOT_EAT = [
    *"onion garlic potato aloo alu carrot gajar beetroot beet radish mooli ginger adrak lehsun lahsun pyaz".split(),
    *"pyaaz kanda shallot leek yam jimikand suran arbi shakarkandi mushroom honey".split(),
    "sweet potato",  # two words, so it can't go in the space-separated strings above
]
REGEX_FOR_INGREDIENTS_JAINS_DO_NOT_EAT = build_regex_that_finds_any_of_these_words_unless_text_says_free_of_it(
    INGREDIENTS_JAINS_DO_NOT_EAT
)


@lru_cache(maxsize=512)
def build_and_remember_regex_for_one_unusual_allergen_word(unusual_allergen_word: str) -> re.Pattern:
    return build_regex_that_finds_any_of_these_words_unless_text_says_free_of_it([unusual_allergen_word])


# ---------- the decision ----------


@dataclass(frozen=True)
class WhatWeKnowAboutADish:
    true_diet_type: str  # "veg", "egg" or "nonveg"
    is_safe_for_jains: bool
    evidence_for_each_allergen: dict[str, dict[str, str]]  # {"dairy": {"found_in": "label"}, ...}
    restaurant_told_us_nothing_about_allergens: bool


@lru_cache(maxsize=20_000)
def study_dish_and_remember_the_answer(
    dish_name: str,
    dish_description: str,
    diet_label_from_data: str,
    jain_label_from_data: bool,
    allergen_labels_from_data: tuple[str, ...],
) -> WhatWeKnowAboutADish:
    name_and_description_together = f"{dish_name} . {dish_description}"
    if diet_label_from_data == "nonveg" or REGEX_FOR_MEAT_OR_FISH_WORDS.search(name_and_description_together):
        true_diet_type = "nonveg"
    elif diet_label_from_data == "egg" or REGEX_FOR_EGG_WORDS.search(name_and_description_together):
        true_diet_type = "egg"
    else:
        true_diet_type = "veg"
    # Only the name is searched here, because Jain descriptions often say "no onion, garlic or potato".
    is_safe_for_jains = (
        jain_label_from_data and true_diet_type == "veg" and not REGEX_FOR_INGREDIENTS_JAINS_DO_NOT_EAT.search(dish_name)
    )

    # setdefault keeps the first, strongest evidence: the label, then the dish's words, then the usual recipe.
    evidence: dict[str, dict[str, str]] = {}
    labels_were_given = LABEL_THAT_MEANS_THE_RESTAURANT_TOLD_US_NOTHING not in allergen_labels_from_data
    if labels_were_given:
        for allergen_name in convert_allergen_words_into_standard_names_so_synonyms_match(allergen_labels_from_data):
            evidence[allergen_name] = {"found_in": "label"}
    text_to_search = replace_harmless_phrases(name_and_description_together)
    for allergen_name, allergen_regex in REGEX_FOR_EACH_ALLERGEN_THAT_CAN_HIDE_IN_DISH_TEXT.items():
        if found_word := allergen_regex.search(text_to_search):
            evidence.setdefault(allergen_name, {"found_in": "dish text", "word": found_word.group(0)})
    for kind_of_dish, its_ingredients in INGREDIENTS_NEARLY_EVERY_RECIPE_USES.items():
        if kind_of_dish in dish_name.lower():
            for ingredient, allergens_in_it in its_ingredients.items():
                for allergen_name in allergens_in_it:
                    evidence.setdefault(allergen_name, {"found_in": "usual recipe", "ingredient": ingredient})
    return WhatWeKnowAboutADish(true_diet_type, is_safe_for_jains, evidence, not labels_were_given)


def study_dish(dish) -> WhatWeKnowAboutADish:
    return study_dish_and_remember_the_answer(
        dish.name or "",
        dish.description or "",
        (dish.diet_type or "nonveg").lower(),
        bool(dish.is_jain),
        tuple(dish.allergens or ()),
    )


def find_real_diet_type_of_dish_even_if_label_is_wrong(dish) -> str:
    """'veg', 'egg' or 'nonveg' after checking the label against the dish's own words."""
    return study_dish(dish).true_diet_type


def find_every_allergen_in_dish_including_unlabelled_ones(dish) -> set[str]:
    evidence = study_dish(dish).evidence_for_each_allergen
    return {name for name, proof in evidence.items() if proof["found_in"] != "usual recipe"}


def find_allergens_the_usual_recipe_adds(dish) -> set[str]:
    evidence = study_dish(dish).evidence_for_each_allergen
    return {name for name, proof in evidence.items() if proof["found_in"] == "usual recipe"}


@dataclass
class FoodSafetyDecision:
    is_allowed: bool
    reasons_it_is_blocked: list[str] = field(default_factory=list)  # sentences for people
    evidence: list[dict[str, Any]] = field(default_factory=list)  # the same, for code and for the saved record


def decide_if_user_can_safely_eat_this_dish(dish, users_diet: str, allergens_user_must_avoid: set[str]) -> FoodSafetyDecision:
    facts = study_dish(dish)
    reasons: list[str] = []
    evidence: list[dict[str, Any]] = []

    if users_diet == "veg" and facts.true_diet_type != "veg":
        reasons.append(f"{'egg' if facts.true_diet_type == 'egg' else 'non-veg'} dish, but the diet is vegetarian")
    elif users_diet == "eggetarian" and facts.true_diet_type == "nonveg":
        reasons.append("non-veg dish, but the diet is eggetarian")
    elif users_diet == "jain" and not facts.is_safe_for_jains:
        reasons.append("not Jain-friendly")
    if reasons:
        evidence.append({"rule": "diet", "user_diet": users_diet, "dish_diet": facts.true_diet_type})

    certain_clashes = []
    for allergen_name in sorted(allergens_user_must_avoid):
        proof = facts.evidence_for_each_allergen.get(allergen_name)
        if proof is None and allergen_name not in WORDS_THAT_REVEAL_EACH_ALLERGEN:
            unusual_allergen_regex = build_and_remember_regex_for_one_unusual_allergen_word(allergen_name.replace("_", " "))
            if found_word := unusual_allergen_regex.search(f"{dish.name} . {dish.description or ''}"):
                proof = {"found_in": "dish text", "word": found_word.group(0)}
        if proof is None:
            continue
        evidence.append({"rule": "allergen", "allergen": allergen_name, **proof})
        readable_name = allergen_name.replace("_", " ")
        if proof["found_in"] == "usual recipe":
            reasons.append(f"usually made with {proof['ingredient']} ({readable_name}), though the label doesn't say so")
        else:
            certain_clashes.append(readable_name)
    if certain_clashes:
        reasons.append("contains " + ", ".join(certain_clashes))
    if allergens_user_must_avoid and facts.restaurant_told_us_nothing_about_allergens:
        reasons.append("the restaurant gives no allergen information for it")
        evidence.append({"rule": "allergen", "found_in": "missing label"})
    return FoodSafetyDecision(is_allowed=not reasons, reasons_it_is_blocked=reasons, evidence=evidence)
