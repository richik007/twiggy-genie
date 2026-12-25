from tests.conftest import create_test_user_and_return_auth_headers


def collect_every_dish_id_in_search_results(search_response) -> set[str]:
    return {dish["dish_id"] for restaurant in search_response.json()["results"] for dish in restaurant["top_dishes"]}


def call_search_and_fail_loudly_if_not_200(api_client, auth_headers, **search_filters):
    search_response = api_client.get("/api/restaurants", headers=auth_headers, params=search_filters)
    assert search_response.status_code == 200, search_response.text
    return search_response


def test_vegetarian_never_sees_meat_egg_or_mislabelled_dishes(api_client_for_tests):
    vegetarian = create_test_user_and_return_auth_headers(api_client_for_tests, diet="veg")
    visible_dishes = collect_every_dish_id_in_search_results(
        call_search_and_fail_loudly_if_not_200(api_client_for_tests, vegetarian)
    )
    assert "d3" not in visible_dishes  # chicken
    assert "d5" not in visible_dishes  # egg curry
    assert "d6" not in visible_dishes  # labelled veg, but its description says chicken
    assert {"d1", "d2", "d4"} <= visible_dishes


def test_eggetarian_sees_egg_but_not_meat(api_client_for_tests):
    eggetarian = create_test_user_and_return_auth_headers(api_client_for_tests, diet="eggetarian")
    visible_dishes = collect_every_dish_id_in_search_results(
        call_search_and_fail_loudly_if_not_200(api_client_for_tests, eggetarian)
    )
    assert "d5" in visible_dishes and "d3" not in visible_dishes


def test_jain_user_sees_only_jain_dishes(api_client_for_tests):
    jain_user = create_test_user_and_return_auth_headers(api_client_for_tests, diet="jain")
    assert collect_every_dish_id_in_search_results(call_search_and_fail_loudly_if_not_200(api_client_for_tests, jain_user)) == {
        "d4"
    }


def test_peanut_allergy_catches_peanuts_missing_from_the_label(api_client_for_tests):
    peanut_allergic = create_test_user_and_return_auth_headers(api_client_for_tests, allergens=["peanut"])
    visible_dishes = collect_every_dish_id_in_search_results(
        call_search_and_fail_loudly_if_not_200(api_client_for_tests, peanut_allergic)
    )
    assert "d2" not in visible_dishes  # "Masala Peanut Chaat" has an empty allergen list
    assert "d1" in visible_dishes


def test_allergens_given_for_one_search_are_avoided_too(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    visible_dishes = collect_every_dish_id_in_search_results(
        call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, avoid_allergens=["dairy"])
    )
    assert "d1" not in visible_dishes and "d7" not in visible_dishes


def test_closed_far_away_and_other_city_restaurants_are_hidden(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    visible_names = {r["name"] for r in call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user).json()["results"]}
    assert "Night Owl" not in visible_names  # opens at 18:00, it's 13:00
    assert "Far Away Dhaba" not in visible_names  # about 37 km away
    assert "Bombay Bites" not in visible_names  # another city
    names_including_closed = {
        r["name"]
        for r in call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, open_now=False).json()["results"]
    }
    assert "Night Owl" in names_including_closed


def test_price_eta_and_spice_filters_hold_for_every_dish(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    cheap_results = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, max_price=200).json()["results"]
    assert all(dish["price"] <= 200 for restaurant in cheap_results for dish in restaurant["top_dishes"])
    fast_results = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, max_eta_min=25).json()["results"]
    assert all(dish["eta_min"] <= 25 for restaurant in fast_results for dish in restaurant["top_dishes"])
    spicy_results = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, query="something spicy").json()[
        "results"
    ]
    spice_levels_found = [dish["spice_level"] for restaurant in spicy_results for dish in restaurant["top_dishes"]]
    assert spice_levels_found and min(spice_levels_found) >= 3  # the word "spicy" becomes min_spice=3


def test_max_total_counts_delivery_and_gst(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    by_dish_price = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, max_price=260)
    by_whole_bill = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, max_total=260)
    assert "d1" in collect_every_dish_id_in_search_results(by_dish_price)  # the dish costs exactly 260
    assert "d1" not in collect_every_dish_id_in_search_results(by_whole_bill)


def test_naming_a_restaurant_puts_it_first(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    found = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, query="order from Sweet Tooth").json()
    assert found["results"][0]["name"] == "Sweet Tooth"


def test_veg_only_flag_makes_a_nonveg_profile_stricter(api_client_for_tests):
    nonveg_user = create_test_user_and_return_auth_headers(api_client_for_tests, diet="nonveg")
    visible_dishes = collect_every_dish_id_in_search_results(
        call_search_and_fail_loudly_if_not_200(api_client_for_tests, nonveg_user, veg_only=True)
    )
    assert "d3" not in visible_dishes and "d1" in visible_dishes


def test_text_search_and_old_city_names(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    assert collect_every_dish_id_in_search_results(
        call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, query="paneer")
    ) == {"d1"}
    mumbai_search = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, city="Bombay").json()
    assert mumbai_search["city"] == "mumbai" and mumbai_search["results"][0]["name"] == "Bombay Bites"


def test_delivery_eta_is_more_than_prep_time(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    first_result = call_search_and_fail_loudly_if_not_200(api_client_for_tests, any_user, query="paneer").json()["results"][0]
    first_dish = first_result["top_dishes"][0]
    assert first_dish["eta_min"] > first_dish["prep_time_min"]


def test_menu_marks_unsafe_dishes_and_can_hide_them(api_client_for_tests):
    veg_peanut_allergic = create_test_user_and_return_auth_headers(api_client_for_tests, diet="veg", allergens=["peanuts"])
    full_menu = api_client_for_tests.get("/api/restaurants/r1/menu", headers=veg_peanut_allergic).json()
    menu_by_dish_id = {dish["dish_id"]: dish for dish in full_menu["items"]}
    assert menu_by_dish_id["d2"]["safe_for_you"] is False
    assert "contains peanut" in menu_by_dish_id["d2"]["blocked_reasons"]
    assert menu_by_dish_id["d1"]["safe_for_you"] is True
    safe_menu = api_client_for_tests.get(
        "/api/restaurants/r1/menu", headers=veg_peanut_allergic, params={"only_safe": True}
    ).json()
    assert {dish["dish_id"] for dish in safe_menu["items"]} == {"d1", "d4", "d7"}
    assert api_client_for_tests.get("/api/restaurants/nope/menu", headers=veg_peanut_allergic).status_code == 404


# ---------- recommendations ----------


def search(api_client, auth_headers, **filters) -> dict:
    return call_search_and_fail_loudly_if_not_200(api_client, auth_headers, **filters).json()


def test_best_picks_come_with_reasons_that_are_facts(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests, diet="veg")
    best_pick = search(api_client_for_tests, user, query="spicy paneer", max_total=400)["best_picks"][0]
    total = best_pick["total_for_one"]
    assert best_pick["dish_id"] == "d1" and best_pick["restaurant_name"] == "Spice Route"
    assert best_pick["why"][0] == "spice level 4 of 5"
    assert best_pick["why"][1] == f"₹{total} with delivery and GST, ₹{400 - total} below your limit"


def test_dishes_ordered_before_move_up(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests, diet="veg")
    before = search(api_client_for_tests, user)["best_picks"][0]
    api_client_for_tests.post("/api/cart/items", headers=user, json={"dish_id": "d2", "quantity": 3})
    confirmation_id = api_client_for_tests.post("/api/orders/preview", headers=user).json()["confirmation_id"]
    api_client_for_tests.post("/api/orders", headers=user, json={"confirmation_id": confirmation_id})
    after = search(api_client_for_tests, user)["best_picks"][0]
    assert before["dish_id"] != "d2" and after["dish_id"] == "d2"
    assert after["why"][0] == "you ordered it 3 times before"


def test_a_word_in_a_restaurants_name_is_not_a_dish(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    assert collect_ids(search(api_client_for_tests, user, query="something sweet")) == {"d11"}  # a dessert
    assert search(api_client_for_tests, user, query="rice")["count"] == 0  # "Spice Route" has no rice
    assert collect_ids(search(api_client_for_tests, user, query="thali from spice route")) == {"d7"}


def collect_ids(search_result: dict) -> set[str]:
    return {dish["dish_id"] for restaurant in search_result["results"] for dish in restaurant["top_dishes"]}


def test_everyday_ways_to_ask_are_understood(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    assert search(api_client_for_tests, user, query="dinner")["count"] > 0
    assert collect_ids(search(api_client_for_tests, user, query="2 panner tikkas please")) == {"d1"}  # misspelled, plural
    assert collect_ids(search(api_client_for_tests, user, query="jain food")) == {"d4"}
    assert "d1" not in collect_ids(search(api_client_for_tests, user, query="not spicy"))
    assert "d1" not in collect_ids(search(api_client_for_tests, user, query="dairy free lunch"))
    assert "d3" not in collect_ids(search(api_client_for_tests, user, query="veg dinner"))


def test_a_search_says_what_it_could_not_find(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    partly = search(api_client_for_tests, user, query="paneer pizza")
    assert collect_ids(partly) == {"d1"} and partly["words_without_a_match"] == ["pizza"]
    nothing = search(api_client_for_tests, user, query="pizza")
    assert nothing["count"] == 0 and nothing["cuisines_here"] == ["Chinese", "Desserts", "North Indian"]


def test_when_nothing_fits_it_names_the_one_limit_to_relax(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    too_fast = search(api_client_for_tests, user, query="paneer", max_eta_min=5)
    (suggestion,) = too_fast["closest_if_nothing_fits"]
    assert (suggestion["limit"], suggestion["asked_for"], suggestion["dish_id"]) == ("max_eta_min", "5", "d1")
    assert int(suggestion["closest"]) > 15
    closed = search(api_client_for_tests, user, query="noodles")
    assert closed["closest_if_nothing_fits"][0]["closest"] == "opens at 18:00"


def test_unsafe_dishes_are_counted_but_never_suggested(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests, allergens=["dairy"])
    found = search(api_client_for_tests, user, query="paneer")
    assert found["count"] == 0 and found["hidden_because_unsafe"] == 1 and found["why_hidden"] == ["contains dairy"]
    assert found["closest_if_nothing_fits"] == [] and "Paneer Tikka" not in str(found)


def test_sorting_also_decides_the_best_picks(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    assert search(api_client_for_tests, user, sort_by="price")["best_picks"][0]["dish_id"] in {"d2", "d11"}
    fastest = search(api_client_for_tests, user, sort_by="eta")
    etas = [restaurant["top_dishes"][0]["eta_min"] for restaurant in fastest["results"]]
    assert etas == sorted(etas)


def test_a_diet_or_a_meal_sent_as_cuisine_still_finds_food(api_client_for_tests):
    """Real Gemini searched cuisine="Jain", found nothing, and told a Jain user that we have no Jain food."""
    user = create_test_user_and_return_auth_headers(api_client_for_tests, diet="veg")
    jain = search(api_client_for_tests, user, cuisine="Jain")
    assert jain["count"] and all(dish["is_jain"] for one in jain["results"] for dish in one["top_dishes"])
    assert search(api_client_for_tests, user, cuisine="dinner")["count"]
    assert search(api_client_for_tests, user, cuisine="Thai")["count"] == 0


def test_a_dish_that_is_only_unsafe_is_not_called_missing(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests, diet="nonveg", allergens=["egg"])
    found = search(api_client_for_tests, user, query="egg curry")
    assert found["hidden_because_unsafe"] and "egg" not in found["words_without_a_match"]
