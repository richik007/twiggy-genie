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

from sqlalchemy.orm import Session

from app import clock
from app.errors import BusinessRuleBrokenError
from app.guardrails import find_allergens_we_have_no_way_to_check
from app.models import OrderConfirmationTable, UserAccountTable
from app.schemas import CartWithBillResponse, OrderPreviewResponse
from app.services.shopping_cart import (
    build_cart_summary_with_bill_and_safety_status,
    get_users_cart_or_create_an_empty_one,
    list_every_allergen_this_user_must_avoid,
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


def list_reasons_this_order_needs_a_second_yes(user: UserAccountTable, order_total: int) -> list[str]:
    reasons_for_second_yes = []
    high_value_limit = app_settings.order_total_in_rupees_that_needs_a_second_yes
    if order_total > high_value_limit:
        reasons_for_second_yes.append(f"the total ₹{order_total} is above ₹{high_value_limit}")
    if order_total > user.default_budget:
        reasons_for_second_yes.append(f"the total ₹{order_total} is above your budget of ₹{user.default_budget}")
    allergens_we_cannot_check = find_allergens_we_have_no_way_to_check(list_every_allergen_this_user_must_avoid(user))
    if allergens_we_cannot_check:
        readable_names = " or ".join(name.replace("_", " ") for name in allergens_we_cannot_check)
        reasons_for_second_yes.append(f"restaurants don't label dishes for {readable_names}, so Twiggy can't check for it")
    return reasons_for_second_yes


def describe_where_the_order_will_be_delivered(user: UserAccountTable) -> str:
    if user.address:
        return user.address
    return f"{user.city.title() or 'Unknown city'} (no street address saved in the profile)"


def preview_order_and_issue_a_confirmation_id(database_session: Session, user: UserAccountTable) -> OrderPreviewResponse:
    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    cart_summary = build_cart_summary_with_bill_and_safety_status(database_session, user, users_cart)
    refuse_if_cart_cannot_be_ordered_right_now(cart_summary)

    current_time = clock.get_current_time_in_utc()
    reasons_for_second_yes = list_reasons_this_order_needs_a_second_yes(user, cart_summary.total)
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
