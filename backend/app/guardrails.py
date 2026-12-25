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
