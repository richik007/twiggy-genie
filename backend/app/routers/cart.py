"""The logged-in user's shopping cart."""

from fastapi import APIRouter

from app.dependencies import DatabaseSession, LoggedInUser
from app.schemas import AddDishToCartRequestBody, CartWithBillResponse, ChangeDishQuantityRequestBody
from app.services.shopping_cart import (
    add_dish_to_cart_after_all_safety_checks,
    change_quantity_of_dish_in_cart,
    remove_every_dish_from_cart,
    show_cart_with_bill_eta_and_problems,
)

router_for_shopping_cart = APIRouter(prefix="/api/cart", tags=["cart"])


@router_for_shopping_cart.get("", response_model=CartWithBillResponse)
def show_my_cart(logged_in_user: LoggedInUser, database_session: DatabaseSession) -> CartWithBillResponse:
    return show_cart_with_bill_eta_and_problems(database_session, logged_in_user)


@router_for_shopping_cart.post("/items", response_model=CartWithBillResponse)
def add_dish_to_my_cart(
    add_request: AddDishToCartRequestBody, logged_in_user: LoggedInUser, database_session: DatabaseSession
) -> CartWithBillResponse:
    return add_dish_to_cart_after_all_safety_checks(database_session, logged_in_user, add_request)


@router_for_shopping_cart.patch("/items/{dish_id}", response_model=CartWithBillResponse)
def change_how_many_of_a_dish_are_in_my_cart(
    dish_id: str,
    quantity_change: ChangeDishQuantityRequestBody,
    logged_in_user: LoggedInUser,
    database_session: DatabaseSession,
) -> CartWithBillResponse:
    return change_quantity_of_dish_in_cart(database_session, logged_in_user, dish_id, quantity_change.quantity)


@router_for_shopping_cart.delete("/items/{dish_id}", response_model=CartWithBillResponse)
def remove_one_dish_from_my_cart(
    dish_id: str, logged_in_user: LoggedInUser, database_session: DatabaseSession
) -> CartWithBillResponse:
    return change_quantity_of_dish_in_cart(database_session, logged_in_user, dish_id, 0)


@router_for_shopping_cart.delete("", response_model=CartWithBillResponse)
def empty_my_whole_cart(logged_in_user: LoggedInUser, database_session: DatabaseSession) -> CartWithBillResponse:
    return remove_every_dish_from_cart(database_session, logged_in_user)
