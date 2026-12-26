"""The shopping cart: one per user, one restaurant at a time. Every change runs the safety checks again."""

from collections.abc import Callable
from functools import wraps

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.orm.exc import StaleDataError

from app import clock, opening_hours
from app.errors import BusinessRuleBrokenError
from app.geo import calculate_delivery_eta_as_prep_time_plus_travel_time, find_distance_in_km_from_user_to_restaurant
from app.guardrails import (
    convert_allergen_words_into_standard_names_so_synonyms_match,
    decide_if_user_can_safely_eat_this_dish,
    find_every_allergen_in_dish_including_unlabelled_ones,
    find_real_diet_type_of_dish_even_if_label_is_wrong,
)
from app.location import find_users_map_point_for_distance_calculations
from app.models import (
    CartItemTable,
    CartTable,
    DishTable,
    FoodSafetyDecisionTable,
    UserAccountTable,
    current_time_in_utc_for_saving_timestamps,
)
from app.pricing import calculate_full_bill_with_delivery_fee_and_gst
from app.schemas import AddDishToCartRequestBody, CartWithBillResponse, OneLineInCartResponse
from app.settings import app_settings

MAX_PORTIONS_OF_ONE_DISH_PER_ORDER = 20
MAX_TRIES_WHEN_TWO_REQUESTS_CHANGE_ONE_CART = 5


def run_again_if_the_cart_changed_meanwhile(change_the_cart: Callable) -> Callable:
    """Assistants sometimes send two add_to_cart calls at once. The slower one starts over with the fresh cart, so
    neither dish gets lost. (See the version column in models.py: that's what notices the clash.)"""

    @wraps(change_the_cart)
    def change_the_cart_with_retries(database_session: Session, *other_arguments):
        for _one_try in range(MAX_TRIES_WHEN_TWO_REQUESTS_CHANGE_ONE_CART):
            try:
                return change_the_cart(database_session, *other_arguments)
            except (StaleDataError, IntegrityError):
                database_session.rollback()
        raise BusinessRuleBrokenError("cart_busy", "The cart is being changed by other requests. Try again.", 409)

    return change_the_cart_with_retries


def read_whole_cart_in_one_query(database_session: Session, user: UserAccountTable) -> CartTable | None:
    # With separate queries for the cart, its dishes and its restaurant, another request could change the cart in between,
    # and we would see its new dishes with its old restaurant.
    query_for_whole_cart = (
        select(CartTable)
        .where(CartTable.user_id == user.id)
        .options(
            joinedload(CartTable.dishes_in_cart).joinedload(CartItemTable.dish_in_this_line),
            joinedload(CartTable.restaurant_this_cart_orders_from),
        )
        .execution_options(populate_existing=True)  # replace what this session remembered with what is true now
    )
    return database_session.scalars(query_for_whole_cart).unique().one_or_none()


def get_users_cart_or_create_an_empty_one(database_session: Session, user: UserAccountTable) -> CartTable:
    users_cart = read_whole_cart_in_one_query(database_session, user)
    if users_cart is None:
        database_session.add(CartTable(user_id=user.id, allergens_from_chat=[]))
        try:
            database_session.commit()
        except IntegrityError:  # another request created this user's cart a moment earlier: use that one
            database_session.rollback()
        users_cart = read_whole_cart_in_one_query(database_session, user)
    return users_cart


def list_every_allergen_this_cart_must_avoid(user: UserAccountTable, users_cart: CartTable) -> set[str]:
    return convert_allergen_words_into_standard_names_so_synonyms_match([*user.allergens, *users_cart.allergens_from_chat])


def empty_the_cart(users_cart: CartTable) -> None:
    users_cart.dishes_in_cart.clear()
    users_cart.restaurant_this_cart_orders_from = None
    users_cart.allergens_from_chat = []
    users_cart.updated_at = current_time_in_utc_for_saving_timestamps()


def refuse_dish_if_it_breaks_any_ordering_rule(
    database_session: Session, user: UserAccountTable, dish: DishTable, allergens_to_avoid: set[str]
) -> None:
    """Every rule a dish must pass before it may enter (or grow in) the cart. Raises an error if one fails."""
    restaurant = dish.restaurant_serving_this_dish
    if not dish.is_available:
        raise BusinessRuleBrokenError("dish_unavailable", f"{dish.name} is not available right now.", 409)
    restaurant_is_open_now = opening_hours.check_if_restaurant_is_open_at_this_moment(
        restaurant, opening_hours.get_current_time_in_india()
    )
    if not restaurant_is_open_now:
        raise BusinessRuleBrokenError(
            "restaurant_closed",
            f"{restaurant.name} is closed right now, so it can't take orders.",
            409,
            {"opens_at": restaurant.opens_at, "closes_at": restaurant.closes_at},
        )
    user_map_point = find_users_map_point_for_distance_calculations(database_session, user, restaurant.city)
    distance_in_km = find_distance_in_km_from_user_to_restaurant(user_map_point, restaurant)
    if distance_in_km > app_settings.max_delivery_distance_in_km:
        raise BusinessRuleBrokenError(
            "out_of_range",
            f"{restaurant.name} is {distance_in_km} km away; we deliver up to {app_settings.max_delivery_distance_in_km:g} km.",
            409,
        )
    safety_decision = decide_if_user_can_safely_eat_this_dish(dish, user.diet, allergens_to_avoid)
    database_session.add(
        FoodSafetyDecisionTable(
            user_id=user.id,
            dish_id=dish.id,
            dish_name=dish.name,
            was_allowed=safety_decision.is_allowed,
            reasons=safety_decision.reasons_it_is_blocked,
            evidence=safety_decision.evidence,
            decided_at=clock.get_current_time_in_utc(),
        )
    )
    if not safety_decision.is_allowed:
        database_session.commit()  # keep the record even though the request itself fails
        raise BusinessRuleBrokenError(
            "blocked_by_guardrail",
            f"Can't add {dish.name}: {'; '.join(safety_decision.reasons_it_is_blocked)}.",
            422,
            {"dish_id": dish.id, "reasons": safety_decision.reasons_it_is_blocked, "evidence": safety_decision.evidence},
        )


def show_cart_with_bill_eta_and_problems(database_session: Session, user: UserAccountTable) -> CartWithBillResponse:
    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    return build_cart_summary_with_bill_and_safety_status(database_session, user, users_cart)


@run_again_if_the_cart_changed_meanwhile
def remember_allergens_mentioned_in_chat(database_session: Session, user: UserAccountTable, allergens: list[str]) -> None:
    """For "wait, I'm allergic to peanuts" when the dishes are already in the cart: the cart is judged again with them."""
    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    new_allergens = convert_allergen_words_into_standard_names_so_synonyms_match(allergens) - {*users_cart.allergens_from_chat}
    if new_allergens and users_cart.dishes_in_cart:
        users_cart.allergens_from_chat = sorted({*users_cart.allergens_from_chat, *new_allergens})
        users_cart.updated_at = current_time_in_utc_for_saving_timestamps()
        database_session.commit()


@run_again_if_the_cart_changed_meanwhile
def add_dish_to_cart_after_all_safety_checks(
    database_session: Session, user: UserAccountTable, add_request: AddDishToCartRequestBody
) -> CartWithBillResponse:
    dish_to_add = database_session.get(DishTable, add_request.dish_id)
    if dish_to_add is None:
        raise BusinessRuleBrokenError("dish_not_found", f"No dish with id {add_request.dish_id!r}.", 404)
    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    allergens_from_this_request = convert_allergen_words_into_standard_names_so_synonyms_match(add_request.avoid_allergens)
    allergens_to_avoid = list_every_allergen_this_cart_must_avoid(user, users_cart) | allergens_from_this_request
    refuse_dish_if_it_breaks_any_ordering_rule(database_session, user, dish_to_add, allergens_to_avoid)

    restaurant_of_new_dish = dish_to_add.restaurant_serving_this_dish
    cart_holds_another_restaurant = bool(users_cart.dishes_in_cart) and users_cart.restaurant_id != restaurant_of_new_dish.id
    if cart_holds_another_restaurant:
        if not add_request.replace_cart:
            raise BusinessRuleBrokenError(
                "cart_has_other_restaurant",
                f"Your cart has items from {users_cart.restaurant_this_cart_orders_from.name}. Send replace_cart=true "
                f"to empty it and start a new cart from {restaurant_of_new_dish.name}.",
                409,
                {"current_restaurant_id": users_cart.restaurant_id, "new_restaurant_id": restaurant_of_new_dish.id},
            )
        empty_the_cart(users_cart)
    users_cart.restaurant_this_cart_orders_from = restaurant_of_new_dish
    # Remember allergies mentioned in chat, so a later add_to_cart that forgets to repeat them is still checked.
    users_cart.allergens_from_chat = sorted({*users_cart.allergens_from_chat, *allergens_from_this_request})

    existing_line_for_this_dish = next(
        (cart_line for cart_line in users_cart.dishes_in_cart if cart_line.dish_id == dish_to_add.id), None
    )
    quantity_already_in_cart = existing_line_for_this_dish.quantity if existing_line_for_this_dish else 0
    new_total_quantity = quantity_already_in_cart + add_request.quantity
    if new_total_quantity > MAX_PORTIONS_OF_ONE_DISH_PER_ORDER:
        raise BusinessRuleBrokenError(
            "quantity_limit", f"At most {MAX_PORTIONS_OF_ONE_DISH_PER_ORDER} of one dish per order.", 422
        )
    if existing_line_for_this_dish:
        existing_line_for_this_dish.quantity = new_total_quantity
    else:
        users_cart.dishes_in_cart.append(CartItemTable(dish_in_this_line=dish_to_add, quantity=add_request.quantity))
    users_cart.updated_at = current_time_in_utc_for_saving_timestamps()
    database_session.commit()
    return build_cart_summary_with_bill_and_safety_status(database_session, user, users_cart)


@run_again_if_the_cart_changed_meanwhile
def change_quantity_of_dish_in_cart(
    database_session: Session, user: UserAccountTable, dish_id: str, new_quantity: int
) -> CartWithBillResponse:
    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    line_for_this_dish = next((cart_line for cart_line in users_cart.dishes_in_cart if cart_line.dish_id == dish_id), None)
    if line_for_this_dish is None:
        raise BusinessRuleBrokenError("not_in_cart", f"Dish {dish_id!r} is not in your cart.", 404)
    if new_quantity == 0:
        users_cart.dishes_in_cart.remove(line_for_this_dish)
    else:
        if new_quantity > line_for_this_dish.quantity:
            # asking for MORE of a dish must pass the same checks as adding it
            allergens_to_avoid = list_every_allergen_this_cart_must_avoid(user, users_cart)
            refuse_dish_if_it_breaks_any_ordering_rule(
                database_session, user, line_for_this_dish.dish_in_this_line, allergens_to_avoid
            )
        line_for_this_dish.quantity = new_quantity
    if not users_cart.dishes_in_cart:
        empty_the_cart(users_cart)
    users_cart.updated_at = current_time_in_utc_for_saving_timestamps()
    database_session.commit()
    return build_cart_summary_with_bill_and_safety_status(database_session, user, users_cart)


@run_again_if_the_cart_changed_meanwhile
def remove_every_dish_from_cart(database_session: Session, user: UserAccountTable) -> CartWithBillResponse:
    users_cart = get_users_cart_or_create_an_empty_one(database_session, user)
    empty_the_cart(users_cart)
    database_session.commit()
    return build_cart_summary_with_bill_and_safety_status(database_session, user, users_cart)


def build_cart_summary_with_bill_and_safety_status(
    database_session: Session, user: UserAccountTable, users_cart: CartTable
) -> CartWithBillResponse:
    users_budget = user.default_budget
    if not users_cart.dishes_in_cart:
        return CartWithBillResponse(
            restaurant_id=None,
            restaurant_name=None,
            is_open=None,
            items=[],
            item_count=0,
            subtotal=0,
            delivery_fee=0,
            gst=0,
            total=0,
            eta_min=None,
            distance_km=None,
            budget=users_budget,
            over_budget=False,
            issues=[],
        )

    restaurant = users_cart.restaurant_this_cart_orders_from
    user_map_point = find_users_map_point_for_distance_calculations(database_session, user, restaurant.city)
    distance_in_km = find_distance_in_km_from_user_to_restaurant(user_map_point, restaurant)
    allergens_to_avoid = list_every_allergen_this_cart_must_avoid(user, users_cart)
    cart_lines_for_response = []
    problems_that_block_ordering = []
    for cart_line in users_cart.dishes_in_cart:
        dish = cart_line.dish_in_this_line
        safety_decision = decide_if_user_can_safely_eat_this_dish(dish, user.diet, allergens_to_avoid)
        if not safety_decision.is_allowed:
            problems_that_block_ordering.append(f"{dish.name}: {'; '.join(safety_decision.reasons_it_is_blocked)}")
        if not dish.is_available:
            problems_that_block_ordering.append(f"{dish.name} is no longer available")
        cart_lines_for_response.append(
            OneLineInCartResponse(
                dish_id=dish.id,
                name=dish.name,
                quantity=cart_line.quantity,
                unit_price=dish.price,
                line_total=dish.price * cart_line.quantity,
                spice_level=dish.spice_level,
                diet_type=find_real_diet_type_of_dish_even_if_label_is_wrong(dish),
                allergens=sorted(find_every_allergen_in_dish_including_unlabelled_ones(dish)),
                available=dish.is_available,
                safe_for_you=safety_decision.is_allowed,
                blocked_reasons=safety_decision.reasons_it_is_blocked,
            )
        )

    restaurant_is_open_now = opening_hours.check_if_restaurant_is_open_at_this_moment(
        restaurant, opening_hours.get_current_time_in_india()
    )
    if not restaurant_is_open_now:
        problems_that_block_ordering.append(f"{restaurant.name} is closed right now")
    items_subtotal = sum(cart_line.line_total for cart_line in cart_lines_for_response)
    full_bill = calculate_full_bill_with_delivery_fee_and_gst(items_subtotal, distance_in_km)
    slowest_dish_prep_minutes = max(cart_line.dish_in_this_line.prep_time_min for cart_line in users_cart.dishes_in_cart)
    return CartWithBillResponse(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        is_open=restaurant_is_open_now,
        items=cart_lines_for_response,
        item_count=sum(cart_line.quantity for cart_line in cart_lines_for_response),
        **full_bill,
        eta_min=calculate_delivery_eta_as_prep_time_plus_travel_time(slowest_dish_prep_minutes, distance_in_km),
        distance_km=distance_in_km,
        budget=users_budget,
        over_budget=full_bill["total"] > users_budget,
        also_avoiding=users_cart.allergens_from_chat,
        issues=problems_that_block_ordering,
    )
