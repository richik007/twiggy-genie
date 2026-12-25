"""What the user's search words mean, which fitting dish to recommend first, and why.

Only plain functions: no database and no AI. The reasons are facts we worked out ourselves, so an assistant can repeat them
instead of inventing its own ("our most popular dish!").
"""

import re
from dataclasses import dataclass, field
from difflib import get_close_matches
from functools import lru_cache
from typing import Any

from app.models import DishTable, RestaurantTable

# ---------- understanding the search words ----------

# fmt: off
WORDS_THAT_SAY_NOTHING_ABOUT_THE_DISH = set(
    "a an the and or with for from me my i we us want some something anything food order please under in of to get any dish "
    "at by can you is it that this today tonight now quick fast cheap good nice best tasty near nearby home office "
    "breakfast brunch lunch dinner supper meal snack khana kuch mujhe chahiye rupees rs".split()
)
# fmt: on
WORDS_FOR_SPICY = {"spicy", "hot", "fiery", "teekha", "tikha", "teekhi"}
WORDS_FOR_MILD = {"mild", "bland", "light"}
WORDS_WITH_ANOTHER_NAME_ON_THE_MENU = {"sweet": "dessert", "meetha": "dessert", "mithai": "dessert", "pudding": "dessert"}
LOWEST_SPICE_LEVEL_THAT_COUNTS_AS_SPICY = 3
HIGHEST_SPICE_LEVEL_THAT_COUNTS_AS_MILD = 2
HOW_SIMILAR_A_MISSPELLED_WORD_MUST_BE = 0.8  # "biriyani" is read as "biryani"

POINTS_FOR_A_WORD_IN_THE_DISH_NAME = 3
POINTS_FOR_A_WORD_IN_THE_CUISINE = 2
POINTS_FOR_A_WORD_IN_THE_DESCRIPTION = 1


@dataclass(frozen=True)
class WhatTheUserSearchesFor:
    words: list[str]  # only words that can match a dish or cuisine: ["paneer", "biryani"]
    lowest_spice: int | None
    highest_spice: int | None
    diet: str | None  # "veg" or "jain" if the text says so
    avoid_allergens: list[str]  # from "gluten free", "without onion"


def make_word_singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


@lru_cache(maxsize=20_000)  # every search reads the same few thousand dish names
def split_text_into_words(text: str | None) -> tuple[str, ...]:
    return tuple(make_word_singular(word) for word in re.findall(r"\w+", (text or "").lower()))


def understand_search_text(search_text: str, lowest_spice: int | None, highest_spice: int | None) -> WhatTheUserSearchesFor:
    text = re.sub(r"\bnon[\s-]?veg\w*", " ", search_text.lower())
    text = re.sub(r"\b(?:not|no|less|without|non)[\s-](?:too |very )?(?:spicy|spice|hot|chilli)\b", " mild ", text)
    free_of = r"\b(?:no|without) (\w+)|\b(\w+)[\s-]free\b"
    avoid_allergens = [before or after for before, after in re.findall(free_of, text)]
    text = re.sub(free_of, " ", text)
    words = []
    diet = None
    for word in split_text_into_words(text):
        if word == "jain":
            diet = "jain"
        elif word in {"veg", "vegetarian", "vegan", "veggie"}:
            diet = diet or "veg"
        elif word in WORDS_FOR_SPICY:
            lowest_spice = max(lowest_spice or 0, LOWEST_SPICE_LEVEL_THAT_COUNTS_AS_SPICY)
        elif word in WORDS_FOR_MILD:
            mildest_so_far = HIGHEST_SPICE_LEVEL_THAT_COUNTS_AS_MILD if highest_spice is None else highest_spice
            highest_spice = min(mildest_so_far, HIGHEST_SPICE_LEVEL_THAT_COUNTS_AS_MILD)
        elif word not in WORDS_THAT_SAY_NOTHING_ABOUT_THE_DISH and not word.isdigit():
            words.append(WORDS_WITH_ANOTHER_NAME_ON_THE_MENU.get(word, word))
    return WhatTheUserSearchesFor(list(dict.fromkeys(words)), lowest_spice, highest_spice, diet, avoid_allergens)


def correct_misspelled_words(words: list[str], words_on_the_menus: set[str]) -> list[str]:
    """Only words found on no menu at all are changed, and only if the first letter fits: "spice" must not become "rice"."""
    corrected_words = []
    for word in words:
        is_on_a_menu = any(check_if_word_means_menu_word(word, menu_word) for menu_word in words_on_the_menus)
        candidates = [menu_word for menu_word in words_on_the_menus if menu_word[0] == word[0]]
        similar_words = get_close_matches(word, sorted(candidates), n=1, cutoff=HOW_SIMILAR_A_MISSPELLED_WORD_MUST_BE)
        corrected_words.append(similar_words[0] if similar_words and not is_on_a_menu and len(word) > 3 else word)
    return corrected_words


def check_if_word_means_menu_word(word: str, menu_word: str) -> bool:
    """Whole words, or the start of one ("choco" for chocolate). Looking anywhere inside a word finds tea in "steak"."""
    return word == menu_word or (len(word) >= 4 and menu_word.startswith(word))


def find_restaurants_named_in_the_search(search_text: str, restaurants: list[RestaurantTable]) -> tuple[list[str], str]:
    """ "chicken biryani from Masala Cafe" -> the ids of every Masala Cafe, and the text without that name."""
    text = " ".join(re.findall(r"\w+", search_text.lower()))
    for ignore_the_number in (False, True):  # "Masala Cafe 68" is one restaurant, "Masala Cafe" may be several
        ids_for_each_name: dict[str, list[str]] = {}
        for restaurant in restaurants:
            name = " ".join(re.findall(r"\w+", restaurant.name.lower()))
            name = re.sub(r" \d+$", "", name) if ignore_the_number else name
            if " " in name and f" {name} " in f" {text} ":
                ids_for_each_name.setdefault(name, []).append(restaurant.id)
        if ids_for_each_name:
            longest_name = max(ids_for_each_name, key=len)
            return ids_for_each_name[longest_name], text.replace(longest_name, " ")
    return [], text


# ---------- one dish in a search ----------


@dataclass
class DishInSearch:
    dish: DishTable
    restaurant: RestaurantTable
    restaurant_is_open: bool
    distance_in_km: float
    eta_min: int
    total_for_one: int  # what one portion really costs, with delivery and GST
    times_ordered_before: int
    is_over_budget: bool
    matched_words: set[str] = field(default_factory=set)
    word_points: int = 0
    limits_it_breaks: dict[str, Any] = field(default_factory=dict)  # {"max_eta_min": 41}: the limit and what the dish has


def count_matching_words(dish_in_search: DishInSearch, words: list[str]) -> None:
    dish, restaurant = dish_in_search.dish, dish_in_search.restaurant
    words_in_each_place = {
        POINTS_FOR_A_WORD_IN_THE_DISH_NAME: split_text_into_words(dish.name),
        POINTS_FOR_A_WORD_IN_THE_CUISINE: split_text_into_words(" ".join([dish.cuisine or "", *restaurant.cuisines])),
        POINTS_FOR_A_WORD_IN_THE_DESCRIPTION: split_text_into_words(dish.description),
    }
    for word in words:
        for points, words_there in words_in_each_place.items():
            if any(check_if_word_means_menu_word(word, word_there) for word_there in words_there):
                dish_in_search.matched_words.add(word)
                dish_in_search.word_points += points
                break


def calculate_recommendation_points(dish_in_search: DishInSearch) -> float:
    """A simple sum you can check by hand. One point is worth half a star, 15 minutes, or one earlier order."""
    return (
        2 * dish_in_search.dish.rating
        + dish_in_search.restaurant.rating
        + min(dish_in_search.times_ordered_before, 3)
        - dish_in_search.eta_min / 15
        - (3 if dish_in_search.is_over_budget else 0)
    )


def sort_best_first(dishes: list[DishInSearch], sort_by: str = "relevance") -> list[DishInSearch]:
    what_the_user_cares_about_most = {
        "relevance": lambda one: 0,
        "rating": lambda one: -one.restaurant.rating,
        "eta": lambda one: one.eta_min,
        "price": lambda one: one.total_for_one,
    }[sort_by]
    return sorted(
        dishes,
        key=lambda one: (
            -len(one.matched_words),
            what_the_user_cares_about_most(one),
            -one.word_points,
            -calculate_recommendation_points(one),
            one.dish.id,  # so equal dishes always come in the same order
        ),
    )


def keep_the_best_size_of_each_dish(dishes_best_first: list[DishInSearch]) -> list[DishInSearch]:
    """Menus list Masala Dosa, Masala Dosa (Large) and Masala Dosa (Combo). Three of those are not three choices."""
    best_for_each_name: dict[str, DishInSearch] = {}
    for one in dishes_best_first:
        name_without_size = re.sub(r"\s*\((?:small|medium|regular|large|special|combo)\)$", "", one.dish.name.lower())
        best_for_each_name.setdefault(name_without_size, one)
    return list(best_for_each_name.values())


# ---------- why this dish ----------

MAX_REASONS_PER_DISH = 4


def explain_why_this_dish(
    chosen: DishInSearch, every_fitting_dish: list[DishInSearch], spice_was_asked_for: bool, max_total: int | None
) -> list[str]:
    reasons = []
    if chosen.times_ordered_before:
        times = chosen.times_ordered_before
        reasons.append("you ordered it once before" if times == 1 else f"you ordered it {times} times before")
    if spice_was_asked_for:
        reasons.append(f"spice level {chosen.dish.spice_level} of 5")
    below_limit = (
        f", ₹{max_total - chosen.total_for_one} below your limit" if max_total and max_total > chosen.total_for_one else ""
    )
    reasons.append(f"₹{chosen.total_for_one} with delivery and GST{below_limit}")
    if len(every_fitting_dish) > 1 and chosen.eta_min == min(one.eta_min for one in every_fitting_dish):
        reasons.append(f"arrives first, in about {chosen.eta_min} minutes")
    else:
        reasons.append(f"arrives in about {chosen.eta_min} minutes")
    if len(every_fitting_dish) > 1 and chosen.dish.rating == max(one.dish.rating for one in every_fitting_dish):
        reasons.append(f"best rated of the {len(every_fitting_dish)} dishes that fit, {chosen.dish.rating}")
    else:
        reasons.append(f"rated {chosen.dish.rating}")
    if chosen.is_over_budget:
        reasons.insert(0, "above the budget in your profile")
    return reasons[:MAX_REASONS_PER_DISH]
