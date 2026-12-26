"""Previewing, placing, tracking and cancelling orders.

The confirmation id is the heart of this file. preview_order() shows the user exactly what they'll pay and
hands out a one-time confirmation id. place_order() refuses to do anything without one, and also refuses if
the id is unknown, belongs to someone else, has expired, or if the cart, its price or the address changed after the
preview. So no order is ever placed for an amount or a cart the user wasn't shown. Because these checks are
code, no prompt or injected text can skip them.

The id is also the idempotency key: sending the same one again returns the same order instead of making a second one.
"""

import hashlib
import json
import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app import clock
from app.errors import BusinessRuleBrokenError
from app.geo import calculate_rider_travel_minutes_for_this_distance
from app.guardrails import find_allergens_we_have_no_way_to_check
from app.models import (
    CartTable,
    DishTable,
    OrderConfirmationTable,
    OrderItemTable,
    OrderStatusEventTable,
    OrderTable,
    UserAccountTable,
)
from app.order_lifecycle import (
    STATUS_CANCELLED,
    STATUS_PLACED,
    STATUSES_THAT_ARE_FINISHED,
    bring_order_status_up_to_date,
    check_if_order_can_still_be_cancelled,
    find_next_status_after,
    find_when_order_should_be_delivered,
    move_order_to_status,
)
from app.schemas import (
    CancelOrderRequestBody,
    CartWithBillResponse,
    FavouriteDishResponse,
    OneLineInOrderResponse,
    OneStatusChangeResponse,
    OrderDetailsResponse,
    OrderHistoryResponse,
    OrderPreviewResponse,
    PlaceOrderRequestBody,
    ProfileForAssistantsResponse,
)
from app.services.shopping_cart import (
    build_cart_summary_with_bill_and_safety_status,
    empty_the_cart,
    get_users_cart_or_create_an_empty_one,
    list_every_allergen_this_cart_must_avoid,
    remember_allergens_mentioned_in_chat,
)
from app.settings import app_settings

PREFIX_THAT_MAKES_CONFIRMATION_IDS_EASY_TO_RECOGNISE = "cnf_"
INSTRUCTIONS_FOR_THE_ASSISTANT_AFTER_A_PREVIEW = (
    "Show the user this cart, the total and the delivery address, and ask them to confirm. Call place_order with "
    "this confirmation_id only after they clearly say yes. If anything in the cart changes, call preview_order again."
)
EXTRA_INSTRUCTIONS_WHEN_A_SECOND_YES_IS_NEEDED = (
    " This order needs a second confirmation: tell the user the exact total and every reason, ask again, and set "
    "user_confirmed_high_amount=true only if they say yes a second time."
)


def make_fingerprint_of_what_the_user_was_shown(cart_summary: CartWithBillResponse, delivery_address: str) -> str:
    """A SHA-256 of the restaurant, every dish with quantity and price, the total and the delivery address."""
    what_the_user_saw = {
        "restaurant_id": cart_summary.restaurant_id,
        "lines": sorted((line.dish_id, line.quantity, line.unit_price) for line in cart_summary.items),
        "total": cart_summary.total,
        "delivery_address": delivery_address,
    }
    return hashlib.sha256(json.dumps(what_the_user_saw, sort_keys=True).encode()).hexdigest()


def refuse_if_cart_cannot_be_ordered_right_now(cart_summary: CartWithBillResponse) -> None:
    if not cart_summary.items:
        raise BusinessRuleBrokenError("cart_empty", "The cart is empty. Add dishes before ordering.", 409)
    if cart_summary.issues:
        raise BusinessRuleBrokenError(
            "cart_has_problems",
            "The cart can't be ordered yet: " + "; ".join(cart_summary.issues) + ".",
            409,
            {"issues": cart_summary.issues},
        )


def list_reasons_this_order_needs_a_second_yes(user: UserAccountTable, users_cart: CartTable, order_total: int) -> list[str]:
    reasons_for_second_yes = []
    high_value_limit = app_settings.order_total_in_rupees_that_needs_a_second_yes
    if order_total > high_value_limit:
        reasons_for_second_yes.append(f"the total ₹{order_total} is above ₹{high_value_limit}")
    if order_total > user.default_budget:
        reasons_for_second_yes.append(f"the total ₹{order_total} is above your budget of ₹{user.default_budget}")
    allergens_we_cannot_check = find_allergens_we_have_no_way_to_check(list_every_allergen_this_cart_must_avoid(user, users_cart))
    if allergens_we_cannot_check:
        readable_names = " or ".join(name.replace("_", " ") for name in allergens_we_cannot_check)
        reasons_for_second_yes.append(f"restaurants don't label dishes for {readable_names}, so Twiggy can't check for it")
    return reasons_for_second_yes


def describe_where_the_order_will_be_delivered(user: UserAccountTable) -> str:
    if user.address:
        return user.address
    return f"{user.city.title() or 'Unknown city'} (no street address saved in the profile)"


def preview_order_and_issue_a_confirmation_id(
    database_session: Session, user: UserAccountTable, allergens_mentioned_in_chat: list[str] | None = None
) -> OrderPreviewResponse:
    if allergens_mentioned_in_chat:
        remember_allergens_mentioned_in_chat(database_session, user, allergens_mentioned_in_chat)
    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    cart_summary = build_cart_summary_with_bill_and_safety_status(database_session, user, users_cart)
    refuse_if_cart_cannot_be_ordered_right_now(cart_summary)

    current_time = clock.get_current_time_in_utc()
    reasons_for_second_yes = list_reasons_this_order_needs_a_second_yes(user, users_cart, cart_summary.total)
    delivery_address = describe_where_the_order_will_be_delivered(user)
    new_confirmation = OrderConfirmationTable(
        id=PREFIX_THAT_MAKES_CONFIRMATION_IDS_EASY_TO_RECOGNISE + secrets.token_urlsafe(16),
        user_id=user.id,
        cart_fingerprint=make_fingerprint_of_what_the_user_was_shown(cart_summary, delivery_address),
        total=cart_summary.total,
        needs_second_yes=bool(reasons_for_second_yes),
        created_at=current_time,
        expires_at=current_time + timedelta(minutes=app_settings.minutes_before_order_confirmation_expires),
    )
    database_session.add(new_confirmation)
    database_session.commit()

    what_to_do_next = INSTRUCTIONS_FOR_THE_ASSISTANT_AFTER_A_PREVIEW
    if reasons_for_second_yes:
        what_to_do_next += EXTRA_INSTRUCTIONS_WHEN_A_SECOND_YES_IS_NEEDED
    return OrderPreviewResponse(
        confirmation_id=new_confirmation.id,
        expires_at=new_confirmation.expires_at,
        expires_in_seconds=app_settings.minutes_before_order_confirmation_expires * 60,
        cart=cart_summary,
        delivery_address=delivery_address,
        needs_second_confirmation=bool(reasons_for_second_yes),
        second_confirmation_reasons=reasons_for_second_yes,
        what_to_do_next=what_to_do_next,
    )


def place_order_only_with_a_valid_confirmation_id(
    database_session: Session, user: UserAccountTable, place_request: PlaceOrderRequestBody
) -> OrderDetailsResponse:
    current_time = clock.get_current_time_in_utc()
    confirmation = database_session.get(OrderConfirmationTable, place_request.confirmation_id)
    if confirmation is None or confirmation.user_id != user.id:
        raise BusinessRuleBrokenError(
            "confirmation_not_found", "Unknown confirmation id. Call preview_order and show the user the cart first.", 404
        )
    if confirmation.used_at is not None:
        return return_the_order_this_confirmation_already_made(database_session, confirmation, current_time)
    if confirmation.expires_at <= current_time:
        raise BusinessRuleBrokenError(
            "confirmation_expired", "This confirmation expired. Call preview_order again and re-confirm with the user.", 409
        )

    # Claim the confirmation in ONE database statement: "mark it used, but only if nobody has yet". If two place_order
    # calls race, exactly one changes a row. The other waits, gets 0 and returns the winner's order. Nothing is saved until
    # the commit at the end, so when a check below refuses the order, the confirmation is free again.
    rows_claimed = database_session.execute(
        update(OrderConfirmationTable)
        .where(OrderConfirmationTable.id == confirmation.id, OrderConfirmationTable.used_at.is_(None))
        .values(used_at=current_time)
    ).rowcount
    if rows_claimed != 1:
        database_session.rollback()
        return return_the_order_this_confirmation_already_made(database_session, confirmation, current_time)

    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    cart_summary = build_cart_summary_with_bill_and_safety_status(database_session, user, users_cart)
    refuse_if_cart_cannot_be_ordered_right_now(cart_summary)  # e.g. the restaurant closed since the preview
    delivery_address = describe_where_the_order_will_be_delivered(user)
    if make_fingerprint_of_what_the_user_was_shown(cart_summary, delivery_address) != confirmation.cart_fingerprint:
        raise build_error_for_a_cart_that_changed_since_the_preview()
    if place_request.expected_total is not None and place_request.expected_total != cart_summary.total:
        raise BusinessRuleBrokenError(
            "total_mismatch",
            f"The total is ₹{cart_summary.total}, not ₹{place_request.expected_total}. Show the user the real total.",
            409,
            {"actual_total": cart_summary.total},
        )
    reasons_for_second_yes = list_reasons_this_order_needs_a_second_yes(user, users_cart, cart_summary.total)
    if (reasons_for_second_yes or confirmation.needs_second_yes) and not place_request.user_confirmed_high_amount:
        raise BusinessRuleBrokenError(
            "second_confirmation_required",
            f"Ask the user again about ₹{cart_summary.total}: {'; '.join(reasons_for_second_yes)}. "
            "Then call place_order with user_confirmed_high_amount=true only if they say yes.",
            409,
            {"total": cart_summary.total, "reasons": reasons_for_second_yes},
        )

    restaurant = users_cart.restaurant_this_cart_orders_from
    slowest_dish_prep_minutes = max(line.dish_in_this_line.prep_time_min for line in users_cart.dishes_in_cart)
    new_order = OrderTable(
        user_id=user.id,
        confirmation_id=confirmation.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        status=STATUS_PLACED,
        subtotal=cart_summary.subtotal,
        delivery_fee=cart_summary.delivery_fee,
        gst=cart_summary.gst,
        total=cart_summary.total,
        distance_km=cart_summary.distance_km,
        prep_minutes=slowest_dish_prep_minutes,
        travel_minutes=calculate_rider_travel_minutes_for_this_distance(cart_summary.distance_km),
        eta_min=cart_summary.eta_min,
        delivery_address=delivery_address,
        placed_at=current_time,
        dishes_ordered=[
            OrderItemTable(dish_id=line.dish_id, name=line.name, unit_price=line.unit_price, quantity=line.quantity)
            for line in cart_summary.items
        ],
        status_history=[OrderStatusEventTable(status=STATUS_PLACED, happened_at=current_time)],
    )
    database_session.add(new_order)
    database_session.flush()  # gives new_order its id
    confirmation.order_id = new_order.id
    empty_the_cart(users_cart)
    try:
        database_session.commit()
    except StaleDataError as cart_was_changed_meanwhile:
        # Two previews of one cart approved at the same moment, or a dish added right now. Nothing of this order is saved.
        database_session.rollback()
        raise build_error_for_a_cart_that_changed_since_the_preview() from cart_was_changed_meanwhile
    return build_order_details_for_the_user(new_order, current_time)


def return_the_order_this_confirmation_already_made(
    database_session: Session, confirmation: OrderConfirmationTable, current_time
) -> OrderDetailsResponse:
    already_placed_order = database_session.get(OrderTable, confirmation.order_id) if confirmation.order_id else None
    if already_placed_order is None:
        raise BusinessRuleBrokenError("confirmation_already_used", "This confirmation id was already used.", 409)
    bring_order_status_up_to_date(database_session, already_placed_order, current_time)
    return build_order_details_for_the_user(already_placed_order, current_time, already_placed=True)


def build_error_for_a_cart_that_changed_since_the_preview() -> BusinessRuleBrokenError:
    return BusinessRuleBrokenError(
        "cart_changed_since_preview",
        "The cart, its prices or the address changed after the preview. Call preview_order again and show the user the new bill.",
        409,
    )


def find_users_own_order_or_404(database_session: Session, user: UserAccountTable, order_id: int) -> OrderTable:
    order = database_session.get(OrderTable, order_id)
    if order is None or order.user_id != user.id:
        # 404 (not 403) for other people's orders, so nobody can even learn that an order id exists
        raise BusinessRuleBrokenError("order_not_found", f"No order {order_id} for this user.", 404)
    return order


def track_order_with_its_latest_status(
    database_session: Session, user: UserAccountTable, order_id: int | None
) -> OrderDetailsResponse:
    if order_id is None:  # "where's my order?" means the latest one
        order_id = database_session.scalar(select(func.max(OrderTable.id)).where(OrderTable.user_id == user.id))
    if order_id is None:
        raise BusinessRuleBrokenError("no_orders_yet", "This user hasn't ordered anything yet.", 404)
    order = find_users_own_order_or_404(database_session, user, order_id)
    current_time = clock.get_current_time_in_utc()
    bring_order_status_up_to_date(database_session, order, current_time)
    return build_order_details_for_the_user(order, current_time)


def list_users_recent_orders_newest_first(
    database_session: Session, user: UserAccountTable, how_many_orders: int
) -> OrderHistoryResponse:
    recent_orders = database_session.scalars(
        select(OrderTable)
        .where(OrderTable.user_id == user.id)
        .order_by(OrderTable.placed_at.desc(), OrderTable.id.desc())
        .limit(how_many_orders)
    ).all()
    current_time = clock.get_current_time_in_utc()
    for order in recent_orders:
        bring_order_status_up_to_date(database_session, order, current_time)
    return OrderHistoryResponse(
        count=len(recent_orders),
        orders=[build_order_details_for_the_user(order, current_time) for order in recent_orders],
    )


def list_users_favourite_dishes(
    database_session: Session, user: UserAccountTable, how_many_dishes: int = 5
) -> list[FavouriteDishResponse]:
    """Most ordered first, for "my usual". The join with dishes leaves out what is no longer on the menu."""
    times_ordered = func.sum(OrderItemTable.quantity)
    favourite_rows = database_session.execute(
        select(DishTable.id, DishTable.name, OrderTable.restaurant_name, times_ordered)
        .join(OrderItemTable, OrderItemTable.dish_id == DishTable.id)
        .join(OrderTable, OrderItemTable.order_id == OrderTable.id)
        .where(OrderTable.user_id == user.id, OrderTable.status != STATUS_CANCELLED, DishTable.is_available)
        .group_by(DishTable.id, DishTable.name, OrderTable.restaurant_name)
        .order_by(times_ordered.desc(), DishTable.id)
        .limit(how_many_dishes)
    ).all()
    return [
        FavouriteDishResponse(dish_id=dish_id, name=name, restaurant_name=restaurant_name, times_ordered=count)
        for dish_id, name, restaurant_name, count in favourite_rows
    ]


def describe_user_for_an_assistant(database_session: Session, user: UserAccountTable) -> ProfileForAssistantsResponse:
    return ProfileForAssistantsResponse(
        name=user.name,
        city=user.city,
        delivery_address=describe_where_the_order_will_be_delivered(user),
        diet=user.diet,
        allergens=user.allergens,
        allergens_twiggy_cannot_check=find_allergens_we_have_no_way_to_check(set(user.allergens)),
        budget_per_order=user.default_budget,
        favourite_dishes=list_users_favourite_dishes(database_session, user),
    )


def cancel_order_if_cooking_has_not_started(
    database_session: Session, user: UserAccountTable, order_id: int, cancel_request: CancelOrderRequestBody
) -> OrderDetailsResponse:
    order = find_users_own_order_or_404(database_session, user, order_id)
    current_time = clock.get_current_time_in_utc()
    bring_order_status_up_to_date(database_session, order, current_time)  # judge it by where it REALLY is now
    if order.status == STATUS_CANCELLED:
        return build_order_details_for_the_user(order, current_time)  # cancelling twice changes nothing
    if not check_if_order_can_still_be_cancelled(order.status):
        raise BusinessRuleBrokenError(
            "cannot_cancel_now",
            f"Order {order.id} is {order.status}; it can only be cancelled before the restaurant starts cooking.",
            409,
            {"status": order.status},
        )
    was_cancelled = move_order_to_status(
        database_session,
        order,
        STATUS_CANCELLED,
        current_time,
        cancelled_at=current_time,
        cancel_reason=cancel_request.reason.strip(),
    )
    if not was_cancelled:  # its status changed in this very moment, so judge the new status instead
        return cancel_order_if_cooking_has_not_started(database_session, user, order_id, cancel_request)
    database_session.commit()
    return build_order_details_for_the_user(order, current_time)


def build_order_details_for_the_user(order: OrderTable, current_time, already_placed: bool = False) -> OrderDetailsResponse:
    estimated_delivery_time = find_when_order_should_be_delivered(order)
    if order.status in STATUSES_THAT_ARE_FINISHED:
        minutes_until_delivery = None
    else:
        real_seconds_left = (estimated_delivery_time - current_time).total_seconds()
        simulated_seconds_left = real_seconds_left * app_settings.simulated_minutes_per_real_minute
        minutes_until_delivery = max(0, round(simulated_seconds_left / 60))  # in the story's minutes, not the demo's
    return OrderDetailsResponse(
        order_id=order.id,
        status=order.status,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant_name,
        items=[
            OneLineInOrderResponse(
                dish_id=line.dish_id,
                name=line.name,
                quantity=line.quantity,
                unit_price=line.unit_price,
                line_total=line.unit_price * line.quantity,
            )
            for line in order.dishes_ordered
        ],
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        gst=order.gst,
        total=order.total,
        delivery_address=order.delivery_address,
        placed_at=order.placed_at,
        eta_min=order.eta_min,
        estimated_delivery_at=estimated_delivery_time,
        minutes_until_delivery=minutes_until_delivery,
        next_status=find_next_status_after(order.status),
        can_cancel=check_if_order_can_still_be_cancelled(order.status),
        cancel_reason=order.cancel_reason,
        timeline=[OneStatusChangeResponse(status=event.status, at=event.happened_at) for event in order.status_history],
        already_placed=already_placed,
    )
