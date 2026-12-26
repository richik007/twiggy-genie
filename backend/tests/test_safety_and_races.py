"""Regression tests: every test here is a real bug that existed once. (Found on the official dataset and on Postgres.)"""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.database import create_database_session
from app.dataset_loader import build_restaurant_and_dish_rows_from_raw_data
from app.guardrails import (
    convert_allergen_words_into_standard_names_so_synonyms_match,
    decide_if_user_can_safely_eat_this_dish,
    find_allergens_we_have_no_way_to_check,
)
from app.models import DishTable, OrderTable
from app.order_lifecycle import STATUSES_AN_ORDER_CAN_MOVE_TO, bring_order_status_up_to_date, move_order_to_status
from tests.conftest import SMALL_TEST_DISHES, create_test_user_and_return_auth_headers
from tests.test_orders import make_user_with_dishes_in_cart, preview_then_place
from tests.test_shopping_cart import add_dish_through_the_api

# ---------- allergies ----------


@pytest.mark.parametrize(
    ("what_the_user_typed", "standard_names"),
    [
        ("no peanuts", {"peanut"}),
        ("Groundnut allergy", {"peanut"}),
        ("allergic to nuts", {"peanut", "tree_nut"}),
        ("tree nuts", {"tree_nut"}),
        ("tree nut allergy", {"tree_nut"}),
        ("seafood", {"fish", "shellfish"}),
        ("jhinga", {"shellfish"}),
        ("milk products", {"dairy"}),
        ("peanut butter", {"peanut"}),
        ("coconut", {"coconut"}),
        ("no kiwis", {"kiwi"}),
        ("tomatoes", {"tomato"}),
        ("none", set()),
        ("no allergies", set()),
    ],
)
def test_allergies_are_understood_however_people_write_them(what_the_user_typed, standard_names):
    assert convert_allergen_words_into_standard_names_so_synonyms_match([what_the_user_typed]) == standard_names


def make_dish(name: str, allergens: list[str], diet_type: str = "veg") -> DishTable:
    return DishTable(name=name, description="", diet_type=diet_type, is_jain=False, allergens=allergens)


def test_usual_ingredients_block_a_dish_whose_label_forgets_them():
    rogan_josh = make_dish("Rogan Josh (Large)", [], "nonveg")  # exactly how the official dataset labels it
    decision = decide_if_user_can_safely_eat_this_dish(rogan_josh, "nonveg", {"dairy"})
    assert not decision.is_allowed and "usually made with yogurt" in decision.reasons_it_is_blocked[0]
    assert decision.evidence == [{"rule": "allergen", "allergen": "dairy", "found_in": "usual recipe", "ingredient": "yogurt"}]
    assert decide_if_user_can_safely_eat_this_dish(rogan_josh, "nonveg", {"peanut"}).is_allowed


def test_a_missing_label_is_not_proof_of_safety():
    dish_without_label = {key: value for key, value in SMALL_TEST_DISHES[3].items() if key != "allergens"}
    dish_with_empty_label = {**dish_without_label, "id": "other", "allergens": []}
    restaurants = [{"id": "r1", "name": "Spice Route", "city": "Pune"}]
    _restaurants, dishes, _report = build_restaurant_and_dish_rows_from_raw_data(
        restaurants, [dish_without_label, dish_with_empty_label]
    )
    unknown, empty = dishes
    assert not decide_if_user_can_safely_eat_this_dish(unknown, "veg", {"soy"}).is_allowed
    assert decide_if_user_can_safely_eat_this_dish(unknown, "veg", set()).is_allowed  # no allergies, nothing to fear
    assert decide_if_user_can_safely_eat_this_dish(empty, "veg", {"soy"}).is_allowed


def test_an_allergy_nobody_labels_needs_a_second_yes(api_client_for_tests):
    assert find_allergens_we_have_no_way_to_check({"kiwi", "peanut"}) == ["kiwi"]
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)], allergens=["kiwi"])
    preview, without_second_yes = preview_then_place(api_client_for_tests, buyer)
    assert preview["needs_second_confirmation"] is True and "kiwi" in preview["second_confirmation_reasons"][0]
    assert without_second_yes.json()["error"]["code"] == "second_confirmation_required"


def test_an_allergy_mentioned_once_is_remembered_until_the_cart_is_empty(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    cart = add_dish_through_the_api(api_client_for_tests, user, "d1", avoid_allergens=["no peanuts"]).json()
    assert cart["also_avoiding"] == ["peanut"]
    forgot_to_repeat_it = add_dish_through_the_api(api_client_for_tests, user, "d2")  # Masala Peanut Chaat
    assert forgot_to_repeat_it.status_code == 422
    api_client_for_tests.patch("/api/cart/items/d1", headers=user, json={"quantity": 0})
    assert add_dish_through_the_api(api_client_for_tests, user, "d2").status_code == 200


def test_every_decision_is_recorded_with_its_proof_and_only_for_its_owner(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests, allergens=["peanut"])
    stranger = create_test_user_and_return_auth_headers(api_client_for_tests)
    add_dish_through_the_api(api_client_for_tests, user, "d1")
    add_dish_through_the_api(api_client_for_tests, user, "d2")
    blocked, allowed = api_client_for_tests.get("/api/me/safety-decisions", headers=user).json()
    assert blocked["was_allowed"] is False and allowed["was_allowed"] is True
    assert blocked["evidence"] == [{"rule": "allergen", "allergen": "peanut", "found_in": "dish text", "word": "Peanut"}]
    assert api_client_for_tests.get("/api/me/safety-decisions", headers=stranger).json() == []


# ---------- one confirmation, one cart, one order ----------


def send_at_the_same_time(function, inputs: list) -> list:
    with ThreadPoolExecutor(len(inputs)) as thread_pool:
        return list(thread_pool.map(function, inputs))


def test_two_previews_of_one_cart_approved_together_make_one_order(api_client_for_tests):
    for _try in range(5):  # races don't happen every time
        buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
        ids = [api_client_for_tests.post("/api/orders/preview", headers=buyer).json()["confirmation_id"] for _preview in range(4)]
        answers = send_at_the_same_time(
            lambda one_id, buyer=buyer: api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": one_id}),
            ids,
        )
        assert sorted(answer.status_code for answer in answers) == [201, 409, 409, 409]
        assert api_client_for_tests.get("/api/orders", headers=buyer).json()["count"] == 1


def test_the_same_confirmation_sent_together_returns_the_same_order(api_client_for_tests):
    for _try in range(5):
        buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
        one_id = api_client_for_tests.post("/api/orders/preview", headers=buyer).json()["confirmation_id"]
        answers = send_at_the_same_time(
            lambda same_id, buyer=buyer: api_client_for_tests.post(
                "/api/orders", headers=buyer, json={"confirmation_id": same_id}
            ),
            [one_id] * 4,
        )
        assert [answer.status_code for answer in answers] == [201] * 4
        assert len({answer.json()["order_id"] for answer in answers}) == 1
        assert sum(answer.json()["already_placed"] for answer in answers) == 3


def test_a_refused_order_leaves_its_confirmation_usable(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    preview, refused = preview_then_place(api_client_for_tests, buyer, expected_total=1)
    assert refused.status_code == 409
    second_try = api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": preview["confirmation_id"]})
    assert second_try.status_code == 201 and second_try.json()["already_placed"] is False


def test_dishes_added_at_the_same_time_all_land_in_the_cart(api_client_for_tests):
    user = create_test_user_and_return_auth_headers(api_client_for_tests)
    answers = send_at_the_same_time(
        lambda dish_id: add_dish_through_the_api(api_client_for_tests, user, dish_id), ["d1", "d4", "d1"]
    )
    assert [answer.status_code for answer in answers] == [200, 200, 200]
    cart = api_client_for_tests.get("/api/cart", headers=user).json()
    assert {line["dish_id"]: line["quantity"] for line in cart["items"]} == {"d1": 2, "d4": 1}


def test_a_new_address_after_the_preview_needs_a_new_preview(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    old_id = api_client_for_tests.post("/api/orders/preview", headers=buyer).json()["confirmation_id"]
    api_client_for_tests.put("/api/me/profile", headers=buyer, json={"address": "Somewhere else"})
    refused = api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": old_id})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "cart_changed_since_preview"


# ---------- order status rules ----------


def test_a_slow_status_check_cannot_bring_a_cancelled_order_back(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    _preview, placed = preview_then_place(api_client_for_tests, buyer)
    order_id = placed.json()["order_id"]
    with create_database_session() as slow_session:
        order = slow_session.get(OrderTable, order_id)  # reads PLACED...
        api_client_for_tests.post(f"/api/orders/{order_id}/cancel", headers=buyer)  # ...then the user cancels...
        bring_order_status_up_to_date(slow_session, order, order.placed_at + timedelta(minutes=2))  # ...then it writes
        assert order.status == "CANCELLED"
    timeline = api_client_for_tests.get(f"/api/orders/{order_id}", headers=buyer).json()["timeline"]
    assert [event["status"] for event in timeline] == ["PLACED", "CANCELLED"]


def test_statuses_can_only_move_along_the_rule_book(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    _preview, placed = preview_then_place(api_client_for_tests, buyer)
    with create_database_session() as database_session:
        order = database_session.get(OrderTable, placed.json()["order_id"])
        for impossible_status in set(STATUSES_AN_ORDER_CAN_MOVE_TO) - {"ACCEPTED", "CANCELLED"}:
            with pytest.raises(ValueError, match="can't go from PLACED"):
                move_order_to_status(database_session, order, impossible_status, order.placed_at)


# ---------- login ----------


def test_guessing_passwords_gets_blocked_for_a_while(api_client_for_tests, fake_clock_for_tests):
    account = {"email": "owner@example.com", "password": "correct horse"}
    api_client_for_tests.post("/api/auth/signup", json=account)
    guess = {**account, "password": "wrong"}
    statuses = [api_client_for_tests.post("/api/auth/login", json=guess).status_code for _guess in range(11)]
    assert statuses == [401] * 10 + [429]
    assert api_client_for_tests.post("/api/auth/login", json=account).status_code == 429
    fake_clock_for_tests.move_forward_by_minutes(16)
    assert api_client_for_tests.post("/api/auth/login", json=account).status_code == 200
