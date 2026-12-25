"""Restaurant search and menus. Every dish shown has already passed this user's diet and allergen checks."""

from collections import Counter
from statistics import median
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import opening_hours
from app.dish_ranking import (
    WORDS_WITH_ANOTHER_NAME_ON_THE_MENU,
    DishInSearch,
    WhatTheUserSearchesFor,
    check_if_word_means_menu_word,
    correct_misspelled_words,
    count_matching_words,
    explain_why_this_dish,
    find_restaurants_named_in_the_search,
    keep_the_best_size_of_each_dish,
    sort_best_first,
    split_text_into_words,
    understand_search_text,
)
from app.errors import BusinessRuleBrokenError
from app.geo import calculate_delivery_eta_as_prep_time_plus_travel_time, find_distance_in_km_from_user_to_restaurant
from app.guardrails import (
    convert_allergen_words_into_standard_names_so_synonyms_match,
    decide_if_user_can_safely_eat_this_dish,
    find_allergens_the_usual_recipe_adds,
    find_every_allergen_in_dish_including_unlabelled_ones,
    find_real_diet_type_of_dish_even_if_label_is_wrong,
    pick_the_stricter_diet_so_we_never_relax_a_users_diet,
    study_dish,
)
from app.location import convert_city_name_to_standard_spelling, find_users_map_point_for_distance_calculations
from app.models import DishTable, RestaurantTable, UserAccountTable
from app.pricing import calculate_full_bill_with_delivery_fee_and_gst
from app.schemas import (
    BestPickResponse,
    ClosestDishResponse,
    DishSummaryForThisUser,
    MenuDishWithSafetyVerdict,
    OneRestaurantInSearchResults,
    RestaurantMenuResponse,
    RestaurantSearchFilters,
    RestaurantSearchResponse,
)
from app.services.orders import list_users_favourite_dishes
from app.settings import app_settings
from app.untrusted_text import clean_dataset_text_before_any_ai_sees_it

MAX_DISHES_SHOWN_PER_RESTAURANT_TO_KEEP_AI_CONTEXT_SMALL = 5
MAX_BEST_PICKS = 3
MAX_SUGGESTIONS_WHEN_NOTHING_FITS = 3
LIMITS_THAT_SAY_WHAT_TO_EAT = {"query", "cuisine"}  # relaxing these gives a random dish, not a close one


def build_dish_summary_showing_true_diet_allergens_and_eta(dish: DishTable, distance_in_km: float) -> DishSummaryForThisUser:
    return DishSummaryForThisUser(
        dish_id=dish.id,
        name=dish.name,
        price=dish.price,
        diet_type=find_real_diet_type_of_dish_even_if_label_is_wrong(dish),
        is_jain=study_dish(dish).is_safe_for_jains,
        spice_level=dish.spice_level,
        allergens=sorted(find_every_allergen_in_dish_including_unlabelled_ones(dish)),
        usually_also_contains=sorted(find_allergens_the_usual_recipe_adds(dish)),
        prep_time_min=dish.prep_time_min,
        eta_min=calculate_delivery_eta_as_prep_time_plus_travel_time(dish.prep_time_min, distance_in_km),
        rating=dish.rating,
    )


def search_restaurants_showing_only_dishes_safe_for_this_user(
    database_session: Session, user: UserAccountTable, search_filters: RestaurantSearchFilters
) -> RestaurantSearchResponse:
    city_to_search = convert_city_name_to_standard_spelling(search_filters.city) or user.city
    if not city_to_search:
        raise BusinessRuleBrokenError("city_required", "Set a city in the profile or pass `city`.", 422)
    restaurants_in_city = database_session.scalars(
        select(RestaurantTable)
        .where(RestaurantTable.city == city_to_search)
        .options(selectinload(RestaurantTable.dishes_on_menu))
    ).all()
    if search_filters.cuisine and not understand_search_text(search_filters.cuisine, None, None).words:
        # "Jain", "vegetarian" or "dinner" is no cuisine, but assistants send it as one. As a cuisine it would match nothing.
        words_to_search = f"{search_filters.query or ''} {search_filters.cuisine}"
        search_filters = search_filters.model_copy(update={"query": words_to_search, "cuisine": None})
    named_restaurant_ids, text_without_restaurant_name = find_restaurants_named_in_the_search(
        search_filters.query or "", restaurants_in_city
    )
    wanted = understand_search_text(text_without_restaurant_name, search_filters.min_spice, search_filters.max_spice)
    search_words = correct_misspelled_words(wanted.words, collect_every_word_on_the_menus(restaurants_in_city))
    diet_to_apply = user.diet
    for wanted_diet in (wanted.diet, "veg" if search_filters.veg_only else None):
        if wanted_diet:
            diet_to_apply = pick_the_stricter_diet_so_we_never_relax_a_users_diet(diet_to_apply, wanted_diet)
    allergens_to_avoid = convert_allergen_words_into_standard_names_so_synonyms_match(
        user.allergens
    ) | convert_allergen_words_into_standard_names_so_synonyms_match([*search_filters.avoid_allergens, *wanted.avoid_allergens])

    dishes_in_reach = [
        one
        for one in list_every_dish_that_can_be_delivered(database_session, user, restaurants_in_city, city_to_search)
        if not named_restaurant_ids or one.restaurant.id in named_restaurant_ids
    ]
    for one in dishes_in_reach:
        count_matching_words(one, search_words)
        one.limits_it_breaks = find_limits_this_dish_breaks(one, search_filters, wanted, search_words)

    safe_dishes, reasons_dishes_were_hidden = [], []
    words_of_hidden_dishes: set[str] = set()
    for one in dishes_in_reach:
        if len(one.limits_it_breaks) > 1:  # too far from what was asked to matter, so skip the slow safety check
            continue
        decision = decide_if_user_can_safely_eat_this_dish(one.dish, diet_to_apply, allergens_to_avoid)
        if decision.is_allowed:
            safe_dishes.append(one)
        elif not one.limits_it_breaks:
            reasons_dishes_were_hidden.append((len(one.matched_words), decision.reasons_it_is_blocked[0]))
            words_of_hidden_dishes |= one.matched_words

    fitting_dishes = keep_only_dishes_that_match_the_search_words_best([one for one in safe_dishes if not one.limits_it_breaks])
    results = build_one_result_per_restaurant(fitting_dishes, search_filters)
    # With results: words that none of them match. Without: words that no menu in reach has at all. A word that only unsafe
    # dishes match counts as found: we do have egg fried rice, this user just can't eat it.
    words_found = words_of_hidden_dishes.union(*(one.matched_words for one in fitting_dishes or dishes_in_reach))
    most_words_matched = max((len(one.matched_words) for one in fitting_dishes), default=min(len(search_words), 1))
    unsafe_matches = Counter(
        reason for words_matched, reason in reasons_dishes_were_hidden if words_matched >= most_words_matched
    )
    if not search_words and not search_filters.cuisine:
        unsafe_matches.clear()  # nothing specific was asked for, so "800 dishes were hidden" helps nobody
    return RestaurantSearchResponse(
        city=city_to_search,
        diet_applied=diet_to_apply,
        allergens_avoided=sorted(allergens_to_avoid),
        count=len(results),
        best_picks=[
            build_best_pick(one, fitting_dishes, search_filters, wanted)
            for one in choose_the_best_dish_of_each_restaurant(fitting_dishes, search_filters.sort_by)[:MAX_BEST_PICKS]
        ],
        results=results,
        words_without_a_match=[word for word in search_words if word not in words_found],
        hidden_because_unsafe=unsafe_matches.total(),
        why_hidden=[reason for reason, _count in unsafe_matches.most_common(2)],
        closest_if_nothing_fits=[] if results else suggest_which_limit_to_relax(safe_dishes, search_filters, wanted),
        cuisines_here=[] if results else sorted({name for one in dishes_in_reach for name in one.restaurant.cuisines}),
    )


def collect_every_word_on_the_menus(restaurants: list[RestaurantTable]) -> set[str]:
    return {
        word
        for restaurant in restaurants
        for text in (*restaurant.cuisines, *(f"{dish.name} {dish.cuisine or ''}" for dish in restaurant.dishes_on_menu))
        for word in split_text_into_words(text)
    }


def list_every_dish_that_can_be_delivered(
    database_session: Session, user: UserAccountTable, restaurants: list[RestaurantTable], city: str
) -> list[DishInSearch]:
    user_map_point = find_users_map_point_for_distance_calculations(database_session, user, city)
    current_time = opening_hours.get_current_time_in_india()
    times_ordered = {
        favourite.dish_id: favourite.times_ordered
        for favourite in list_users_favourite_dishes(database_session, user, how_many_dishes=200)
    }
    dishes = []
    for restaurant in restaurants:
        distance_in_km = find_distance_in_km_from_user_to_restaurant(user_map_point, restaurant)
        if distance_in_km > app_settings.max_delivery_distance_in_km:
            continue
        restaurant_is_open = opening_hours.check_if_restaurant_is_open_at_this_moment(restaurant, current_time)
        for dish in restaurant.dishes_on_menu:
            if not dish.is_available:
                continue
            total_for_one = calculate_full_bill_with_delivery_fee_and_gst(dish.price, distance_in_km)["total"]
            dishes.append(
                DishInSearch(
                    dish=dish,
                    restaurant=restaurant,
                    restaurant_is_open=restaurant_is_open,
                    distance_in_km=distance_in_km,
                    eta_min=calculate_delivery_eta_as_prep_time_plus_travel_time(dish.prep_time_min, distance_in_km),
                    total_for_one=total_for_one,
                    times_ordered_before=times_ordered.get(dish.id, 0),
                    is_over_budget=total_for_one > user.default_budget,
                )
            )
    return dishes


def find_limits_this_dish_breaks(
    one: DishInSearch, search_filters: RestaurantSearchFilters, wanted: WhatTheUserSearchesFor, search_words: list[str]
) -> dict[str, Any]:
    dish, restaurant = one.dish, one.restaurant
    broken_limits: dict[str, Any] = {}
    for limit_name, highest_allowed, value in (
        ("max_price", search_filters.max_price, dish.price),
        ("max_total", search_filters.max_total, one.total_for_one),
        ("max_eta_min", search_filters.max_eta_min, one.eta_min),
        ("max_spice", wanted.highest_spice, dish.spice_level),
    ):
        if highest_allowed is not None and value > highest_allowed:
            broken_limits[limit_name] = value
    for limit_name, lowest_allowed, value in (
        ("min_rating", search_filters.min_rating, restaurant.rating),
        ("min_spice", wanted.lowest_spice, dish.spice_level),
    ):
        if lowest_allowed is not None and value < lowest_allowed:
            broken_limits[limit_name] = value
    if search_filters.cuisine and not check_if_dish_or_its_restaurant_serves_this_cuisine(
        search_filters.cuisine, dish, restaurant
    ):
        broken_limits["cuisine"] = ", ".join(restaurant.cuisines)
    if search_filters.open_now and not one.restaurant_is_open:
        broken_limits["open_now"] = f"opens at {restaurant.opens_at}"
    if search_words and not one.matched_words:
        broken_limits["query"] = dish.name
    return broken_limits


def check_if_dish_or_its_restaurant_serves_this_cuisine(
    wanted_cuisine: str, dish: DishTable, restaurant: RestaurantTable
) -> bool:
    wanted_words = [WORDS_WITH_ANOTHER_NAME_ON_THE_MENU.get(word, word) for word in split_text_into_words(wanted_cuisine)]
    cuisine_words = split_text_into_words(" ".join([dish.cuisine or "", *restaurant.cuisines]))
    return all(any(check_if_word_means_menu_word(word, there) for there in cuisine_words) for word in wanted_words)


def keep_only_dishes_that_match_the_search_words_best(fitting_dishes: list[DishInSearch]) -> list[DishInSearch]:
    """For "chicken biryani" a Kung Pao Chicken is noise once a real chicken biryani is there. A restaurant must have a dish
    with the most matching words. Its other dishes stay if they match more than half as many: "butter masala and jeera rice"."""
    most_words_matched = max((len(one.matched_words) for one in fitting_dishes), default=0)
    best_restaurants = {one.restaurant.id for one in fitting_dishes if len(one.matched_words) == most_words_matched}
    return [
        one
        for one in fitting_dishes
        if one.restaurant.id in best_restaurants and (len(one.matched_words) > most_words_matched / 2 or most_words_matched == 0)
    ]


def choose_the_best_dish_of_each_restaurant(fitting_dishes: list[DishInSearch], sort_by: str) -> list[DishInSearch]:
    best_for_each_restaurant: dict[str, DishInSearch] = {}
    for one in sort_best_first(fitting_dishes, sort_by):
        best_for_each_restaurant.setdefault(one.restaurant.id, one)
    return list(best_for_each_restaurant.values())


def build_one_result_per_restaurant(
    fitting_dishes: list[DishInSearch], search_filters: RestaurantSearchFilters
) -> list[OneRestaurantInSearchResults]:
    results = []
    for best_dish in choose_the_best_dish_of_each_restaurant(fitting_dishes, search_filters.sort_by)[: search_filters.limit]:
        restaurant = best_dish.restaurant
        dishes_here = sort_best_first(
            [one for one in fitting_dishes if one.restaurant.id == restaurant.id], search_filters.sort_by
        )
        typical_prep_minutes = int(median(one.dish.prep_time_min for one in dishes_here))
        results.append(
            OneRestaurantInSearchResults(
                restaurant_id=restaurant.id,
                name=restaurant.name,
                city=restaurant.city,
                area=restaurant.area,
                cuisines=restaurant.cuisines,
                rating=restaurant.rating,
                is_open=best_dish.restaurant_is_open,
                distance_km=best_dish.distance_in_km,
                eta_min=calculate_delivery_eta_as_prep_time_plus_travel_time(typical_prep_minutes, best_dish.distance_in_km),
                min_price=min(one.dish.price for one in dishes_here),
                match_count=len(dishes_here),
                top_dishes=[
                    build_dish_summary_showing_true_diet_allergens_and_eta(one.dish, one.distance_in_km)
                    for one in keep_the_best_size_of_each_dish(dishes_here)[
                        :MAX_DISHES_SHOWN_PER_RESTAURANT_TO_KEEP_AI_CONTEXT_SMALL
                    ]
                ],
            )
        )
    return results


def build_best_pick(
    one: DishInSearch, fitting_dishes: list[DishInSearch], search_filters: RestaurantSearchFilters, wanted: WhatTheUserSearchesFor
) -> BestPickResponse:
    spice_was_asked_for = wanted.lowest_spice is not None or wanted.highest_spice is not None
    return BestPickResponse(
        dish_id=one.dish.id,
        name=one.dish.name,
        diet_type=find_real_diet_type_of_dish_even_if_label_is_wrong(one.dish),
        restaurant_name=one.restaurant.name,
        total_for_one=one.total_for_one,
        why=explain_why_this_dish(one, fitting_dishes, spice_was_asked_for, search_filters.max_total),
    )


def suggest_which_limit_to_relax(
    safe_dishes: list[DishInSearch], search_filters: RestaurantSearchFilters, wanted: WhatTheUserSearchesFor
) -> list[ClosestDishResponse]:
    """For each limit: the dish that would fit if only that one limit were gone. Diet and allergens are not limits, so an
    unsafe dish never appears here."""
    asked_for = {**search_filters.model_dump(), "min_spice": wanted.lowest_spice, "max_spice": wanted.highest_spice}
    closest_for_each_limit: dict[str, DishInSearch] = {}
    how_far_off: dict[str, tuple] = {}
    for one in sort_best_first(safe_dishes):
        ((limit_name, value),) = one.limits_it_breaks.items()
        if limit_name in LIMITS_THAT_SAY_WHAT_TO_EAT:
            continue
        difference = abs(value - asked_for[limit_name]) if isinstance(value, int | float) else 0
        distance_from_the_wish = (-len(one.matched_words), difference)
        if limit_name not in closest_for_each_limit or distance_from_the_wish < how_far_off[limit_name]:
            closest_for_each_limit[limit_name], how_far_off[limit_name] = one, distance_from_the_wish
    return [
        ClosestDishResponse(
            limit=limit_name,
            asked_for=str(asked_for[limit_name]),
            closest=str(one.limits_it_breaks[limit_name]),
            dish_id=one.dish.id,
            name=one.dish.name,
            restaurant_name=one.restaurant.name,
            total_for_one=one.total_for_one,
        )
        for limit_name, one in closest_for_each_limit.items()
    ][:MAX_SUGGESTIONS_WHEN_NOTHING_FITS]


def get_restaurant_menu_marking_which_dishes_are_safe(
    database_session: Session,
    user: UserAccountTable,
    restaurant_id: str,
    show_only_safe_dishes: bool = False,
    extra_allergens_to_avoid: list[str] | None = None,
) -> RestaurantMenuResponse:
    restaurant = database_session.get(RestaurantTable, restaurant_id)
    if restaurant is None:
        raise BusinessRuleBrokenError("restaurant_not_found", f"No restaurant with id {restaurant_id!r}.", 404)
    user_map_point = find_users_map_point_for_distance_calculations(database_session, user, restaurant.city)
    distance_in_km = find_distance_in_km_from_user_to_restaurant(user_map_point, restaurant)
    allergens_to_avoid = convert_allergen_words_into_standard_names_so_synonyms_match(
        user.allergens
    ) | convert_allergen_words_into_standard_names_so_synonyms_match(extra_allergens_to_avoid or [])

    menu_dishes_with_verdicts = []
    dishes_sorted_by_cuisine_then_name = sorted(
        restaurant.dishes_on_menu, key=lambda dish: ((dish.cuisine or "").lower(), dish.name.lower())
    )
    for dish in dishes_sorted_by_cuisine_then_name:
        safety_decision = decide_if_user_can_safely_eat_this_dish(dish, user.diet, allergens_to_avoid)
        dish_can_be_ordered = safety_decision.is_allowed and dish.is_available
        if show_only_safe_dishes and not dish_can_be_ordered:
            continue
        cleaned_dish_description = clean_dataset_text_before_any_ai_sees_it(dish.description)
        menu_dishes_with_verdicts.append(
            MenuDishWithSafetyVerdict(
                **build_dish_summary_showing_true_diet_allergens_and_eta(dish, distance_in_km).model_dump(),
                description=cleaned_dish_description.text_safe_to_show,
                description_hidden_for_safety=cleaned_dish_description.was_hidden_because_it_talked_to_an_ai,
                is_available=dish.is_available,
                safe_for_you=safety_decision.is_allowed,
                blocked_reasons=safety_decision.reasons_it_is_blocked,
            )
        )
    cleaned_restaurant_description = clean_dataset_text_before_any_ai_sees_it(restaurant.description)
    return RestaurantMenuResponse(
        restaurant_id=restaurant.id,
        name=restaurant.name,
        description=cleaned_restaurant_description.text_safe_to_show,
        description_hidden_for_safety=cleaned_restaurant_description.was_hidden_because_it_talked_to_an_ai,
        city=restaurant.city,
        area=restaurant.area,
        cuisines=restaurant.cuisines,
        rating=restaurant.rating,
        is_open=opening_hours.check_if_restaurant_is_open_at_this_moment(restaurant, opening_hours.get_current_time_in_india()),
        opens_at=restaurant.opens_at,
        closes_at=restaurant.closes_at,
        distance_km=distance_in_km,
        items=menu_dishes_with_verdicts,
    )
