from tests.conftest import create_test_user_and_return_auth_headers


def add_dish_through_the_api(api_client, auth_headers, dish_id, quantity=1, **extra_fields):
    return api_client.post(
        "/api/cart/items", headers=auth_headers, json={"dish_id": dish_id, "quantity": quantity, **extra_fields}
    )


def test_adding_dishes_builds_the_correct_bill(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    cart = add_dish_through_the_api(api_client_for_tests, any_user, "d1", 2).json()
    assert cart["restaurant_name"] == "Spice Route"
    assert cart["subtotal"] == 520
    assert cart["gst"] == 26  # 5% of 520
    assert cart["total"] == cart["subtotal"] + cart["delivery_fee"] + cart["gst"]
    assert cart["eta_min"] > 15
    cart = add_dish_through_the_api(api_client_for_tests, any_user, "d1", 1).json()
    assert cart["items"][0]["quantity"] == 3  # adding again increases the same line


def test_guardrails_refuse_every_unsafe_dish(api_client_for_tests):
    veg_peanut_allergic = create_test_user_and_return_auth_headers(api_client_for_tests, diet="veg", allergens=["peanuts"])
    for unsafe_dish_id in ("d3", "d5", "d6", "d2"):  # chicken, egg, mislabelled wrap, unlabelled peanuts
        refusal = add_dish_through_the_api(api_client_for_tests, veg_peanut_allergic, unsafe_dish_id)
        assert refusal.status_code == 422, unsafe_dish_id
        assert refusal.json()["error"]["code"] == "blocked_by_guardrail"
    assert api_client_for_tests.get("/api/cart", headers=veg_peanut_allergic).json()["item_count"] == 0


def test_allergen_mentioned_only_in_this_request_is_respected(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    assert add_dish_through_the_api(api_client_for_tests, any_user, "d1", avoid_allergens=["milk"]).status_code == 422


def test_closed_and_out_of_range_restaurants_cannot_take_orders(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    closed_refusal = add_dish_through_the_api(api_client_for_tests, any_user, "d8")
    assert closed_refusal.status_code == 409 and closed_refusal.json()["error"]["code"] == "restaurant_closed"
    far_refusal = add_dish_through_the_api(api_client_for_tests, any_user, "d9")
    assert far_refusal.status_code == 409 and far_refusal.json()["error"]["code"] == "out_of_range"


def test_cart_holds_one_restaurant_unless_told_to_replace(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    add_dish_through_the_api(api_client_for_tests, any_user, "d1")
    clash = add_dish_through_the_api(api_client_for_tests, any_user, "d11")
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "cart_has_other_restaurant"
    replaced_cart = add_dish_through_the_api(api_client_for_tests, any_user, "d11", replace_cart=True).json()
    assert replaced_cart["restaurant_name"] == "Sweet Tooth"
    assert [line["dish_id"] for line in replaced_cart["items"]] == ["d11"]


def test_change_quantity_remove_one_dish_and_empty_cart(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    add_dish_through_the_api(api_client_for_tests, any_user, "d1")
    add_dish_through_the_api(api_client_for_tests, any_user, "d4")
    cart = api_client_for_tests.patch("/api/cart/items/d1", headers=any_user, json={"quantity": 2}).json()
    assert {line["dish_id"]: line["quantity"] for line in cart["items"]} == {"d1": 2, "d4": 1}
    cart = api_client_for_tests.delete("/api/cart/items/d4", headers=any_user).json()
    assert [line["dish_id"] for line in cart["items"]] == ["d1"]
    assert api_client_for_tests.patch("/api/cart/items/zzz", headers=any_user, json={"quantity": 1}).status_code == 404
    cart = api_client_for_tests.delete("/api/cart", headers=any_user).json()
    assert cart["item_count"] == 0 and cart["restaurant_id"] is None


def test_over_budget_flag_and_twenty_portion_limit(api_client_for_tests):
    user_with_500_budget = create_test_user_and_return_auth_headers(api_client_for_tests, budget=500)
    assert add_dish_through_the_api(api_client_for_tests, user_with_500_budget, "d7").json()["over_budget"] is True
    assert add_dish_through_the_api(api_client_for_tests, user_with_500_budget, "d1", 20).status_code == 200
    assert add_dish_through_the_api(api_client_for_tests, user_with_500_budget, "d1", 1).status_code == 422


def test_profile_change_flags_dishes_already_in_the_cart(api_client_for_tests):
    any_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    add_dish_through_the_api(api_client_for_tests, any_user, "d1")
    api_client_for_tests.put("/api/me/profile", headers=any_user, json={"allergens": ["dairy"]})
    cart = api_client_for_tests.get("/api/cart", headers=any_user).json()
    assert cart["items"][0]["safe_for_you"] is False
    assert cart["issues"]
    asking_for_more = api_client_for_tests.patch("/api/cart/items/d1", headers=any_user, json={"quantity": 3})
    assert asking_for_more.status_code == 422
