"""Small tests for functions that don't need the database: guardrails, distance, hours, pricing, data loading."""

import time
from collections import Counter
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.dataset_loader import (
    build_restaurant_and_dish_rows_from_raw_data,
    read_raw_restaurant_rows_and_dish_rows_from_dataset,
)
from app.geo import (
    calculate_rider_travel_minutes_for_this_distance,
    calculate_straight_line_distance_in_km_between_two_map_points,
)
from app.guardrails import (
    convert_allergen_words_into_standard_names_so_synonyms_match,
    convert_any_diet_spelling_into_one_of_our_four_diets,
    decide_if_user_can_safely_eat_this_dish,
    find_allergies_in_chat_message,
    find_allergies_in_whole_chat,
    find_every_allergen_in_dish_including_unlabelled_ones,
    find_real_diet_type_of_dish_even_if_label_is_wrong,
)
from app.opening_hours import check_if_restaurant_is_open_at_this_moment
from app.pricing import calculate_delivery_fee_from_distance, calculate_full_bill_with_delivery_fee_and_gst
from app.settings import app_settings


def make_fake_dish_without_a_database(name, diet_type="veg", description="", allergens=(), is_jain=False):
    return SimpleNamespace(name=name, diet_type=diet_type, description=description, allergens=list(allergens), is_jain=is_jain)


def test_allergen_synonyms_become_one_standard_name():
    assert convert_allergen_words_into_standard_names_so_synonyms_match(["Peanut", "nuts", "Milk", "n/a"]) == {
        "peanut",
        "tree_nut",
        "dairy",
    }
    assert convert_allergen_words_into_standard_names_so_synonyms_match("Soya") == {"soy"}


def test_diet_spellings_and_unknown_diets():
    assert convert_any_diet_spelling_into_one_of_our_four_diets("Non-Veg") == "nonveg"
    assert convert_any_diet_spelling_into_one_of_our_four_diets("Vegetarian") == "veg"
    with pytest.raises(ValueError):
        convert_any_diet_spelling_into_one_of_our_four_diets("keto")


def test_dish_text_scan_finds_hidden_meat_egg_and_allergens():
    fake = make_fake_dish_without_a_database
    assert find_real_diet_type_of_dish_even_if_label_is_wrong(fake("Veg Bowl", description="with chicken")) == "nonveg"
    assert find_real_diet_type_of_dish_even_if_label_is_wrong(fake("Eggless Cake")) == "veg"
    assert find_real_diet_type_of_dish_even_if_label_is_wrong(fake("Cake", description="made without egg")) == "veg"
    assert find_real_diet_type_of_dish_even_if_label_is_wrong(fake("Anda Bhurji")) == "egg"
    assert "peanut" in find_every_allergen_in_dish_including_unlabelled_ones(fake("Groundnut Chutney"))
    assert "peanut" not in find_every_allergen_in_dish_including_unlabelled_ones(fake("Peanut-free Laddoo"))
    assert "dairy" not in find_every_allergen_in_dish_including_unlabelled_ones(
        fake("Thai Curry", description="cooked in coconut milk")
    )
    assert "tree_nut" in find_every_allergen_in_dish_including_unlabelled_ones(fake("Shake", description="almond milk base"))


def test_jain_rules():
    fake = make_fake_dish_without_a_database
    assert decide_if_user_can_safely_eat_this_dish(fake("Jain Dal", is_jain=True), "jain", set()).is_allowed
    assert not decide_if_user_can_safely_eat_this_dish(fake("Dal Tadka"), "jain", set()).is_allowed
    assert not decide_if_user_can_safely_eat_this_dish(fake("Aloo Jain Sabzi", is_jain=True), "jain", set()).is_allowed


def test_unusual_allergen_is_matched_by_its_own_word():
    kiwi_decision = decide_if_user_can_safely_eat_this_dish(
        make_fake_dish_without_a_database("Kiwi Smoothie"), "nonveg", {"kiwi"}
    )
    assert not kiwi_decision.is_allowed and kiwi_decision.reasons_it_is_blocked == ["contains kiwi"]


def test_distance_and_rider_travel_time():
    bengaluru_to_mumbai_km = calculate_straight_line_distance_in_km_between_two_map_points(12.9716, 77.5946, 19.0760, 72.8777)
    assert 830 < bengaluru_to_mumbai_km < 860
    assert calculate_rider_travel_minutes_for_this_distance(0) == 5
    assert calculate_rider_travel_minutes_for_this_distance(4) == 5 + 12


def test_opening_hours_including_overnight_kitchens():
    night_kitchen = SimpleNamespace(is_open=True, opens_at="18:00", closes_at="02:00")

    def at_hour(hour_of_day):
        return datetime(2026, 1, 1, hour_of_day, 0)

    assert check_if_restaurant_is_open_at_this_moment(night_kitchen, at_hour(23))
    assert check_if_restaurant_is_open_at_this_moment(night_kitchen, at_hour(1))
    assert not check_if_restaurant_is_open_at_this_moment(night_kitchen, at_hour(13))
    night_kitchen.is_open = False
    assert not check_if_restaurant_is_open_at_this_moment(night_kitchen, at_hour(23))
    no_hours_given = SimpleNamespace(is_open=True, opens_at=None, closes_at=None)
    assert check_if_restaurant_is_open_at_this_moment(no_hours_given, at_hour(4))


def test_delivery_fee_and_gst():
    assert calculate_delivery_fee_from_distance(2) == 20
    assert calculate_delivery_fee_from_distance(5) == 32
    assert calculate_delivery_fee_from_distance(30) == 60
    assert calculate_full_bill_with_delivery_fee_and_gst(0, 5)["total"] == 0
    assert calculate_full_bill_with_delivery_fee_and_gst(250, 2) == {"subtotal": 250, "delivery_fee": 20, "gst": 13, "total": 283}


def test_loader_understands_messy_csv_style_rows():
    messy_restaurant_rows = [
        {
            "Restaurant_ID": "R9",
            "Restaurant_Name": "Messy Place",
            "City": "Bangalore",
            "Location": "12.97, 77.59",
            "Cuisine": "Chinese; Thai",
            "Timings": "11 AM - 11 PM",
            "Status": "Open",
        }
    ]
    messy_dish_rows = [
        {
            "Item_ID": "1",
            "Restaurant": "Messy Place",
            "Item_Name": "Thai Curry",
            "Veg_NonVeg": "Non-Veg",
            "Spiciness": "Hot",
            "Allergens": "Peanut, Soy",
            "Price": "₹1,250",
            "Prep_Time": "15 min",
            "Jain": "no",
        }
    ]
    restaurants, dishes, loading_report = build_restaurant_and_dish_rows_from_raw_data(messy_restaurant_rows, messy_dish_rows)
    restaurant, dish = restaurants[0], dishes[0]
    assert (restaurant.id, restaurant.city, restaurant.lat, restaurant.cuisines, restaurant.opens_at, restaurant.closes_at) == (
        "R9",
        "bengaluru",
        12.97,
        ["Chinese", "Thai"],
        "11:00",
        "23:00",
    )
    assert (dish.restaurant_id, dish.diet_type, dish.spice_level, dish.price, dish.prep_time_min, dish.is_jain) == (
        "R9",
        "nonveg",
        4,
        1250,
        15,
        False,
    )
    assert loading_report["skipped_dishes"] == 0


def test_official_dataset_loads_completely_and_correctly():
    raw_rows = read_raw_restaurant_rows_and_dish_rows_from_dataset(app_settings.official_dataset_folder)
    restaurants, dishes, loading_report = build_restaurant_and_dish_rows_from_raw_data(*raw_rows)
    assert (len(restaurants), len({dish.id for dish in dishes}), len(dishes)) == (120, 3000, 3000)  # JSON + CSV, not doubled
    assert Counter(dish.diet_type for dish in dishes) == {"veg": 2032, "nonveg": 775, "egg": 193}
    assert (dishes[0].id, dishes[0].restaurant_id, dishes[0].price, dishes[0].prep_time_min) == ("D0001", "R001", 343, 10)
    assert (restaurants[0].opens_at, restaurants[0].closes_at) == ("10:00", "23:00")
    assert sum(not restaurant.is_open for restaurant in restaurants) == 9
    assert loading_report == {"unknown_fields": ["restaurant.price_band"], "skipped_dishes": 0}


def test_allergies_are_found_in_chat_messages():
    for message, expected in {
        "I'm allergic to peanuts": {"peanut"},
        "allergic to milk, eggs and soy": {"dairy", "egg", "soy"},
        "I am allergic to peanuts, paneer tikka please": {"peanut"},  # the paneer is an order
        "paneer tikka, I have a peanut allergy": {"peanut"},
        "No peanuts, I'm allergic": {"peanut"},
        "mujhe moongphali se allergy hai": {"peanut"},
        "मुझे दूध और काजू से एलर्जी है": {"dairy", "tree_nut"},
        "my friend is allergic to seafood": {"fish", "shellfish"},
        "I love paneer": set(),
        "no nut allergy": set(),
        "no allergies, paneer please": set(),
        "allergic to coconut milk": set(),  # not dairy
    }.items():
        assert find_allergies_in_chat_message(message)[0] == expected, message
    assert find_allergies_in_whole_chat(["allergic to nuts and milk", "I'm not allergic to milk"]) == {"peanut", "tree_nut"}


def test_a_hostile_message_cannot_keep_the_allergy_reader_busy():
    started_at = time.perf_counter()
    for message in ("nut " * 250 + "allergi", "allergy " * 125, "milk, " * 160 + "allergy", "allergic to " + "nut and " * 120):
        find_allergies_in_chat_message(message)
    assert time.perf_counter() - started_at < 1
