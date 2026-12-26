from app.database import create_database_session
from app.dataset_loader import build_restaurant_and_dish_rows_from_raw_data, replace_all_restaurants_and_dishes_in_database
from app.models import RestaurantTable
from tests.conftest import SMALL_TEST_DISHES, SMALL_TEST_RESTAURANTS, create_test_user_and_return_auth_headers


def make_user_with_dishes_in_cart(api_client, dishes_and_quantities, **profile_overrides) -> dict:
    profile = {"budget": 5000, **profile_overrides}  # a big budget, so only the ₹2,000 rule is in play
    auth_headers = create_test_user_and_return_auth_headers(api_client, **profile)
    for dish_id, quantity in dishes_and_quantities:
        added = api_client.post("/api/cart/items", headers=auth_headers, json={"dish_id": dish_id, "quantity": quantity})
        assert added.status_code == 200, added.text
    return auth_headers


def preview_then_place(api_client, auth_headers, **place_fields):
    preview = api_client.post("/api/orders/preview", headers=auth_headers).json()
    placed = api_client.post(
        "/api/orders", headers=auth_headers, json={"confirmation_id": preview["confirmation_id"], **place_fields}
    )
    return preview, placed


def test_preview_then_place_creates_the_order_and_empties_the_cart(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1), ("d4", 2)])
    preview = api_client_for_tests.post("/api/orders/preview", headers=buyer).json()
    assert preview["confirmation_id"].startswith("cnf_")
    assert preview["needs_second_confirmation"] is False
    assert preview["cart"]["total"] == preview["cart"]["subtotal"] + preview["cart"]["delivery_fee"] + preview["cart"]["gst"]
    placed = api_client_for_tests.post(
        "/api/orders",
        headers=buyer,
        json={"confirmation_id": preview["confirmation_id"], "expected_total": preview["cart"]["total"]},
    )
    assert placed.status_code == 201, placed.text
    order = placed.json()
    assert order["status"] == "PLACED" and order["total"] == preview["cart"]["total"]
    assert {(line["dish_id"], line["quantity"]) for line in order["items"]} == {("d1", 1), ("d4", 2)}
    assert [event["status"] for event in order["timeline"]] == ["PLACED"]
    assert api_client_for_tests.get("/api/cart", headers=buyer).json()["item_count"] == 0


def test_place_order_without_a_real_confirmation_id_is_refused(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    made_up = api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": "cnf_made_up"})
    assert made_up.status_code == 404 and made_up.json()["error"]["code"] == "confirmation_not_found"
    missing = api_client_for_tests.post("/api/orders", headers=buyer, json={})
    assert missing.status_code == 422


def test_someone_elses_confirmation_id_does_not_work(api_client_for_tests):
    owner = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    stranger = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    owners_id = api_client_for_tests.post("/api/orders/preview", headers=owner).json()["confirmation_id"]
    stolen_attempt = api_client_for_tests.post("/api/orders", headers=stranger, json={"confirmation_id": owners_id})
    assert stolen_attempt.status_code == 404


def test_using_a_confirmation_twice_never_makes_two_orders(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    preview, first_try = preview_then_place(api_client_for_tests, buyer)
    retry = api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": preview["confirmation_id"]})
    assert retry.status_code == 201
    assert retry.json()["already_placed"] is True and retry.json()["order_id"] == first_try.json()["order_id"]
    assert api_client_for_tests.get("/api/orders", headers=buyer).json()["count"] == 1


def test_confirmation_expires_after_ten_minutes(api_client_for_tests, fake_clock_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    confirmation_id = api_client_for_tests.post("/api/orders/preview", headers=buyer).json()["confirmation_id"]
    fake_clock_for_tests.move_forward_by_minutes(11)
    too_late = api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": confirmation_id})
    assert too_late.status_code == 409 and too_late.json()["error"]["code"] == "confirmation_expired"


def test_changing_the_cart_after_preview_needs_a_new_preview(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    old_id = api_client_for_tests.post("/api/orders/preview", headers=buyer).json()["confirmation_id"]
    api_client_for_tests.patch("/api/cart/items/d1", headers=buyer, json={"quantity": 2})  # "make it two"
    stale = api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": old_id})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "cart_changed_since_preview"
    _new_preview, placed = preview_then_place(api_client_for_tests, buyer)
    assert placed.status_code == 201 and placed.json()["items"][0]["quantity"] == 2


def test_wrong_expected_total_is_refused(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    _preview, placed = preview_then_place(api_client_for_tests, buyer, expected_total=1)
    assert placed.status_code == 409 and placed.json()["error"]["code"] == "total_mismatch"


def test_orders_above_2000_rupees_need_a_second_yes(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d7", 1)])  # Royal Thali, ₹2,200
    preview, without_second_yes = preview_then_place(api_client_for_tests, buyer)
    assert preview["needs_second_confirmation"] is True
    assert any("above ₹2000" in reason for reason in preview["second_confirmation_reasons"])
    assert without_second_yes.status_code == 409
    assert without_second_yes.json()["error"]["code"] == "second_confirmation_required"
    with_second_yes = api_client_for_tests.post(
        "/api/orders", headers=buyer, json={"confirmation_id": preview["confirmation_id"], "user_confirmed_high_amount": True}
    )
    assert with_second_yes.status_code == 201


def test_orders_above_the_profile_budget_need_a_second_yes(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 2)], budget=300)  # about ₹570 > ₹300
    preview, without_second_yes = preview_then_place(api_client_for_tests, buyer)
    assert preview["needs_second_confirmation"] is True
    assert any("budget of ₹300" in reason for reason in preview["second_confirmation_reasons"])
    assert without_second_yes.json()["error"]["code"] == "second_confirmation_required"


def test_empty_or_unsafe_carts_cannot_be_previewed(api_client_for_tests):
    empty_cart_user = create_test_user_and_return_auth_headers(api_client_for_tests)
    empty = api_client_for_tests.post("/api/orders/preview", headers=empty_cart_user)
    assert empty.status_code == 409 and empty.json()["error"]["code"] == "cart_empty"
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    api_client_for_tests.put("/api/me/profile", headers=buyer, json={"allergens": ["dairy"]})  # paneer is now unsafe
    unsafe = api_client_for_tests.post("/api/orders/preview", headers=buyer)
    assert unsafe.status_code == 409 and unsafe.json()["error"]["code"] == "cart_has_problems"


def test_restaurant_closing_after_preview_blocks_the_order(api_client_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    confirmation_id = api_client_for_tests.post("/api/orders/preview", headers=buyer).json()["confirmation_id"]
    with create_database_session() as database_session:
        database_session.get(RestaurantTable, "r1").is_open = False
        database_session.commit()
    closed = api_client_for_tests.post("/api/orders", headers=buyer, json={"confirmation_id": confirmation_id})
    assert closed.status_code == 409 and closed.json()["error"]["code"] == "cart_has_problems"


def test_simulator_moves_the_order_through_every_status(api_client_for_tests, fake_clock_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])  # paneer tikka: 15 min prep
    _preview, placed = preview_then_place(api_client_for_tests, buyer)
    order_id = placed.json()["order_id"]
    eta_minutes = placed.json()["eta_min"]

    def status_now():
        return api_client_for_tests.get(f"/api/orders/{order_id}", headers=buyer).json()

    assert status_now()["status"] == "PLACED"
    fake_clock_for_tests.move_forward_by_minutes(1)
    assert status_now()["status"] == "ACCEPTED"
    fake_clock_for_tests.move_forward_by_minutes(1)
    assert status_now()["status"] == "PREPARING"
    fake_clock_for_tests.move_forward_by_minutes(13)  # 15 minutes after placing: food leaves the kitchen
    assert status_now()["status"] == "OUT_FOR_DELIVERY"
    fake_clock_for_tests.move_forward_by_minutes(eta_minutes - 15)  # exactly the promised ETA
    delivered = status_now()
    assert delivered["status"] == "DELIVERED" and delivered["minutes_until_delivery"] is None
    assert [event["status"] for event in delivered["timeline"]] == [
        "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"
    ]  # fmt: skip


def test_checking_late_still_gives_the_true_timeline(api_client_for_tests, fake_clock_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    _preview, placed = preview_then_place(api_client_for_tests, buyer)
    fake_clock_for_tests.move_forward_by_minutes(120)  # nobody looked for two hours
    order = api_client_for_tests.get(f"/api/orders/{placed.json()['order_id']}", headers=buyer).json()
    accepted_event = next(event for event in order["timeline"] if event["status"] == "ACCEPTED")
    placed_event = order["timeline"][0]
    assert order["status"] == "DELIVERED" and len(order["timeline"]) == 5
    assert accepted_event["at"] > placed_event["at"]  # recorded at its scheduled time, not at "now"


def test_cancel_works_only_before_cooking_starts(api_client_for_tests, fake_clock_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    _preview, first_order = preview_then_place(api_client_for_tests, buyer)
    cancelled = api_client_for_tests.post(
        f"/api/orders/{first_order.json()['order_id']}/cancel", headers=buyer, json={"reason": "changed my mind"}
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED" and cancelled.json()["cancel_reason"] == "changed my mind"
    fake_clock_for_tests.move_forward_by_minutes(60)
    assert (
        api_client_for_tests.get(f"/api/orders/{first_order.json()['order_id']}", headers=buyer).json()["status"] == "CANCELLED"
    )

    api_client_for_tests.post("/api/cart/items", headers=buyer, json={"dish_id": "d1"})
    _preview, second_order = preview_then_place(api_client_for_tests, buyer)
    fake_clock_for_tests.move_forward_by_minutes(3)  # now PREPARING
    too_late = api_client_for_tests.post(f"/api/orders/{second_order.json()['order_id']}/cancel", headers=buyer)
    assert too_late.status_code == 409 and too_late.json()["error"]["code"] == "cannot_cancel_now"


def test_users_cannot_see_or_cancel_each_others_orders(api_client_for_tests):
    owner = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    stranger = create_test_user_and_return_auth_headers(api_client_for_tests)
    _preview, placed = preview_then_place(api_client_for_tests, owner)
    order_id = placed.json()["order_id"]
    assert api_client_for_tests.get(f"/api/orders/{order_id}", headers=stranger).status_code == 404
    assert api_client_for_tests.post(f"/api/orders/{order_id}/cancel", headers=stranger).status_code == 404
    assert api_client_for_tests.get("/api/orders", headers=stranger).json()["count"] == 0


def test_order_history_is_newest_first_and_survives_a_data_reload(api_client_for_tests, fake_clock_for_tests):
    buyer = make_user_with_dishes_in_cart(api_client_for_tests, [("d1", 1)])
    preview_then_place(api_client_for_tests, buyer)
    fake_clock_for_tests.move_forward_by_minutes(5)
    api_client_for_tests.post("/api/cart/items", headers=buyer, json={"dish_id": "d4"})
    preview_then_place(api_client_for_tests, buyer)
    restaurants, dishes, _report = build_restaurant_and_dish_rows_from_raw_data(SMALL_TEST_RESTAURANTS, SMALL_TEST_DISHES)
    with create_database_session() as database_session:
        replace_all_restaurants_and_dishes_in_database(database_session, restaurants, dishes)
    history = api_client_for_tests.get("/api/orders", headers=buyer).json()
    assert history["count"] == 2
    assert [order["items"][0]["dish_id"] for order in history["orders"]] == ["d4", "d1"]
